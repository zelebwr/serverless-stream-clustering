"""Export one isolated Firestore run into the Detect JSON contract."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import (
    ASSIGNMENTS_JSON, COL_ASSIGNMENTS, COL_MICROCLUSTERS, FIRESTORE_DATABASE,
    GCP_PROJECT, MICROCLUSTERS_JSON,
)
from extract.microcluster import MicroCluster


# tulis JSON lewat file sementara, supaya tidak pernah setengah jadi
def atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}-", delete=False) as temp:
            temp_name = temp.name
            json.dump(value, temp, indent=1)
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


# salin micro-cluster & assignment dari Firestore ke output/*.json
def export_firestore(db, microclusters_path=MICROCLUSTERS_JSON,
                     assignments_path=ASSIGNMENTS_JSON) -> tuple[int, int]:
    mc_docs = sorted(db.collection(COL_MICROCLUSTERS).stream(), key=lambda doc: doc.id)
    clusters = [MicroCluster.from_firestore(doc.id, doc.to_dict()).to_json() for doc in mc_docs]
    assignment_docs = list(db.collection(COL_ASSIGNMENTS).stream())
    assignments = sorted(
        (doc.to_dict() for doc in assignment_docs), key=lambda row: int(row["event_id"])
    )
    atomic_json(Path(microclusters_path), clusters)
    atomic_json(Path(assignments_path), assignments)
    return len(clusters), len(assignments)


# CLI: export dari Firestore
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.parse_args()
    from google.cloud import firestore
    db = firestore.Client(project=GCP_PROJECT, database=FIRESTORE_DATABASE)
    cluster_count, assignment_count = export_firestore(db)
    print(f"microclusters={cluster_count} assignments={assignment_count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
