"""Tes offline Report: python -m unittest report.test_report -v"""
import json
import math
import tempfile
import unittest
from pathlib import Path

from common.schema import Event
from report import cost, metrics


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
    def __init__(self, docs):
        self._docs = docs

    def collection(self, name):
        return FakeCollection(self._docs[name])


class ReportTest(unittest.TestCase):
    def test_cost_components_and_total(self):
        fixture = {
            "events": 1_000_000,
            "invocations": 1_000_000,
            "avg_exec_ms": 100.0,
            "memory_mb": 256,
            "vcpu": 1.0,
            "pubsub_bytes": 1024 ** 4,
        }
        result = cost.estimate_cost(fixture)
        # 1M requests * $0.40/1M
        self.assertAlmostEqual(result["request_cost"], 0.40, places=9)
        # 1M * 0.1s = 100_000 billed seconds; * 0.25 GiB * $0.0000025
        self.assertAlmostEqual(result["memory_cost"], 0.0625, places=9)
        # 100_000 billed seconds * 1 vCPU * $0.000024
        self.assertAlmostEqual(result["vcpu_cost"], 2.40, places=9)
        # 1 TiB * $40.0
        self.assertAlmostEqual(result["pubsub_cost"], 40.0, places=9)
        self.assertAlmostEqual(result["total_cost"], 42.8625, places=9)
        self.assertAlmostEqual(result["cost_per_1m_events"], 42.8625, places=9)
        self.assertEqual(result["currency"], "USD")
        self.assertEqual(result["pricing_model"], "gross-pay-as-you-go-before-free-tier")
        self.assertTrue(result["sources"])

    def test_zero_events_cost_is_finite_zero(self):
        fixture = {
            "events": 0,
            "invocations": 0,
            "avg_exec_ms": 0.0,
            "memory_mb": 256,
            "vcpu": 1.0,
            "pubsub_bytes": 0,
        }
        result = cost.estimate_cost(fixture)
        self.assertEqual(result["cost_per_1m_events"], 0.0)
        self.assertTrue(math.isfinite(result["cost_per_1m_events"]))
        self.assertEqual(result["total_cost"], 0.0)

    def test_summarize_instances_counts_and_weighted_average(self):
        rows = [
            {"instance_id": "aaa", "count": 2, "exec_ms_total": 100.0},
            {"instance_id": "bbb", "count": 3, "exec_ms_total": 50.0},
            {"instance_id": "ccc", "count": 5, "exec_ms_total": 100.0},
        ]
        summary = metrics.summarize_instances(rows)
        self.assertEqual(summary["processed_events"], 10)
        self.assertEqual(summary["observed_instances"], 3)
        # (100 + 50 + 100) / 10 = 25.0 ms, weighted by event count
        self.assertAlmostEqual(summary["pre_write_avg_exec_ms"], 25.0, places=9)

        db = FakeDB({"instances": [
            FakeDoc("aaa", {"count": 2, "exec_ms_total": 100.0,
                            "first_seen": "2026-12-16T00:00:00Z",
                            "last_seen": "2026-12-16T00:00:01Z"}),
            FakeDoc("bbb", {"count": 3, "exec_ms_total": 50.0}),
        ]})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "instances.json"
            exported = metrics.export_instances(db, path)
        self.assertEqual([row["instance_id"] for row in exported], ["aaa", "bbb"])
        self.assertEqual(sorted(exported[0]), [
            "count", "exec_ms_total", "first_seen", "instance_id", "last_seen"
        ])

    def test_metrics_merge_preserves_collect_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metrics_path = root / "metrics.json"
            assignments_path = root / "assignments.json"
            metrics_path.write_text(json.dumps({
                "events": 1000, "rate": 20, "duration_s": 50.0, "sentinel": "keep-me"
            }), encoding="utf-8")
            assignments_path.write_text(json.dumps([{
                "event_id": 0, "ts_utc": "2005-06-03T15:42:50Z", "mc_id": "mc_a",
                "source": "x.log", "line_no": 1, "raw": "RAS KERNEL INFO x", "label": "-",
            }]), encoding="utf-8")
            instances = [{"instance_id": "aaa", "count": 4, "exec_ms_total": 12.0}]

            merged = metrics.merge_metrics(metrics_path, instances, assignments_path)

        self.assertEqual(merged["events"], 1000)
        self.assertEqual(merged["rate"], 20)
        self.assertEqual(merged["duration_s"], 50.0)
        self.assertEqual(merged["sentinel"], "keep-me")
        self.assertEqual(merged["invocations"], 4)
        self.assertEqual(merged["max_instances"], 1)
        self.assertEqual(merged["avg_exec_ms"], 3.0)
        self.assertEqual(merged["memory_mb"], 256)
        self.assertEqual(merged["vcpu"], 1.0)
        self.assertEqual(merged["observed_instances"], 1)
        self.assertEqual(merged["metrics_source"], "firestore-pre-write-proxy")

    def test_dashboard_reports_missing_metric_fields(self):
        from report.dashboard import missing_metric_fields

        self.assertEqual(missing_metric_fields({"events": 20}), [
            "duration_s", "invocations", "max_instances",
            "avg_exec_ms", "memory_mb", "pubsub_bytes",
        ])
        complete = {
            "events": 1, "duration_s": 1.0, "invocations": 1, "max_instances": 1,
            "avg_exec_ms": 1.0, "memory_mb": 256, "pubsub_bytes": 1000,
        }
        self.assertEqual(missing_metric_fields(complete), [])

    def test_pubsub_bytes_uses_canonical_event_json_with_1kb_minimum(self):
        small = {
            "event_id": 0, "ts_utc": "2005-06-03T15:42:50Z", "mc_id": "mc_a",
            "source": "x.log", "line_no": 1, "raw": "short", "label": "-",
        }
        large_raw = "RAS KERNEL INFO " + ("x" * 2000)
        large = {
            "event_id": 1, "ts_utc": "2005-06-03T15:42:51Z", "mc_id": "mc_a",
            "source": "x.log", "line_no": 2, "raw": large_raw, "label": "-",
        }
        large_event = Event(1, "2005-06-03T15:42:51Z", "x.log", 2, large_raw, "-")
        self.assertGreater(len(large_event.to_bytes()), 1000)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "assignments.json"
            path.write_text(json.dumps([small, large]), encoding="utf-8")
            total = metrics.pubsub_bytes_from_assignments(path)

        self.assertEqual(total, 1000 + len(large_event.to_bytes()))


if __name__ == "__main__":
    unittest.main()
