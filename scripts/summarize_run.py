"""Ringkas satu run eksperimen jadi satu baris di output/experiments.csv.

Dipanggil oleh scripts/run_demo.sh. Tabel ini adalah bahan analisis cost & elasticity:
bandingkan baris-baris dengan rate berbeda.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

FIELDS = [
    "run", "log", "rate", "events", "publish_s", "drain_s",
    "instances_used", "peak_concurrent", "microclusters", "outlier_events",
    "precision", "recall", "f1", "cost_usd", "cost_per_1m_usd", "custody",
]


def peak_concurrency(instances: list[dict]) -> int:
    """Puncak jumlah instance yang aktif BERSAMAAN (bukan total instance yang pernah menyala)."""
    # Instance yang masih hangat dari run sebelumnya tidak menulis first_seen lagi
    # setelah Firestore di-reset; anggap ia aktif sejak awal run (batas atas yang jujur).
    starts = [row["first_seen"] for row in instances if row.get("first_seen")]
    run_start = min(starts) if starts else None
    points = []
    for row in instances:
        first = row.get("first_seen") or run_start
        if first and row.get("last_seen"):
            points += [(first, 1), (row["last_seen"], -1)]
    active = peak = 0
    for _, delta in sorted(points, key=lambda p: (p[0], -p[1])):
        active += delta
        peak = max(peak, active)
    return peak


# satu folder run -> satu baris di output/experiments.csv
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--log", required=True)
    ap.add_argument("--rate", type=int, required=True)
    ap.add_argument("--publish-s", type=float, required=True)
    ap.add_argument("--drain-s", type=float, required=True)
    ap.add_argument("--table", type=Path, required=True)
    args = ap.parse_args()

    d = args.run_dir
    load = lambda name, default: json.loads((d / name).read_text()) if (d / name).exists() else default
    metrics, cost = load("metrics.json", {}), load("cost.json", {})
    instances, clusters = load("instances.json", []), load("microclusters.json", [])
    detect = (d / "detect.txt").read_text() if (d / "detect.txt").exists() else ""
    score = dict(re.findall(r"(\w+)=([\d.]+)", detect))
    custody = (d / "verify.txt").read_text().strip() if (d / "verify.txt").exists() else "?"

    row = {
        "run": d.name, "log": args.log, "rate": args.rate,
        "events": metrics.get("events", ""),
        "publish_s": round(args.publish_s, 1), "drain_s": round(args.drain_s, 1),
        "instances_used": len(instances), "peak_concurrent": peak_concurrency(instances),
        "microclusters": len(clusters), "outlier_events": score.get("outliers", ""),
        "precision": score.get("precision", ""), "recall": score.get("recall", ""), "f1": score.get("f1", ""),
        "cost_usd": cost.get("total_cost", ""), "cost_per_1m_usd": cost.get("cost_per_1m_events", ""),
        "custody": custody,
    }
    new = not args.table.exists()
    with args.table.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    for k, v in row.items():
        print(f"  {k:16s} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
