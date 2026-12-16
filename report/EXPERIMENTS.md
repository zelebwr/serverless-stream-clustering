# Hasil Eksperimen: Akurasi, Elastisitas, dan Biaya

Semua run dijalankan di cloud (Pub/Sub → Cloud Run functions gen2 `stream-extract`,
256 MB, max-instances 20 → Firestore `(default)` asia-southeast2) dengan
`scripts/run_demo.sh`. Bukti mentah tiap run ada di `output/runs/<run>/`
(custody, metrics, cost, micro-cluster, assignment, outlier) dan ringkasannya di
`output/experiments.csv`. Konfigurasi Detect beku: eps 0.5, min-samples 2,
min-weight 1, severity threshold 1.8. Chain of custody semua run: **OK**.

## 1. Ringkasan run

| Run | Data | Rate kirim | Event | Waktu kirim | Selesai diproses | Instance | Micro-cluster | Ditandai | Precision | Recall | F1 | Biaya / 1 jt event* |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | BGL_2k baris 1001–2000 (holdout) | 50/s | 1.000 | 20,7 s | 22,2 s | 18 (puncak 15) | 165 | 238 | 19,7% | 100% (47/47) | 0,33 | $1,04 |
| B | BGL_2k baris 1–2000 | 100/s | 2.000 | 21,6 s | 23,2 s | 19 (puncak 19) | 218 | 450 | 31,3% | 98,6% (141/143) | 0,48 | $1,37 |
| C | BGL_100k baris 1–10.000 (burst) | **300/s** | 10.000 | 35,7 s | **160,2 s** | 20 (mentok) | 88 | 8 | – | – (0 anomali berlabel) | – | $1,08 |
| **D (final)** | **BGL_100k penuh** | 100/s | **100.000** | 1.001 s | 1.003 s | 20 | **245** | **5.922 (5,9%)** | **57,1%** | **100% (3.382/3.382)** | **0,73** | **$1,66** |

\* Estimasi kotor Cloud Run (request + vCPU + memori) + Pub/Sub dari `report/cost.py`,
sebelum free tier, **belum termasuk Firestore** (lihat bagian 4).

`BGL_100k.log` = baris 800.001–900.000 dataset BGL lengkap Loghub (lihat `data/README.md`).

## 2. Akurasi

- **Run final (D):** dari 100.000 log, penyidik cukup memeriksa **5.922 event (5,9%)**
  dan **tidak ada anomali berlabel yang terlewat** (FN = 0). Precision 57,1%: 2.540 alarm palsu.
- Semua anomali di BGL_100k berlevel FATAL, sehingga recall 100% banyak dibantu aturan
  severity. Ada 2.319 baris FATAL yang dilabeli normal oleh dataset; inilah sumber utama
  alarm palsu.
- Pada holdout kecil (A) precision turun ke 19,7%: angka akurasi pada 1.000 event sangat
  sensitif terhadap beberapa micro-cluster kecil, sehingga angka run D lebih representatif.
- Micro-cluster **tidak tumbuh sebanding data**: 1.000 event → 165, 100.000 event → 245.
  Ringkasan CF (N, LS, SS) tetap kecil walau stream membesar.
- Label dataset **tidak dipakai untuk deteksi**, hanya untuk menghitung angka di atas.

## 3. Elastisitas

- Cloud Run menambah instance otomatis mengikuti beban: 15 → 19 → 20 instance bersamaan
  saat rate naik 50 → 100 → 300 event/detik, lalu kembali ke 0 setelah stream selesai
  (terlihat di `report/live_dashboard.py`).
- **Batas kapasitas:** satu instance memproses satu event sekaligus, sehingga dengan
  max-instances 20 kapasitas nyata ±60–100 event/detik. Pada burst 300/s (run C) producer
  selesai dalam 36 s tetapi pemrosesan baru tuntas setelah **160 s (4,5× lebih lama)**.
  Log Cloud Run berisi *"request was aborted after waiting too long for an available
  instance"*; Pub/Sub mengirim ulang, sehingga **tidak ada event yang hilang**
  (10.000/10.000 terproses), hanya tertunda.
- Pada rate ≤ 100/s antrean tidak menumpuk: waktu selesai ≈ waktu kirim (run A, B, D).
- Perbaikan: naikkan concurrency per instance dan/atau max-instances, atau batching
  beberapa event per invocation.

## 4. Biaya

- Komponen Cloud Run + Pub/Sub: **$0,17 untuk 100.000 event ≈ $1,66 per 1 juta event**.
- Biaya per event relatif stabil di semua rate ($1,04–1,66 per juta): model bayar per
  pemakaian, tanpa server yang menyala saat tidak ada log.
- **Firestore belum dihitung oleh `cost.py`**, padahal kemungkinan komponen terbesar:
  ±3 tulisan per event (assignment, micro-cluster, instance) + bacaan cache micro-cluster
  tiap instance. Dengan harga publik ($0,03–0,06 per 100 rb baca, $0,09–0,18 per 100 rb
  tulis) perkiraan tambahan ±$0,5–1 per 100.000 event. Angka pastinya bisa dilihat di
  Billing → Reports (filter layanan Firestore) untuk tanggal 17 Des 2026.

## 5. Keterbatasan yang ditemukan

1. Precision 57%: alarm palsu dari baris FATAL berlabel normal.
2. Kapasitas ±100 event/detik dengan 20 instance (lihat bagian 3).
3. Burst memecah micro-cluster: cache 2 detik per instance membuat instance paralel
   kadang membuat micro-cluster baru untuk pola yang sama.
4. Belum ada decay: micro-cluster lama tidak memudar seperti DenStream.
5. Pengukuran instance: instance yang masih hangat dari run sebelumnya tidak menulis ulang
   `first_seen` setelah Firestore di-reset (diperbaiki di `extract/store.py`, berlaku
   setelah deploy ulang); karena itu puncak instance run D diambil dari jumlah instance (20).
