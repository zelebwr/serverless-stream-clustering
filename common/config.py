"""Konfigurasi bersama semua modul.

Ubah nilai di sini hanya lewat Asya, karena semua modul bergantung padanya.
Nilai yang berbeda per laptop/cloud diambil dari environment variable.
"""
import os
from pathlib import Path

# --- Lokasi folder ---------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"

CUSTODY_LOG = OUTPUT_DIR / "custody.jsonl"
MICROCLUSTERS_JSON = OUTPUT_DIR / "microclusters.json"
ASSIGNMENTS_JSON = OUTPUT_DIR / "assignments.json"
OUTLIERS_CSV = OUTPUT_DIR / "outliers.csv"
METRICS_JSON = OUTPUT_DIR / "metrics.json"

# --- Google Cloud ------------------------------------------------------------
# Di laptop dengan emulator, set juga PUBSUB_EMULATOR_HOST dan FIRESTORE_EMULATOR_HOST
# (dilakukan otomatis oleh infra/start_emulators.sh).
GCP_PROJECT = os.environ.get("GCP_PROJECT", "avid-atlas-476411-e3")
GCP_REGION = os.environ.get("GCP_REGION", "asia-southeast2")  # Jakarta
# Nama database Firestore yang dibuat Zelig (bukan "(default)")
FIRESTORE_DATABASE = os.environ.get("FIRESTORE_DATABASE", "serverless-stream-clustering-database")
PUBSUB_TOPIC = "events"

# Nama koleksi Firestore (lihat MASTER_PLAN bagian 3)
COL_MICROCLUSTERS = "microclusters"
COL_ASSIGNMENTS = "assignments"
COL_INSTANCES = "instances"

# --- Fitur & micro-cluster (dipakai Extract dan Detect) ----------------------
HASH_DIM = 16              # jumlah dimensi hashing token pesan
SEVERITY_INDEX = HASH_DIM  # posisi fitur severity di vektor (dipakai Detect)
LENGTH_INDEX = HASH_DIM + 1
D = HASH_DIM + 2           # + severity + panjang pesan  -> total dimensi vektor
SEVERITY_WEIGHT = 2.0      # severity dikali bobot ini supaya FATAL jauh dari INFO
MAX_MICROCLUSTERS = 200    # batas jumlah micro-cluster
RADIUS_FACTOR = 2.0        # event masuk micro-cluster jika jarak <= faktor x radius
MIN_RADIUS = 0.5           # batas minimum (micro-cluster N=1 radiusnya 0)
CACHE_TTL_S = 2.0          # tiap instance me-refresh daftar micro-cluster dari Firestore tiap 2 detik

# --- Producer / Protect ------------------------------------------------------
DEFAULT_RATE = 50          # events per detik
DEFAULT_BATCH_SIZE = 100   # jumlah event per batch yang di-hash

# --- Label dataset (HANYA untuk evaluasi, BUKAN fitur) -----------------------
NORMAL_LABEL = "-"
