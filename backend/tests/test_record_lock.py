"""Locked record (2026-12): fingerprints and chained seals.

End-to-end (job + check against a real Postgres 16) was run by hand on
2026-12-08: 10,000 calls sealed in 2 batches; an outcome update stays
"locked", a target edit flips only that call to "changed", a deleted call
reads "deleted", fresh calls read "not_yet".
"""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.record_lock import FINGERPRINT_COLUMNS, GENESIS, fingerprint, seal

ROW = (7, 3, "nvda", "bullish", 210.0, datetime(2026, 11, 20, 14, 0), 90, "https://x/1")


class TestRecordLock(unittest.TestCase):
    def test_columns_exclude_fields_that_change_later(self):
        for col in ("outcome", "actual_return", "alpha", "evaluation_date", "evaluated_at"):
            self.assertNotIn(col, FINGERPRINT_COLUMNS)

    def test_fingerprint_is_stable_and_normalized(self):
        a = fingerprint(ROW)
        self.assertEqual(len(a), 32)
        self.assertEqual(a, fingerprint(ROW))
        self.assertEqual(a, fingerprint((7, 3, " NVDA ", "bullish", 210, ROW[5], 90, "https://x/1 ")))

    def test_any_defining_field_changes_the_fingerprint(self):
        base = fingerprint(ROW)
        for i, v in enumerate([8, 4, "AMD", "bearish", 211.0, datetime(2026, 11, 21), 30, "https://y"]):
            changed = list(ROW)
            changed[i] = v
            self.assertNotEqual(base, fingerprint(tuple(changed)), FINGERPRINT_COLUMNS[i])

    def test_seal_chains_previous_batches(self):
        blob = fingerprint(ROW)
        s1 = seal(GENESIS, blob)
        self.assertEqual(s1, seal(None, blob))
        self.assertNotEqual(seal(s1, blob), seal("0" * 64, blob))
        self.assertNotEqual(s1, seal(GENESIS, blob[:-1] + b"\x00"))


if __name__ == "__main__":
    unittest.main()
