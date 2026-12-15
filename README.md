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

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Menjalankan pipeline

_(diisi saat integrasi)_
