# 3 Extract — Asya

File: `main.py`, `features.py`, `microcluster.py`, `store.py`, `local_run.py`, `test_extract.py`.
Spesifikasi: MASTER_PLAN.md bagian 5 (ASYA).

## Alur

```
pesan Pub/Sub (base64 JSON Event) → Event.from_bytes
  → to_vector(raw)  : hashing kata (16) + severity (1) + panjang pesan (1) = D=18
  → choose_cluster  : center = LS/N, radius = sqrt(sum(SS/N - center^2)), batas = max(2*radius, 0.5)
  → store.record()  : satu BATCH atomik ke Firestore (create assignment, update/create microcluster, instance)
```

- `create(assignments/<event_id>)` gagal bila sudah ada → Idempotensi terhadap Pub/Sub at-least-once.
- Update micro-cluster memakai `firestore.Increment` / `Minimum` / `Maximum` supaya aman saat
  banyak instance menulis bersamaan (tidak ada update hilang).
- Cache daftar micro-cluster per instance di-refresh tiap `CACHE_TTL_S=2` detik; dua instance bisa
  membuat micro-cluster kembar, dan itu memang diratukan oleh DBSCAN di Detect.
- Pesan rusak hanya di-log WARNING (`pesan rusak dilewati: …`) tanpa ditulis ke Firestore dan
  tanpa di-raise, supaya Pub/Sub tidak retry tanpa akhir.

## Menjalankan lokal (tanpa cloud)

```bash
python -m extract.local_run data/BGL_2k.log --start-line 1 --end-line 1000
# menulis output/microclusters.json dan output/assignments.json
python -m extract.local_run data/BGL_2k.log --end-line 200 --store firestore   # emulator/cloud
```

`local_run.parse_line()` sekarang **identik** dengan `collect.producer.parse_line()` (CRLF dan
spasi berulang), dikunci oleh tes paritas, supaya `raw` dan hash evidence lokal = cloud.

## Kontrak field

- `Event`: lihat `common/schema.py`.
- Firestore: `microclusters/mc_<8 hex>` (`N`, `LS_0..LS_17`, `SS_0..SS_17`, `first_ts`, `last_ts`),
  `assignments/<event_id>` (`event_id`, `mc_id`, `ts_utc`, `source`, `line_no`, `raw`, `label`),
  `instances/<instance_id>` (`first_seen`, `last_seen`, `count`, `exec_ms_total`).
- Output: `microclusters.json` = list `MicroCluster.to_json()`; `assignments.json` = list dokumen assignments.

## Arti `exec_ms_total` (penting untuk biaya)

`extract/main.py` mengukur waktu di `process_event()` **sebelum** `store.record()`: ia mencakup
pembuatan vektor fitur, pencarian micro-cluster, dan pembuatan objek, **tidak** mencakup latensi
I/O Firestore. Karena itu `instances.exec_ms_total` (dan `avg_exec_ms` yang diturunkan darinya)
adalah **waktu proses pra-tulis**, bukan latensi billable function. Untuk biaya cloud, Report
wajib memakai latensi request dari **Cloud Monitoring**; nilai Firestore hanya fallback/diagnostik
dan dilabeli `metrics_source: firestore-pre-write-proxy`.

## Tes offline

```bash
python -m unittest extract.test_extract -v    # Ran 11 tests, OK
```

Termasuk paritas parser lokal vs producer (CRLF + spasi berulang) dan idempotensi duplikat.

## Pertanyaan dosen yang mungkin muncul

1. **Kenapa CF = (N, LS, SS)?** Cukup tiga besaran aditif untuk menyimpan ringkasan statistik
   cluster: `N += 1`, `LS += x`, `SS += x²`; dari situ center = `LS/N` dan radius = `√Σ(SS/N − center²)`
   tanpa menyimpan event lama (hemat memori/penulisan).
2. **Kenapa `Increment` atomik?** Banyak instance serverless bisa meng-update micro-cluster yang
   sama bersamaan; `Increment` dijumlahkan di server Firestore, sehingga tidak ada yang hilang
   seperti pola read-modify-write.
3. **Bagaimana duplikat dari Pub/Sub ditangani?** `batch.create()` pada dokumen assignment bernomor
   `event_id` melempar `AlreadyExists` untuk event yang sudah pernah diproses; seluruh batch
   dibatalkan sehingga micro-cluster tidak terhitung dua kali.
