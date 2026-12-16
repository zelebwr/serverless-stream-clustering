"""Export instance diagnostics and merge observed/cloud metrics without erasing Collect."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import (
    ASSIGNMENTS_JSON, COL_INSTANCES, FIRESTORE_DATABASE, GCP_PROJECT,
    METRICS_JSON, OUTPUT_DIR,
)
from common.schema import Event

INSTANCES_JSON = OUTPUT_DIR / "instances.json"


# waktu Firestore -> teks ISO
def iso_timestamp(value):
    if value is None or isinstance(value, str):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat().replace("+00:00", "Z")
    return str(value)


# tulis JSON lewat file sementara, supaya tidak pernah setengah jadi
def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".metrics-", delete=False) as temp:
            temp_name = temp.name
            json.dump(value, temp, indent=2, sort_keys=True)
            temp.write("\n")
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


# salin koleksi instances dari Firestore ke instances.json
def export_instances(db, path: Path = INSTANCES_JSON) -> list[dict]:
    rows = []
    for doc in sorted(db.collection(COL_INSTANCES).stream(), key=lambda item: item.id):
        value = doc.to_dict()
        rows.append({
            "instance_id": doc.id,
            "first_seen": iso_timestamp(value.get("first_seen")),
            "last_seen": iso_timestamp(value.get("last_seen")),
            "count": int(value.get("count", 0)),
            "exec_ms_total": float(value.get("exec_ms_total", 0.0)),
        })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return rows


# jumlah instance, event diproses, rata-rata waktu eksekusi
def summarize_instances(rows: list[dict]) -> dict:
    count = sum(int(row.get("count", 0)) for row in rows)
    total_ms = sum(float(row.get("exec_ms_total", 0.0)) for row in rows)
    return {
        "observed_instances": len(rows),
        "processed_events": count,
        "pre_write_avg_exec_ms": total_ms / count if count else 0.0,
    }


# total byte Pub/Sub (min 1 KB per pesan), untuk biaya
def pubsub_bytes_from_assignments(path: Path = ASSIGNMENTS_JSON) -> int:
    assignments = json.loads(path.read_text(encoding="utf-8"))
    total = 0
    for row in assignments:
        event = Event(
            event_id=int(row["event_id"]), ts_utc=str(row["ts_utc"]),
            source=str(row["source"]), line_no=int(row["line_no"]),
            raw=str(row["raw"]), label=str(row["label"]),
        )
        # Each producer.publish() is a separate request; Pub/Sub bills at least 1 KB/request.
        total += max(len(event.to_bytes()), 1000)
    return total


# gabungkan metrik Report ke metrics.json tanpa menimpa field Collect
def merge_metrics(metrics_path: Path, instances: list[dict], assignments_path: Path,
                  invocations: int | None = None, max_instances: int | None = None,
                  avg_exec_ms: float | None = None, memory_mb: int = 256,
                  vcpu: float = 1.0) -> dict:
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    if not isinstance(metrics, dict):
        raise ValueError("metrics.json harus berisi object")
    summary = summarize_instances(instances)
    cloud_values = (invocations, max_instances, avg_exec_ms)
    if any(value is not None for value in cloud_values) and not all(
        value is not None for value in cloud_values
    ):
        raise ValueError("cloud metrics membutuhkan invocations, max_instances, dan avg_exec_ms sekaligus")
    is_cloud = all(value is not None for value in cloud_values)
    metrics.update({
        "invocations": int(invocations if is_cloud else summary["processed_events"]),
        "max_instances": int(max_instances if is_cloud else summary["observed_instances"]),
        "avg_exec_ms": round(float(avg_exec_ms if is_cloud else summary["pre_write_avg_exec_ms"]), 3),
        "memory_mb": int(memory_mb),
        "vcpu": float(vcpu),
        "pubsub_bytes": int(pubsub_bytes_from_assignments(assignments_path)),
        "observed_instances": int(summary["observed_instances"]),
        "metrics_source": "cloud-monitoring" if is_cloud else "firestore-pre-write-proxy",
    })
    atomic_json(metrics_path, metrics)
    return metrics


# CLI: kumpulkan metrik satu run
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metrics", type=Path, default=METRICS_JSON)
    parser.add_argument("--assignments", type=Path, default=ASSIGNMENTS_JSON)
    parser.add_argument("--instances", type=Path, default=INSTANCES_JSON)
    parser.add_argument("--offline", action="store_true", help="reuse --instances; no Firestore read")
    parser.add_argument("--invocations", type=int)
    parser.add_argument("--max-instances", type=int)
    parser.add_argument("--avg-exec-ms", type=float)
    args = parser.parse_args(argv)
    if args.offline:
        instances = json.loads(args.instances.read_text(encoding="utf-8"))
    else:
        from google.cloud import firestore
        db = firestore.Client(project=GCP_PROJECT, database=FIRESTORE_DATABASE)
        instances = export_instances(db, args.instances)
    metrics = merge_metrics(
        args.metrics, instances, args.assignments, args.invocations,
        args.max_instances, args.avg_exec_ms,
    )
    print(json.dumps(metrics, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
