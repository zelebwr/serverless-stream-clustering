# 1 Collect — Zelig

File: `collect/producer.py`. Spesifikasi lengkap: MASTER_PLAN.md bagian 5 (ZELIG).

## Tes offline

```bash
python -m unittest collect.test_producer -v
```

Expected akhir: `Ran 10 tests` dan `OK`.

## Dry-run (tanpa cloud, tanpa side effect)

```bash
python collect/producer.py data/BGL_2k.log --rate 100 --dry-run
python collect/producer.py data/BGL_2k.log --start-line 1 --end-line 1000 --dry-run
```

- stdout berisi JSONL `Event`; ringkasan/status masuk stderr.
- Dry-run tidak sleep mengikuti rate, tidak kirim Pub/Sub, tidak tulis custody/metrics.
- Cocok untuk tes parsing, rentang baris, dan format Thunderbird/BGL.

## Run sungguhan

```bash
python collect/producer.py data/BGL_2k.log --rate 20 --batch-size 100 --start-line 1 --end-line 1000
python protect/verify.py output/custody.jsonl data/BGL_2k.log
```

- Wajib set `GCP_PROJECT` untuk local publisher, atau emulator host saat tes lokal.
- Jangan sisakan `PUBSUB_EMULATOR_HOST` / `FIRESTORE_EMULATOR_HOST` saat mengirim ke cloud.
- Modul `protect/hasher.py` milik Evan wajib ada; producer tidak membuat fallback hasher.
- Setiap batch di-ack lebih dulu, lalu baru `log_batch(...)` dipanggil.
- Hash evidence dipanggil di awal dan akhir run; metric hanya diupdate kalau streaming selesai.

## Kontrak penting

- Rate adalah pacing rata-rata submission berdasarkan `time.monotonic`, bukan jaminan throughput processing atau ordering.
- Pub/Sub tetap at-least-once; Extract menangani duplicate melalui idempotent Firestore write.
- `event_id` dimulai dari 0 setiap producer run. Sampai Asya mengubah kontrak, jalankan satu run → export → reset Firestore (`microclusters`, `assignments`, `instances`) → run berikutnya.
- Jangan pakai baris 1001–2000 BGL untuk tuning; itu holdout untuk gladi akhir.

## Izin topic

Topic emulator dibuat producer saat `make_pubsub_publisher()` pertama dipanggil. Topic cloud dibuat `infra/setup_gcp.sh`; producer tidak perlu Pub/Sub admin di runtime cloud.
