"""Menjalankan Extract langsung dari file log, TANPA Pub/Sub.

Kegunaan:
1. Tes algoritma di laptop tanpa Google Cloud:
     python -m extract.local_run data/BGL_2k.log --end-line 1000
   Hasilnya output/microclusters.json dan output/assignments.json, yang bisa
   langsung dipakai Salomo (Detect) dan Rama (Report) sebelum cloud siap.
2. Tes penyimpanan ke Firestore (emulator atau cloud):
     python -m extract.local_run data/BGL_2k.log --end-line 200 --store firestore

parse_line() di sini hanya alat bantu tes. Parsing resmi ada di collect/producer.py (Zelig).
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from common.config import ASSIGNMENTS_JSON, MICROCLUSTERS_JSON, OUTPUT_DIR
from common.schema import Event
from extract.main import process_event


def parse_line(line: str, line_no: int, event_id: int, source: str) -> Event:
    """Parse exactly like the production producer, including CRLF and repeated spaces."""
    parts = line.rstrip("\r\n").split(maxsplit=2)
    if len(parts) != 3:
        raise ValueError(f"baris {line_no}: expected <label> <epoch> <raw>")
    label, epoch_text, rest = parts
    try:
        epoch = int(epoch_text)
        ts = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError(f"baris {line_no}: epoch tidak valid: {epoch_text!r}") from exc
    return Event(event_id, ts, source, line_no, rest, label)


# baca log baris demi baris (read-only) -> Event
def read_events(path: Path, start: int, end: int | None):
    event_id = 0
    with open(path, "r", encoding="utf-8", errors="replace") as f:  # read-only
        for line_no, line in enumerate(f, 1):
            if line_no < start or (end and line_no > end) or not line.strip():
                continue
            yield parse_line(line, line_no, event_id, path.name)
            event_id += 1


# CLI: jalankan Extract pada file log tanpa Pub/Sub, tulis hasil ke output/
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logfile", type=Path)
    ap.add_argument("--start-line", type=int, default=1)
    ap.add_argument("--end-line", type=int)
    ap.add_argument("--store", choices=["memory", "firestore"], default="memory")
    args = ap.parse_args()

    if args.store == "memory":
        from extract.store import InMemoryStore
        store = InMemoryStore()
    else:
        from extract.store import FirestoreStore
        store = FirestoreStore()

    reasons = Counter()
    for event in read_events(args.logfile, args.start_line, args.end_line):
        reasons[process_event(event, store, instance_id="local")["reason"]] += 1

    clusters = store.get_clusters()
    print(f"event diproses : {sum(reasons.values())}  {dict(reasons)}")
    print(f"micro-cluster  : {len(clusters)}")

    if args.store == "memory":
        OUTPUT_DIR.mkdir(exist_ok=True)
        MICROCLUSTERS_JSON.write_text(json.dumps([mc.to_json() for mc in clusters], indent=1))
        ASSIGNMENTS_JSON.write_text(json.dumps(list(store.assignments.values()), indent=1))
        print(f"ditulis        : {MICROCLUSTERS_JSON.name}, {ASSIGNMENTS_JSON.name}")


if __name__ == "__main__":
    main()
