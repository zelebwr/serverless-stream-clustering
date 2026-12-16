"""Weighted DBSCAN on micro-cluster centers, then map outliers to evidence events."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from sklearn.cluster import DBSCAN

from common.config import (
    ASSIGNMENTS_JSON, MICROCLUSTERS_JSON, NORMAL_LABEL, OUTLIERS_CSV,
    SEVERITY_INDEX, SEVERITY_WEIGHT,
)

FIELDS = ["event_id", "ts_utc", "mc_id", "reason", "raw", "label"]


# baca file JSON berisi list
def load_list(path: str | Path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError(f"{path} harus berisi JSON list")
    return value


# pusat tiap micro-cluster = LS / N
def centers(clusters: list[dict]) -> np.ndarray:
    rows = []
    for cluster in clusters:
        n = int(cluster["N"])
        if n <= 0:
            raise ValueError(f"{cluster.get('mc_id')}: N harus > 0")
        rows.append(np.asarray(cluster["LS"], dtype=float) / n)
    return np.asarray(rows, dtype=float)


# INTI DETECT: DBSCAN pada pusat micro-cluster, bobot = N; label -1 = noise
def run_dbscan(clusters: list[dict], eps: float, min_samples: int) -> np.ndarray:
    if not clusters:
        return np.asarray([], dtype=int)
    weights = np.asarray([int(cluster["N"]) for cluster in clusters], dtype=int)
    return DBSCAN(eps=eps, min_samples=min_samples).fit_predict(
        centers(clusters), sample_weight=weights
    )


# alasan outlier: noise DBSCAN / kecil (N <= min-weight) / severity FATAL
def cluster_reasons(cluster: dict, dbscan_label: int, min_weight: int,
                    severity_threshold: float) -> list[str]:
    reasons = []
    n = int(cluster["N"])
    center = np.asarray(cluster["LS"], dtype=float) / n
    if int(dbscan_label) == -1:
        reasons.append("noise DBSCAN")
    if n <= min_weight:
        reasons.append(f"micro-cluster kecil N={n}")
    if center[SEVERITY_INDEX] >= severity_threshold:
        reasons.append("severity FATAL")
    return reasons


# mc_id -> alasan, hanya untuk micro-cluster yang ditandai
def outlier_reason_map(clusters: list[dict], eps: float, min_samples: int,
                       min_weight: int, severity_threshold: float) -> dict[str, str]:
    labels = run_dbscan(clusters, eps, min_samples)
    result = {}
    for cluster, label in zip(clusters, labels):
        reasons = cluster_reasons(cluster, int(label), min_weight, severity_threshold)
        if reasons:
            result[str(cluster["mc_id"])] = "; ".join(reasons)
    return result


# tulis semua event di micro-cluster outlier ke outliers.csv
def export_outliers(assignments: list[dict], reasons: dict[str, str],
                    path: str | Path = OUTLIERS_CSV) -> list[dict]:
    outliers = []
    for assignment in sorted(assignments, key=lambda row: int(row["event_id"])):
        mc_id = str(assignment["mc_id"])
        if mc_id in reasons:
            outliers.append({
                "event_id": int(assignment["event_id"]),
                "ts_utc": assignment["ts_utc"],
                "mc_id": mc_id,
                "reason": reasons[mc_id],
                "raw": assignment["raw"],
                "label": assignment["label"],
            })
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(outliers)
    return outliers


# bandingkan dengan label: TP, FP, TN, FN -> precision, recall, F1
def evaluate(assignments: list[dict], outlier_mc_ids: set[str]) -> dict:
    tp = fp = tn = fn = 0
    for row in assignments:
        predicted = str(row["mc_id"]) in outlier_mc_ids
        actual = row["label"] != NORMAL_LABEL
        if predicted and actual:
            tp += 1
        elif predicted and not actual:
            fp += 1
        elif not predicted and actual:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "labeled_anomalies": tp + fn,
        "precision": precision, "recall": recall, "f1": f1,
    }


# CLI: jalankan Detect dengan parameter yang sudah dibekukan
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--microclusters", type=Path, default=MICROCLUSTERS_JSON)
    parser.add_argument("--assignments", type=Path, default=ASSIGNMENTS_JSON)
    parser.add_argument("--output", type=Path, default=OUTLIERS_CSV)
    # Defaults are the frozen tuning configuration (BGL lines 1-1000); keep in sync
    # with output/frozen-config.json so an omitted flag cannot run an unfrozen config.
    parser.add_argument("--eps", type=float, default=0.5)
    parser.add_argument("--min-samples", type=int, default=2)
    parser.add_argument("--min-weight", type=int, default=1,
                        help="N <= threshold dianggap micro-cluster kecil")
    parser.add_argument("--severity-threshold", type=float, default=0.9 * SEVERITY_WEIGHT)
    args = parser.parse_args(argv)
    if args.eps <= 0 or args.min_samples <= 0 or args.min_weight < 0:
        parser.error("eps/min-samples harus > 0 dan min-weight harus >= 0")

    clusters = load_list(args.microclusters)
    assignments = load_list(args.assignments)
    reasons = outlier_reason_map(
        clusters, args.eps, args.min_samples, args.min_weight, args.severity_threshold
    )
    outliers = export_outliers(assignments, reasons, args.output)
    scores = evaluate(assignments, set(reasons))
    print(
        f"events={len(assignments)} outliers={len(outliers)} "
        f"labeled_anomalies={scores['labeled_anomalies']} "
        f"precision={scores['precision']:.6f} recall={scores['recall']:.6f} "
        f"f1={scores['f1']:.6f} tp={scores['tp']} fp={scores['fp']} "
        f"tn={scores['tn']} fn={scores['fn']}"
    )
    if scores["labeled_anomalies"] == 0:
        print("accuracy=NOT_EVALUATED (tidak ada anomali berlabel)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
