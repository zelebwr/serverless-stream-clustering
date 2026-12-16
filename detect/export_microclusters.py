"""Ambil micro-cluster & assignments dari Firestore, simpan ke output/ (input untuk DBSCAN).

Jalankan dari root repo:  python detect/export_microclusters.py
Emulator: set dulu FIRESTORE_EMULATOR_HOST (lihat infra/start_emulators.sh).
"""
import argparse
import json
import sys
from pathlib import Path

# Supaya folder common/ dan extract/ (di root repo) bisa di-import
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    p = argparse.ArgumentParser(description="Export Firestore ke JSON")
    p.add_argument("--project", help="ID project GCP (default: dari environment)")
    p.add_argument("--out", default="output", help="folder output")
    args = p.parse_args()

    from google.cloud import firestore
    from extract.microcluster import MicroCluster

    db = firestore.Client(project=args.project)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # format disamakan dengan extract/local_run.py
    clusters = [MicroCluster.from_firestore(d.id, d.to_dict()).to_json()
                for d in db.collection("microclusters").stream()]
    assignments = [d.to_dict() for d in db.collection("assignments").stream()]
    # ID dokumen terurut sebagai teks (1, 10, 2), urutkan lagi sebagai angka
    assignments.sort(key=lambda a: int(a["event_id"]))

    for name, data in (("microclusters.json", clusters), ("assignments.json", assignments)):
        (out / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"{len(clusters)} micro-cluster, {len(assignments)} assignment -> {out}/")


if __name__ == "__main__":
    main()
