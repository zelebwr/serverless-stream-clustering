"""Tes modul Extract. Jalankan: python -m unittest extract.test_extract -v"""
import base64
import unittest
from types import SimpleNamespace

import numpy as np

from common.config import D, SEVERITY_INDEX
from common.schema import Event
from extract import main
from extract.features import token_bucket, to_vector
from extract.microcluster import MicroCluster, choose_cluster
from extract.store import InMemoryStore


def ev(i, raw, label="-"):
    return Event(i, "2005-06-03T15:42:50Z", "test.log", i + 1, raw, label)


class TestFeatures(unittest.TestCase):
    def test_dimension(self):
        self.assertEqual(to_vector("RAS KERNEL INFO generating core.123").shape, (D,))

    def test_hash_is_stable(self):
        # MD5 harus selalu memberi ember yang sama (beda dengan hash() bawaan Python)
        self.assertEqual(token_bucket("kernel"), token_bucket("kernel"))

    def test_numbers_ignored(self):
        a = to_vector("R02-M1 RAS KERNEL INFO generating core.123")
        b = to_vector("R17-M0 RAS KERNEL INFO generating core.9999")
        self.assertTrue(np.allclose(a, b))

    def test_fatal_has_high_severity(self):
        self.assertGreater(to_vector("RAS KERNEL FATAL data TLB error")[SEVERITY_INDEX],
                           to_vector("RAS KERNEL INFO generating core")[SEVERITY_INDEX])


class TestMicroCluster(unittest.TestCase):
    def test_cf_math(self):
        mc = MicroCluster.new("a", np.ones(D), 0)
        mc.absorb(np.ones(D) * 3, 10)
        self.assertEqual(mc.N, 2)
        self.assertTrue(np.allclose(mc.center(), 2))          # (1+3)/2
        self.assertAlmostEqual(mc.radius(), np.sqrt(D))       # tiap dimensi berjarak 1 dari center
        self.assertEqual((mc.first_ts, mc.last_ts), (0, 10))

    def test_firestore_roundtrip(self):
        mc = MicroCluster.new("a", to_vector("kernel fatal"), 5)
        back = MicroCluster.from_firestore("a", mc.to_firestore())
        self.assertTrue(np.allclose(back.LS, mc.LS) and np.allclose(back.SS, mc.SS))

    def test_similar_joins_different_new(self):
        mc = MicroCluster.new("a", to_vector("RAS KERNEL INFO generating core.1"), 0)
        self.assertEqual(choose_cluster(to_vector("RAS KERNEL INFO generating core.2"), [mc])[1], "absorb")
        self.assertEqual(choose_cluster(to_vector("ciod FATAL Error reading message prefix"), [mc])[1], "new")


class TestProcessEvent(unittest.TestCase):
    def test_duplicate_is_ignored(self):
        store = InMemoryStore()
        main.process_event(ev(0, "RAS KERNEL INFO generating core.1"), store)
        r = main.process_event(ev(0, "RAS KERNEL INFO generating core.1"), store)
        self.assertEqual(r["reason"], "duplicate")
        self.assertEqual(store.get_clusters()[0].N, 1)

    def test_handle_decodes_pubsub_message(self):
        store = InMemoryStore()
        main._store = store
        data = base64.b64encode(ev(7, "RAS KERNEL INFO x").to_bytes()).decode()
        main.handle(SimpleNamespace(data={"message": {"data": data}}))
        self.assertIn(7, store.assignments)

    def test_handle_skips_broken_message(self):
        main._store = InMemoryStore()
        main.handle(SimpleNamespace(data={"message": {"data": base64.b64encode(b"bukan json").decode()}}))
        self.assertEqual(main._store.assignments, {})

    def test_local_parser_matches_producer_crlf_and_whitespace(self):
        from collect.producer import parse_line as producer_parse
        from extract.local_run import parse_line as local_parse

        line = "-   1117838570  RAS KERNEL INFO generating core.123\r\n"
        expected = producer_parse(line, 7, 0, "sample.log")
        actual = local_parse(line, 7, 0, "sample.log")
        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
