"""Alat bantu Firestore untuk demo & eksperimen (milik integrator).

  python scripts/firestore_tools.py reset             # kosongkan 3 koleksi sebelum run baru
  python scripts/firestore_tools.py count             # jumlah dokumen tiap koleksi
  python scripts/firestore_tools.py wait --expected N # tunggu sampai N event selesai diproses

Kenapa perlu reset? Satu run = satu "kasus". Kalau data run sebelumnya masih ada,
micro-cluster lama ikut terhitung dan hasil eksperimen antar-rate jadi tercampur.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import (COL_ASSIGNMENTS, COL_INSTANCES, COL_MICROCLUSTERS,
                           FIRESTORE_DATABASE, GCP_PROJECT)

COLLECTIONS = (COL_MICROCLUSTERS, COL_ASSIGNMENTS, COL_INSTANCES)


# koneksi ke Firestore proyek kita
def client():
    from google.cloud import firestore
    return firestore.Client(project=GCP_PROJECT, database=FIRESTORE_DATABASE)


def count(db, name: str) -> int:
    # Aggregation query: Firestore menghitung di server, tidak membaca semua dokumen.
    return int(db.collection(name).count().get()[0][0].value)


# kosongkan 3 koleksi supaya run baru mulai dari nol
def reset(db) -> None:
    for name in COLLECTIONS:
        before = count(db, name)
        db.recursive_delete(db.collection(name))  # BulkWriter: hapus paralel, jauh lebih cepat
        print(f"{name}: {before} dokumen dihapus")


def wait(db, expected: int, timeout: float, stall: float) -> int:
    """Tunggu sampai semua event yang dikirim producer selesai diproses fungsi serverless.

    Producer selesai mengirim != fungsi selesai memproses. Pub/Sub masih bisa
    menyimpan antrean. Kita berhenti kalau jumlahnya sudah lengkap, atau kalau
    angkanya tidak bertambah selama `stall` detik (ada event yang gagal).
    """
    started = last_change = time.time()
    last = -1
    while True:
        done = count(db, COL_ASSIGNMENTS)
        now = time.time()
        if done != last:
            last, last_change = done, now
            print(f"  diproses {done}/{expected} ({now - started:5.1f}s)", flush=True)
        if done >= expected:
            return done
        if now - last_change > stall or now - started > timeout:
            print(f"  BERHENTI: {done}/{expected} (macet {now - last_change:.0f}s)", file=sys.stderr)
            return done
        time.sleep(2)


# CLI: reset | count | wait
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("reset")
    sub.add_parser("count")
    w = sub.add_parser("wait")
    w.add_argument("--expected", type=int, required=True)
    w.add_argument("--timeout", type=float, default=900)
    w.add_argument("--stall", type=float, default=60)
    args = ap.parse_args()

    db = client()
    if args.cmd == "reset":
        reset(db)
    elif args.cmd == "count":
        for name in COLLECTIONS:
            print(f"{name}: {count(db, name)}")
    else:
        done = wait(db, args.expected, args.timeout, args.stall)
        return 0 if done >= args.expected else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
