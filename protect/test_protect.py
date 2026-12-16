"""Tes offline Protect: python -m unittest protect.test_protect -v"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from protect import hasher, verify


EVENT = {
    "event_id": 0,
    "ts_utc": "2005-06-03T15:42:50Z",
    "source": "sample.log",
    "line_no": 1,
    "raw": "RAS KERNEL FATAL example",
    "label": "KERNDTLB",
}


class ProtectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.evidence = self.root / "sample.log"
        self.evidence.write_bytes(b"- 1117838570 RAS KERNEL FATAL example\n")
        self.custody = self.root / "custody.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def make_chain(self):
        with patch.object(hasher, "CUSTODY_LOG", self.custody):
            hasher.log_evidence(self.evidence)
            batch_hash = hasher.log_batch([EVENT], 0, 0)
            hasher.log_evidence(self.evidence)
        return batch_hash

    def test_evidence_and_batch_chain_verify(self):
        self.make_chain()
        verify.verify_chain(self.custody, self.evidence)
        rows = [json.loads(x) for x in self.custody.read_text().splitlines()]
        self.assertEqual([r["seq"] for r in rows], [0, 1, 2])
        self.assertEqual(rows[0]["prev_hash"], "0" * 64)
        self.assertEqual(rows[1]["prev_hash"], rows[0]["record_hash"])
        self.assertEqual(rows[2]["prev_hash"], rows[1]["record_hash"])

    def test_batch_hash_matches_canonical_event_json(self):
        batch_hash = self.make_chain()
        canonical = (json.dumps(EVENT, sort_keys=True, ensure_ascii=False) + "\n").encode()
        self.assertEqual(batch_hash, hashlib.sha256(canonical).hexdigest())

    def test_tampered_middle_record_fails(self):
        self.make_chain()
        rows = [json.loads(x) for x in self.custody.read_text().splitlines()]
        rows[1]["sha256"] = "f" * 64
        self.custody.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        with self.assertRaises(verify.TamperError) as caught:
            verify.verify_chain(self.custody, self.evidence)
        # record_hash covers every field, so the edit is caught on the edited row itself.
        self.assertEqual(caught.exception.seq, 1)

    def test_tampered_metadata_field_fails(self):
        self.make_chain()
        rows = [json.loads(x) for x in self.custody.read_text().splitlines()]
        rows[1]["ts_utc"] = "2020-01-01T00:00:00.000Z"
        self.custody.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        with self.assertRaises(verify.TamperError) as caught:
            verify.verify_chain(self.custody, self.evidence)
        self.assertEqual(caught.exception.seq, 1)
        self.assertIn("record_hash", caught.exception.reason)

    def test_tampered_evidence_fails(self):
        self.make_chain()
        self.evidence.write_bytes(b"changed")
        with self.assertRaises(verify.TamperError):
            verify.verify_chain(self.custody, self.evidence)

    def test_empty_batch_rejected(self):
        with patch.object(hasher, "CUSTODY_LOG", self.custody):
            with self.assertRaises(ValueError):
                hasher.log_batch([], 0, 0)


if __name__ == "__main__":
    unittest.main()
