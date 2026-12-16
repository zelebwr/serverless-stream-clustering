"""Tes offline Collect: python -m unittest collect.test_producer -v"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from google.api_core.exceptions import AlreadyExists

from collect import producer


class ImmediateFuture:
    def __init__(self):
        self.acknowledged = False

    def result(self):
        self.acknowledged = True
        return "message-id"


class TestParsing(unittest.TestCase):
    def test_loghub_line_becomes_utc_event(self):
        event = producer.parse_line("- 1117838570 RAS KERNEL INFO ready", 7, 0, "x.log")
        self.assertEqual(event.ts_utc, "2005-06-03T22:42:50Z")
        self.assertEqual(event.event_id, 0)
        self.assertEqual(event.line_no, 7)
        self.assertEqual(event.raw, "RAS KERNEL INFO ready")
        self.assertEqual(event.label, "-")

    def test_anomaly_label_is_preserved_not_removed(self):
        event = producer.parse_line("101 1117838570 KERNEL FATAL", 1, 0, "x.log")
        self.assertTrue(event.is_anomaly)

    def test_bad_epoch_reports_original_line(self):
        with self.assertRaisesRegex(ValueError, "baris 9"):
            producer.parse_line("- bukan-epoch raw", 9, 0, "x.log")

    def test_range_uses_file_lines_and_restarts_event_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence.log"
            path.write_text(
                "- 1 first\n\n- 2 second\n- 3 third\n", encoding="utf-8"
            )
            events = list(producer.read_events(path, start=2, end=4))
        self.assertEqual([e.event_id for e in events], [0, 1])
        self.assertEqual([e.line_no for e in events], [3, 4])
        self.assertEqual([e.raw for e in events], ["second", "third"])


class TestRateLimiter(unittest.TestCase):
    def test_average_rate_uses_monotonic_schedule(self):
        now = [10.0]
        sleeps = []

        def fake_sleep(delay):
            sleeps.append(delay)
            now[0] += delay

        limiter = producer.RateLimiter(
            2, clock=lambda: now[0], sleeper=fake_sleep
        )
        limiter.wait()  # event pertama langsung
        limiter.wait()
        limiter.wait()
        self.assertEqual(sleeps, [0.5, 0.5])


class TestPubSubPublisher(unittest.TestCase):
    @patch.dict(os.environ, {"PUBSUB_EMULATOR_HOST": "127.0.0.1:8085"})
    @patch("google.cloud.pubsub_v1.PublisherClient")
    def test_emulator_publisher_creates_topic(self, client_type):
        client = client_type.return_value
        topic = "projects/test/topics/events"
        client.topic_path.return_value = topic

        producer.make_pubsub_publisher()

        client.create_topic.assert_called_once_with(request={"name": topic})

    @patch.dict(os.environ, {"PUBSUB_EMULATOR_HOST": "127.0.0.1:8085"})
    @patch("google.cloud.pubsub_v1.PublisherClient")
    def test_existing_emulator_topic_is_reused(self, client_type):
        client = client_type.return_value
        client.topic_path.return_value = "projects/test/topics/events"
        client.create_topic.side_effect = AlreadyExists("already exists")

        producer.make_pubsub_publisher()

        client.create_topic.assert_called_once()


class TestStreaming(unittest.TestCase):
    def test_batches_ack_before_custody_and_flush_remainder(self):
        events = [
            producer.parse_line(f"- {i + 1} message {i}", i + 1, i, "x.log")
            for i in range(5)
        ]
        futures = []
        batches = []

        def publish(event):
            future = ImmediateFuture()
            futures.append(future)
            return future

        def log_batch(items, start, end):
            self.assertTrue(all(f.acknowledged for f in futures))
            batches.append((len(items), start, end))

        count = producer.stream_events(
            events, publish, log_batch, rate=100, batch_size=2, pace=False
        )
        self.assertEqual(count, 5)
        self.assertEqual(batches, [(2, 0, 1), (2, 2, 3), (1, 4, 4)])

    def test_metrics_preserves_other_modules_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metrics.json"
            path.write_text('{"invocations": 8, "max_instances": 2}', encoding="utf-8")
            producer.update_metrics(5, 100, 1.23456, path)
            result = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(result["invocations"], 8)
        self.assertEqual(result["max_instances"], 2)
        self.assertEqual(result["events"], 5)
        self.assertEqual(result["rate"], 100)
        self.assertEqual(result["duration_s"], 1.235)

    def test_cli_dry_run_has_no_files_or_cloud_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "x.log"
            log.write_text("- 1 first\n- 2 second\n", encoding="utf-8")
            metrics = Path(tmp) / "metrics.json"
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = producer.main([str(log), "--dry-run", "--rate", "1"])
            lines = stdout.getvalue().splitlines()
            self.assertEqual(code, 0)
            self.assertEqual([json.loads(line)["event_id"] for line in lines], [0, 1])
            self.assertFalse(metrics.exists())
            self.assertIn("DRY-RUN: 2 event", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
