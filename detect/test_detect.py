"""Tes offline Detect: python -m unittest detect.test_detect -v"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from common.config import D, NORMAL_LABEL, SEVERITY_INDEX, SEVERITY_WEIGHT
from detect import export_microclusters, offline_dbscan
from detect.offline_dbscan import (
    cluster_reasons, evaluate, export_outliers, run_dbscan,
)


class FakeDoc:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = data

    def to_dict(self):
        return self._data


class FakeCollection:
    def __init__(self, docs):
        self._docs = docs

    def stream(self):
        return iter(self._docs)


class FakeDB:
    def __init__(self, collections):
        self._collections = collections

    def collection(self, name):
        return FakeCollection(self._collections[name])


class DetectTest(unittest.TestCase):
    def mc(self, mc_id, n, severity=0.0):
        ls = np.zeros(D)
        ls[SEVERITY_INDEX] = n * severity
        return {"mc_id": mc_id, "N": n, "LS": ls.tolist(), "SS": ls.tolist()}

    def test_export_uses_microcluster_json_contract(self):
        from extract.microcluster import MicroCluster

        mc = MicroCluster.new("mc_b", np.ones(D), 111.0)
        mc.absorb(np.ones(D) * 3.0, 222.0)
        data = mc.to_firestore()
        assignments = [
            {"event_id": 2, "mc_id": "mc_b", "ts_utc": "2005-06-03T15:42:52Z",
             "source": "x.log", "line_no": 3, "raw": "c", "label": "-"},
            {"event_id": 0, "mc_id": "mc_b", "ts_utc": "2005-06-03T15:42:50Z",
             "source": "x.log", "line_no": 1, "raw": "a", "label": "-"},
            {"event_id": 1, "mc_id": "mc_b", "ts_utc": "2005-06-03T15:42:51Z",
             "source": "x.log", "line_no": 2, "raw": "b", "label": "-"},
        ]
        db = FakeDB({
            "microclusters": [FakeDoc("mc_b", data)],
            "assignments": [FakeDoc(str(row["event_id"]), row) for row in assignments],
        })
        with tempfile.TemporaryDirectory() as tmp:
            mc_path = Path(tmp) / "microclusters.json"
            as_path = Path(tmp) / "assignments.json"
            counts = export_microclusters.export_firestore(db, mc_path, as_path)
            exported_mc = json.loads(mc_path.read_text(encoding="utf-8"))
            exported_as = json.loads(as_path.read_text(encoding="utf-8"))

        self.assertEqual(counts, (1, 3))
        expected = MicroCluster.from_firestore("mc_b", data).to_json()
        self.assertEqual(exported_mc, [expected])
        self.assertEqual(
            sorted(exported_mc[0]), [
                "LS", "N", "SS", "center", "first_ts", "last_ts", "mc_id", "radius"
            ],
        )
        self.assertEqual([row["event_id"] for row in exported_as], [0, 1, 2])

    def test_three_outlier_rules_and_reason_order(self):
        cluster = self.mc("mc_bad", 1, SEVERITY_WEIGHT)
        reasons = cluster_reasons(cluster, -1, min_weight=2, severity_threshold=1.8)
        self.assertEqual(reasons, ["noise DBSCAN", "micro-cluster kecil N=1", "severity FATAL"])

    def test_dbscan_uses_ls_divided_by_n(self):
        a, b = self.mc("a", 1), self.mc("b", 10)
        labels = run_dbscan([a, b], eps=0.5, min_samples=1)
        self.assertEqual(labels[0], labels[1])

        captured = {}

        class FakeDBSCAN:
            def __init__(self, eps, min_samples):
                captured["params"] = (eps, min_samples)

            def fit_predict(self, X, sample_weight=None):
                captured["X"] = X
                captured["sample_weight"] = sample_weight
                return np.zeros(len(X), dtype=int)

        with patch.object(offline_dbscan, "DBSCAN", FakeDBSCAN):
            run_dbscan([a, b], eps=0.5, min_samples=1)
        self.assertEqual(captured["params"], (0.5, 1))
        self.assertEqual(np.asarray(captured["sample_weight"]).tolist(), [1, 10])
        # Both rows are the same center even though N differs (LS is divided by N).
        self.assertTrue(np.allclose(captured["X"][0], captured["X"][1]))

    def test_outlier_csv_and_event_metrics(self):
        assignments = [
            {"event_id": 1, "ts_utc": "2005-06-03T15:42:51Z", "mc_id": "mc_bad",
             "source": "x.log", "line_no": 2, "raw": "KERNEL FATAL x", "label": "KERNDTLB"},
            {"event_id": 0, "ts_utc": "2005-06-03T15:42:50Z", "mc_id": "mc_ok",
             "source": "x.log", "line_no": 1, "raw": "KERNEL INFO y", "label": NORMAL_LABEL},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "outliers.csv"
            outliers = export_outliers(assignments, {"mc_bad": "noise DBSCAN"}, path)
            lines = path.read_text(encoding="utf-8").splitlines()

        self.assertEqual(lines[0], "event_id,ts_utc,mc_id,reason,raw,label")
        self.assertEqual(len(lines), 2)
        self.assertEqual([row["event_id"] for row in outliers], [1])
        self.assertEqual(outliers[0]["reason"], "noise DBSCAN")
        scores = evaluate(assignments, {"mc_bad"})
        self.assertEqual(
            (scores["tp"], scores["fp"], scores["tn"], scores["fn"]), (1, 0, 1, 0)
        )
        self.assertEqual(scores["labeled_anomalies"], 1)
        self.assertEqual(scores["precision"], 1.0)
        self.assertEqual(scores["recall"], 1.0)
        self.assertEqual(scores["f1"], 1.0)

    def test_cli_defaults_use_frozen_parameters(self):
        # N=2 is only "small" under the old min-weight=2 default, not the frozen min-weight=1.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clusters_path = root / "microclusters.json"
            assignments_path = root / "assignments.json"
            output_path = root / "outliers.csv"
            clusters_path.write_text(json.dumps([self.mc("mc_two", 2)]), encoding="utf-8")
            assignments_path.write_text(json.dumps([
                {"event_id": 0, "ts_utc": "2005-06-03T15:42:50Z", "mc_id": "mc_two",
                 "raw": "KERNEL INFO y", "label": NORMAL_LABEL}
            ]), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                code = offline_dbscan.main([
                    "--microclusters", str(clusters_path),
                    "--assignments", str(assignments_path),
                    "--output", str(output_path),
                ])
            lines = output_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["event_id,ts_utc,mc_id,reason,raw,label"])

    def test_no_positive_labels_is_not_an_accuracy_claim(self):
        rows = [{"event_id": 0, "mc_id": "a", "label": NORMAL_LABEL}]
        scored = evaluate(rows, set())
        self.assertEqual(scored["labeled_anomalies"], 0)
        self.assertEqual((scored["tp"], scored["fp"], scored["fn"]), (0, 0, 0))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clusters_path = root / "microclusters.json"
            assignments_path = root / "assignments.json"
            output_path = root / "outliers.csv"
            clusters_path.write_text(json.dumps([self.mc("mc_ok", 5)]), encoding="utf-8")
            assignments_path.write_text(json.dumps([
                {"event_id": 0, "ts_utc": "2005-06-03T15:42:50Z", "mc_id": "mc_ok",
                 "raw": "KERNEL INFO y", "label": NORMAL_LABEL}
            ]), encoding="utf-8")
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = offline_dbscan.main([
                    "--microclusters", str(clusters_path),
                    "--assignments", str(assignments_path),
                    "--output", str(output_path),
                ])
            lines = output_path.read_text(encoding="utf-8").splitlines()

        self.assertEqual(code, 0)
        self.assertEqual(lines, ["event_id,ts_utc,mc_id,reason,raw,label"])
        self.assertIn("labeled_anomalies=0", stdout.getvalue())
        self.assertIn("accuracy=NOT_EVALUATED", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
