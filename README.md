# Serverless Stream Clustering for Forensic Timelines

**Stream Clustering-Based Forensic Timeline Processing on Serverless Architectures with Cost and Elasticity Analysis**

Final Project, Digital Forensics (ET234712), ITS, Odd Semester 2026/2027.

Event log forensik di-stream ke **Google Cloud Pub/Sub**. **Cloud Run functions** meng-update micro-cluster (CF = N, LS, SS) di **Firestore** saat event datang. **DBSCAN** offline pada center micro-cluster menandai outlier. Setiap batch di-hash SHA-256 ke custody log, dan dashboard menampilkan scaling, biaya, dan outlier.

| Modul | Penanggung jawab | Folder |
|---|---|---|
| 1 Collect + Google Cloud | Zelig | `collect/`, `infra/` |
| 2 Protect | Evan | `protect/` |
| 3 Extract + integrasi | Asya | `extract/`, `common/` |
| 4 Detect | Salomo | `detect/` |
| 5 Report | Rama | `report/` |

📌 **Rencana kerja, kontrak data, dan pembagian tugas: [MASTER_PLAN.md](MASTER_PLAN.md)**
📌 **Panduan operasional lengkap (offline, emulator, cloud, reset, troubleshooting): [docs/RUNBOOK.md](docs/RUNBOOK.md)**
📌 **Status integrasi terverifikasi: [docs/PROGRESS.md](docs/PROGRESS.md)**

## Setup

```bash
uv venv --python 3.12 --clear .venv
uv pip install --python .venv/bin/python -r requirements.txt
# alternatif tanpa uv:
# python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

## Tes offline

```bash
.venv/bin/python -m unittest \
  collect.test_producer extract.test_extract protect.test_protect \
  detect.test_detect report.test_report -v
```

Expected: `Ran 39 tests` … `OK`. CI yang sama ada di `.github/workflows/offline.yml`.

## Pipeline lokal (tanpa cloud)

```bash
# 1. lihat event hasil parsing (tanpa kirim, tanpa tulis output)
.venv/bin/python collect/producer.py data/BGL_2k.log --rate 100 --dry-run | head -3

# 2. Extract offline pada data tuning (BGL baris 1-1000) -> microclusters.json + assignments.json
.venv/bin/python -m extract.local_run data/BGL_2k.log --start-line 1 --end-line 1000

# 3. Detect dengan config yang sudah dibekukan -> outliers.csv + precision/recall/F1
.venv/bin/python detect/offline_dbscan.py --eps 0.5 --min-samples 2 --min-weight 1 \
  --severity-threshold 1.8
```

## Pipeline cloud (setelah setup GCP dan izin eksplisit)

```bash
export GCP_PROJECT='avid-atlas-476411-e3' GCP_REGION='asia-southeast2'
bash infra/setup_gcp.sh                  # idempotent: API, topic, Firestore, SA, IAM, budget
bash infra/deploy.sh                     # stage build/function lalu deploy Gen2 function
.venv/bin/python collect/producer.py data/BGL_2k.log --rate 20 --batch-size 100 \
  --start-line 1 --end-line 1000
.venv/bin/python protect/verify.py output/custody.jsonl data/BGL_2k.log   # harus OK
.venv/bin/python detect/export_microclusters.py
.venv/bin/python detect/offline_dbscan.py --eps 0.5 --min-samples 2 --min-weight 1
.venv/bin/python report/metrics.py --invocations N --max-instances N --avg-exec-ms X
.venv/bin/python report/cost.py
```

Preserve → reset → run berikutnya dijelaskan di [docs/RUNBOOK.md](docs/RUNBOOK.md).

## Dashboard

```bash
.venv/bin/streamlit run report/dashboard.py      # http://localhost:8501
```

## Peringatan data

- `data/BGL_2k.log` baris **1–1000** = tuning; baris **1001–2000** = holdout sekali pakai.
- `data/Thunderbird_2k.log` = gladi format/no-crash, bukan benchmark akurasi.
- Evidence read-only; hash-nya dijaga CI (`2a819ea5…5496`, `903bbfa6…beb0`).
- Satu run → export → preserve → reset Firestore (`microclusters`, `assignments`, `instances`) sebelum run berikutnya.
