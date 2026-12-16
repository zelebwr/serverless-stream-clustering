# 5 Report — Rama

File: `metrics.py`, `cost.py`, `dashboard.py`, `test_report.py`, `REPORT.md`.
Spesifikasi: MASTER_PLAN.md bagian 5 (RAMA).

## CLI

```bash
# Ekspor instances dari Firestore + gabungkan metrik (butuh metrics.json dari producer)
python report/metrics.py --invocations N --max-instances N --avg-exec-ms X
python report/metrics.py --offline --instances output/instances.json   # tanpa baca Firestore
python report/cost.py                                                  # -> output/cost.json
streamlit run report/dashboard.py                                      # http://localhost:8501
```

## Sumber setiap field `metrics.json`

| Field | Sumber |
|---|---|
| `events`, `rate`, `duration_s` | producer (Collect); tidak pernah ditimpa oleh Report |
| `invocations` | jumlah request Cloud Run pada window run (Cloud Monitoring) |
| `max_instances` | maksimum `container/instance_count` (Cloud Monitoring) |
| `avg_exec_ms` | rata-rata latensi request (Cloud Monitoring); fallback Firestore = **pra-tulis** |
| `memory_mb`, `vcpu` | `infra/deploy.sh` (256 MB; 1 vCPU) |
| `pubsub_bytes` | rekonstruksi payload `Event.to_json()` per assignment, minimum 1.000 byte per publish |
| `observed_instances` | jumlah dokumen `instances` unik (ID historis, bukan konkurensi maksimum) |
| `metrics_source` | `cloud-monitoring` atau `firestore-pre-write-proxy` |

`merge_metrics` menolak kombinasi sebagian (mis. `--invocations` tanpa `--max-instances` dan
`--avg-exec-ms`): nilai Cloud Monitoring harus lengkap atau tidak sama sekali. Field milik modul
lain (termasuk field tak dikenal) dipertahankan; penulisan atomik.

## Model biaya (`report/cost.py`)

Gross pay-as-you-go **sebelum** free tier — bukan invoice. Harga diambil 2026-12-16 dari:

- https://cloud.google.com/run/pricing — request `$0.40/1M`, vCPU-detik `$0.000024`, GiB-detik `$0.0000025`
- https://cloud.google.com/pubsub/pricing — Message Delivery Basic `$40/TiB`

`billed_seconds = invocations × avg_exec_ms/1000`; total = request + memori + vCPU + Pub/Sub;
`cost_per_1m_events = total / events × 1_000_000` (0.0 bila `events == 0`). Biaya Build/Firestore/
storage tidak termasuk.

## Dashboard

Panel: 4 metrik utama — Events, **Publish rate (ev/s)** (events / durasi producer; itu pacing
kirim, bukan kecepatan proses), label instance (`Max instances` bila `metrics_source` =
`cloud-monitoring`, selain itu `Instances used (observed)` karena dokumen Firestore hanya
menghitung ID unik yang pernah muncul), dan estimasi biaya gross — plus caption `metrics_source`.
Bila `instances.json` ada: caption **Processing rate (ev/s)** (events / rentang
first_seen..last_seen) dan **observed peak concurrency** dari timeline. Juga grafik instance
aktif, tabel + scatter outlier UTC, dan tombol verifikasi custody (`protect/verify.py`). File yang belum ada ditampilkan sebagai peringatan, bukan angka nol palsu: bila `metrics.json`
hilang atau belum lengkap (producer hanya menulis `events`/`rate`/`duration_s`), baris metrik
dilewati dengan peringatan tetapi panel instalasi/outlier/custody tetap tampil. UI dibungkus fungsi
`render()` supaya helper `instance_timeline` bisa diimpor tanpa menjalankan Streamlit.

## Tes offline

```bash
python -m unittest report.test_report -v    # Ran 5 tests, OK
```

Komponen biaya + total, events nol → `cost_per_1m_events == 0.0`, ringkasan instance (total count,
rata-rata berbobot, ID teramati), merge metrik mempertahankan field Collect, dan rekonstruksi
byte Pub/Sub dengan minimum 1.000 byte per request.

## Pertanyaan dosen yang mungkin muncul

1. **Bagaimana rumus biaya bekerja?** Biaya fungsi = jumlah request × harga per request + detik
   aktif (invocations × latensi rata-rata) × (GiB memori × harga GiB-detik + vCPU × harga vCPU-detik);
   biaya Pub/Sub = byte terkirim × harga per TiB. Ditambah estimasi per 1 juta event.
2. **Kenapa pakai Cloud Monitoring, bukan Firestore?** Firestore mencatat `exec_ms` pra-tulis dan
   ID instance historis; keduanya bukan invokasi, latensi, atau konkurensi billable. Monitoring
   memberi hitungan request dan instance aktif yang sesungguhnya.
3. **Kenapa biaya serverless naik-turun mengikuti beban?** Talent model request-based: yang dibayar
   adalah request dan detik aktif; saat burst lebih banyak instance aktif dan total detik aktif naik,
   saat sepi biaya mendekati nol (tanpa server menganggur).
