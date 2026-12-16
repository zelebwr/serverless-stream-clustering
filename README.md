# Oddstream: find the odd one in the stream

**Stream Clustering-Based Forensic Timeline Processing on Serverless Architectures with Cost and Elasticity Analysis**

Final Project Forensik Digital (ET234712) · Institut Teknologi Sepuluh Nopember · Kelompok 1 · 2026

![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Google Cloud](https://img.shields.io/badge/Google%20Cloud-Pub%2FSub%20%C2%B7%20Cloud%20Run%20%C2%B7%20Firestore-4285F4?logo=googlecloud&logoColor=white)
![Streamlit](https://img.shields.io/badge/dashboard-Streamlit-FF4B4B?logo=streamlit&logoColor=white)
![Tests](https://img.shields.io/badge/tests-39%20passing-C6F432)

---

## Masalahnya

Log sistem bisa berjumlah jutaan baris. Anomalinya cuma sedikit, dan sering datang tiba-tiba.
Penyidik forensik tidak mungkin membaca semuanya satu per satu.

## Solusinya

Oddstream **mengelompokkan log saat log masih mengalir**, lalu menunjuk mana yang janggal.

- Log yang mirip diringkas jadi **micro-cluster**. Yang menyendiri atau FATAL ditandai.
- Server **bertambah sendiri** saat log membanjir, dan **kembali ke nol** saat sepi.
- Setiap batch log **di-hash dan dirantai**, jadi bukti tidak bisa diubah diam-diam.
- Biaya dihitung **per event**, bukan sewa server.

## Hasil dalam angka

Diuji di Google Cloud dengan **100.000 log asli superkomputer Blue Gene/L** (dataset BGL, Loghub).

| | |
|---|---|
| **100% recall** | 3.382 dari 3.382 anomali tertangkap, tidak ada yang terlewat |
| **5,9% log** | cukup 5.922 dari 100.000 event yang perlu diperiksa penyidik |
| **245 micro-cluster** | ringkasan untuk 100.000 event, tidak ikut membengkak |
| **0 → 20 instance** | Cloud Run menyala otomatis saat ada log, kembali ke 0 saat sepi |
| **$1,66 / 1 juta event** | estimasi Cloud Run + Pub/Sub (belum termasuk Firestore) |
| **Custody: OK** | rantai hash SHA-256 utuh di semua run |

Detail semua run (akurasi, elastisitas, biaya): [`report/EXPERIMENTS.md`](report/EXPERIMENTS.md).

---

## Arsitektur

```mermaid
flowchart LR
    A[📄 Log forensik<br/>read-only] --> B[Collect<br/>producer]
    B -->|event| C[(Pub/Sub<br/>topic: events)]
    B -.->|hash tiap batch| P[🔒 Protect<br/>custody.jsonl]
    C -->|trigger| D[Extract<br/>Cloud Run functions<br/>0–20 instance]
    D -->|update atomik| E[(Firestore<br/>micro-cluster)]
    E --> F[Detect<br/>DBSCAN offline]
    F --> G[Report<br/>metrik · biaya · dashboard]
```

Dua tahap, seperti CluStream:

1. **Online (saat log mengalir):** setiap event langsung masuk ke micro-cluster terdekat.
2. **Offline (setelah stream):** DBSCAN melihat semua micro-cluster dan menandai yang janggal.

Jadi sistem tidak perlu menunggu semua log terkumpul untuk mulai bekerja.

## Lima modul

| Modul | Apa yang dilakukan | Folder | Oleh |
|---|---|---|---|
| **1 · Collect** | Membaca log tanpa mengubahnya, lalu mengirimnya ke Pub/Sub dengan kecepatan yang bisa diatur (event/detik). | `collect/`, `infra/` | Zelig |
| **2 · Protect** | Meng-hash berkas bukti dan setiap batch 100 event dengan SHA-256, lalu merantainya. Satu byte berubah, verifikasi gagal. | `protect/` | Evan |
| **3 · Extract** | Fungsi serverless yang mengubah tiap log jadi 18 angka, lalu memasukkannya ke micro-cluster CF = (N, LS, SS) secara atomik. | `extract/`, `common/` | Asya |
| **4 · Detect** | Menjalankan DBSCAN pada pusat micro-cluster. Yang menyendiri, terlalu kecil, atau FATAL ditandai sebagai outlier. | `detect/` | Salomo |
| **5 · Report** | Menghitung throughput, instance, dan biaya, lalu menampilkannya di dashboard Streamlit. | `report/` | Rama |

Penjelasan lengkap tiap modul ada di README folder masing-masing.

## Yang membuatnya menarik

- **Tidak ada update yang hilang.** 20 instance bisa menulis ke micro-cluster yang sama bersamaan. Firestore `Increment` menjaga N, LS, SS tetap benar.
- **Tidak ada event yang dihitung dua kali.** Pub/Sub boleh mengirim ulang pesan. Extract mencatat assignment dengan `create`, jadi pesan ganda otomatis ditolak.
- **Tidak ada event yang hilang saat burst.** Di 300 event/detik antrean memanjang, tapi 10.000 dari 10.000 event tetap terproses.
- **Ringkasannya kecil.** Data naik 100×, micro-cluster hanya naik dari 165 ke 245.
- **Label tidak dipakai untuk deteksi.** Label dataset hanya untuk menghitung precision dan recall. Deteksinya murni unsupervised.
- **Bukti bisa diverifikasi siapa saja.** Satu perintah `protect/verify.py` menghitung ulang seluruh rantai hash.
- **Satu perintah untuk satu eksperimen penuh.** `scripts/run_demo.sh` menjalankan reset, kirim, tunggu, deteksi, biaya, dan verifikasi, lalu mengarsipkan hasilnya.

---

## Coba sendiri

### 1. Setup

```bash
uv venv --python 3.12 --clear .venv
uv pip install --python .venv/bin/python -r requirements.txt
# tanpa uv: python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

### 2. Tes (tanpa cloud)

```bash
.venv/bin/python -m unittest \
  collect.test_producer extract.test_extract protect.test_protect \
  detect.test_detect report.test_report
```

Hasilnya harus `Ran 39 tests … OK`. Tes yang sama dijalankan CI di `.github/workflows/offline.yml`.

### 3. Pipeline lokal (tanpa cloud)

```bash
.venv/bin/python -m extract.local_run data/BGL_2k.log --start-line 1 --end-line 1000
.venv/bin/python detect/offline_dbscan.py --eps 0.5 --min-samples 2 --min-weight 1 --severity-threshold 1.8
```

### 4. Demo live di cloud

```bash
# Terminal 1: dashboard live → http://localhost:8502
.venv/bin/streamlit run report/live_dashboard.py --server.port 8502

# Terminal 2: 20.000 event BGL (771 anomali) @ 100 event/detik ≈ 3,5 menit
bash scripts/run_demo.sh data/BGL_100k.log 100 40001 60000
```

Yang terlihat di dashboard:

1. **Scaling:** instance aktif naik saat log masuk, lalu kembali ke 0 (IDLE).
2. **Outlier:** log janggal menyala hijau lime di aliran log dan peta micro-cluster.
3. **Akurasi:** precision dan recall berjalan selama stream.
4. **Biaya:** biaya berjalan dan proyeksi per 1 juta event.
5. **Custody:** skrip mencetak `OK` di akhir run.

<details>
<summary><b>Variasi demo</b> (cadangan & burst)</summary>

```bash
# cadangan kalau waktu mepet: 10.000 event (694 anomali) ≈ 2 menit
bash scripts/run_demo.sh data/BGL_100k.log 100 50001 60000

# burst di atas kapasitas: instance mentok 20, antrean menumpuk, tidak ada event hilang
bash scripts/run_demo.sh data/BGL_100k.log 300 50001 60000
```

Setiap run diarsipkan di `output/runs/<waktu>_<log>_r<rate>/` dan diringkas ke `output/experiments.csv`.
`data/BGL_100k.log` (14 MB) tidak ada di git. Cara membuatnya ada di [`data/README.md`](data/README.md).

</details>

<details>
<summary><b>Pipeline cloud manual</b> (langkah demi langkah)</summary>

```bash
export GCP_PROJECT='avid-atlas-476411-e3' GCP_REGION='asia-southeast2'
bash infra/setup_gcp.sh      # idempotent: API, topic, Firestore, service account, IAM, budget
bash infra/deploy.sh         # deploy Cloud Run function gen2 `stream-extract`

.venv/bin/python collect/producer.py data/BGL_2k.log --rate 20 --batch-size 100 --start-line 1 --end-line 1000
.venv/bin/python protect/verify.py output/custody.jsonl data/BGL_2k.log   # harus OK
.venv/bin/python detect/export_microclusters.py
.venv/bin/python detect/offline_dbscan.py --eps 0.5 --min-samples 2 --min-weight 1
.venv/bin/python report/metrics.py --invocations N --max-instances N --avg-exec-ms X
.venv/bin/python report/cost.py
.venv/bin/streamlit run report/dashboard.py   # ringkasan satu run → http://localhost:8501
```

Kosongkan Firestore sebelum run berikutnya: `.venv/bin/python scripts/firestore_tools.py reset`.

</details>

<details>
<summary><b>Dataset & aturan pemakaian</b></summary>

| File | Isi | Dipakai untuk |
|---|---|---|
| `data/BGL_100k.log` | 100.000 baris BGL asli (3.382 anomali), tidak ada di git | **Hasil akhir** (100.000 event) dan **demo live** (baris 40.001–60.000) |
| `data/BGL_2k.log` | 2.000 baris sampel Loghub (143 anomali) | Baris **1–1000** untuk tuning parameter Detect, baris **1001–2000** untuk holdout sekali pakai, juga untuk tes CI |
| `data/Thunderbird_2k.log` | 2.000 baris log superkomputer lain, tanpa label | Uji format log lain (tidak crash), bukan benchmark akurasi |

- Parameter Detect di-tuning di BGL_2k lalu **dibekukan** sebelum diuji di BGL_100k, supaya hasil akhir tidak "mengintip" data uji.
- Berkas bukti read-only. Hash BGL_2k dan Thunderbird_2k dijaga CI (`2a819ea5…5496`, `903bbfa6…beb0`).

</details>

---

## Keterbatasan

Kami tulis apa adanya:

- **Precision 57%.** Sebagian besar alarm palsu berasal dari baris FATAL yang oleh dataset dilabeli normal.
- **Kapasitas ±100 event/detik** dengan 20 instance dan satu event per instance.
- **Burst memecah micro-cluster** karena cache 2 detik per instance.
- **Belum ada decay.** Micro-cluster lama tidak memudar seperti di DenStream.
- **Biaya Firestore belum dihitung** di `report/cost.py`.

## Tim

| | Nama | Modul |
|---|---|---|
| 🛰️ | Zelig | Collect + Google Cloud |
| 🔒 | Evan | Protect |
| 🧩 | Asya | Extract + integrasi |
| 🔎 | Salomo | Detect |
| 📊 | Rama | Report |

<sub>Dataset: Loghub (Zhu dkk., ISSRE 2023) · BGL (Oliner & Stearns, DSN 2007) · Metode: CluStream (Aggarwal dkk., 2003), DBSCAN (Ester dkk., 1996)</sub>
