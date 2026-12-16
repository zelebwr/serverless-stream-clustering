"""Modul DETECT: cari event aneh dengan DBSCAN pada center micro-cluster.

Jalankan dari root repo:
    python detect/offline_dbscan.py --eps 0.5 --min-samples 3
    python detect/offline_dbscan.py --tune     (HANYA untuk BGL baris 1-1000)
"""
import argparse
import csv
import json
import sys
from itertools import product
from pathlib import Path

import numpy as np
from sklearn.cluster import DBSCAN

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.config import SEVERITY_INDEX, SEVERITY_WEIGHT


def find_outliers(clusters, eps, min_samples, min_weight, severity_threshold):
    """Hasil: {mc_id: alasan} untuk micro-cluster outlier."""
    if not clusters:
        return {}
    n = np.array([c["N"] for c in clusters])
    # center = LS / N
    centers = np.array([c["LS"] for c in clusters], dtype=float) / n[:, None]
    # bobot N, supaya cluster berisi 50 event dihitung 50 titik
    labels = DBSCAN(eps=eps, min_samples=min_samples).fit(centers, sample_weight=n).labels_

    outliers = {}
    for c, center, size, label in zip(clusters, centers, n, labels):
        reasons = []
        if label == -1:
            reasons.append("noise DBSCAN")
        if size <= min_weight:
            reasons.append(f"micro-cluster kecil N={size}")
        # error FATAL bisa sering berulang sehingga tidak jadi noise
        if center[SEVERITY_INDEX] >= severity_threshold * SEVERITY_WEIGHT:
            reasons.append("severity FATAL")
        if reasons:
            outliers[c["mc_id"]] = "; ".join(reasons)
    return outliers


def evaluate(assignments, outliers):
    """Precision, recall, F1. Label cuma dipakai untuk evaluasi."""
    tp = fp = fn = 0
    for a in assignments:
        predicted = a["mc_id"] in outliers
        actual = a["label"] != "-"
        tp += predicted and actual
        fp += predicted and not actual
        fn += actual and not predicted
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def tune(clusters, assignments):
    """Grid search parameter, tampilkan 10 terbaik."""
    # baris 1001-2000 disimpan untuk uji akhir
    if any(int(a["line_no"]) > 1000 for a in assignments):
        sys.exit("Tuning ditolak: ada data di luar baris 1-1000.")
    results = []
    for params in product([0.1, 0.2, 0.3, 0.5, 0.7, 1.0, 1.5],  # eps
                          [2, 3, 5, 10, 20],                    # min_samples
                          [0, 1, 2, 3, 5],                      # min_weight
                          [0.7, 0.9, 1.01]):                    # severity_threshold
        results.append((evaluate(assignments, find_outliers(clusters, *params)), params))
    # utamakan recall >= 0.95, lalu F1
    results.sort(key=lambda r: (r[0]["recall"] >= 0.95, r[0]["f1"]), reverse=True)
    print("eps  min_samples  min_weight  sev  | precision recall F1")
    for m, (eps, ms, mw, sev) in results[:10]:
        print(f"{eps:<4} {ms:<12} {mw:<11} {sev:<4} | "
              f"{m['precision']:.3f}     {m['recall']:.3f}  {m['f1']:.3f}")


def main():
    p = argparse.ArgumentParser(description="DBSCAN offline pada micro-cluster")
    p.add_argument("--eps", type=float, default=0.5)
    p.add_argument("--min-samples", type=int, default=3)
    p.add_argument("--min-weight", type=int, default=2)
    p.add_argument("--severity-threshold", type=float, default=0.9)
    p.add_argument("--dir", default="output", help="folder input dan output")
    p.add_argument("--tune", action="store_true", help="cari parameter terbaik")
    args = p.parse_args()

    folder = Path(args.dir)
    clusters = json.loads((folder / "microclusters.json").read_text(encoding="utf-8"))
    assignments = json.loads((folder / "assignments.json").read_text(encoding="utf-8"))

    if args.tune:
        tune(clusters, assignments)
        return

    outliers = find_outliers(clusters, args.eps, args.min_samples,
                             args.min_weight, args.severity_threshold)
    rows = sorted((a for a in assignments if a["mc_id"] in outliers),
                  key=lambda a: int(a["event_id"]))
    columns = ["event_id", "ts_utc", "mc_id", "reason", "raw", "label"]
    with open(folder / "outliers.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for a in rows:
            writer.writerow({**a, "reason": outliers[a["mc_id"]]})

    print(f"{len(outliers)}/{len(clusters)} micro-cluster outlier, "
          f"{len(rows)} event -> {folder / 'outliers.csv'}")
    # Thunderbird tidak punya label anomali
    if not any(a["label"] != "-" for a in assignments):
        print("Tidak ada label anomali, akurasi tidak dihitung.")
        return
    m = evaluate(assignments, outliers)
    print(f"TP={m['tp']} FP={m['fp']} FN={m['fn']}")
    print(f"Precision={m['precision']:.3f} Recall={m['recall']:.3f} F1={m['f1']:.3f}")


if __name__ == "__main__":
    main()
