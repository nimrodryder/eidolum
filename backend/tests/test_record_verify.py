"""Daily verification of the locked record + site labels (2026-12-11).

End-to-end against a real Postgres 16 was also run by hand on 2026-12-11
(lock_record -> edit/delete calls -> verify_record -> /record/labels).
"""
import os
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.record_lock import GENESIS, fingerprint, seal


def _row(i, ticker="NVDA", target=100.0):
    return (i, 1, ticker, "bullish", target, datetime(2026, 1, 1), 90, f"https://s/{i}")


def _fake_db(batches, live_rows):
    db = MagicMock()

    def _execute(stmt, params=None):
        sql = str(stmt)
        res = MagicMock()
        if "FROM record_lock_batches" in sql:
            res.fetchall.return_value = [b for b in batches if b[0] > params["b"]][: params["n"]]
        else:
            lo, hi = params["after_id"], params["to_id"]
            res.fetchall.return_value = [r for r in live_rows if lo < r[0] <= hi]
        return res

    db.execute.side_effect = _execute
    return db


def _make_batches(rows, size):
    out, prev = [], GENESIS
    for n, k in enumerate(range(0, len(rows), size), start=1):
        chunk = rows[k:k + size]
        blob = b"".join(fingerprint(r) for r in chunk)
        s = seal(prev, blob)
        out.append((n, chunk[0][0], chunk[-1][0], prev, s, [r[0] for r in chunk], blob,
                    datetime(2026, 12, 9, tzinfo=timezone.utc)))
        prev = s
    return out


class TestVerify(unittest.TestCase):
    def test_finds_changed_and_deleted_calls_only(self):
        from services.record_verify import verify_record
        rows = [_row(i) for i in range(1, 11)]
        batches = _make_batches(rows, 4)
        live = [r for r in rows if r[0] != 6]          # call 6 removed
        live[2] = _row(3, ticker="AMD")                 # call 3 edited
        live[7] = _row(9, target=100.0)                 # same values: not a change
        out = verify_record(_fake_db(batches, live), batches_per_query=2)
        self.assertEqual(out["batches"], 3)
        self.assertEqual(out["calls_locked"], 10)
        self.assertEqual(out["locked_through_id"], 10)
        self.assertEqual(out["changed_ids"], [3])
        self.assertEqual(out["deleted_ids"], [6])
        self.assertEqual(out["broken_batches"], [])

    def test_tampered_seal_is_reported(self):
        from services.record_verify import verify_record
        rows = [_row(i) for i in range(1, 9)]
        batches = _make_batches(rows, 4)
        b = list(batches[0])
        b[4] = "00" * 32
        batches[0] = tuple(b)
        out = verify_record(_fake_db(batches, rows))
        self.assertEqual(out["broken_batches"], [1, 2])   # batch 2 no longer chains


class TestLabels(unittest.TestCase):
    def test_label_rules(self):
        from routers.record_lock import label_for
        s = {"available": True, "from_id": 5, "locked_through_id": 100,
             "_changed": {7}, "_deleted": {8}}
        self.assertEqual(label_for(s, 6), "locked")
        self.assertEqual(label_for(s, 7), "corrected")
        self.assertEqual(label_for(s, 8), "corrected")
        self.assertIsNone(label_for(s, 101))
        self.assertIsNone(label_for(s, 4))
        self.assertIsNone(label_for({"available": False}, 6))

    def test_corrections_have_plain_fields(self):
        from services.record_corrections import CORRECTIONS, explained_calls
        for c in CORRECTIONS:
            for k in ("date", "title", "what", "calls"):
                self.assertIn(k, c)
        self.assertGreater(explained_calls(), 0)


if __name__ == "__main__":
    unittest.main()
