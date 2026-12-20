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


class TestSealDates(unittest.TestCase):
    """2026-12-19: the site shows each call's seal date and whether the seal is
    older than the call's check day (never implying calls before 9 Dec 2026
    were sealed from the start)."""

    def test_check_day_prefers_evaluation_date(self):
        from datetime import timedelta
        from routers.record_lock import check_day
        said = datetime(2026, 12, 12)
        self.assertEqual(check_day(datetime(2027, 3, 12), said, 90), datetime(2027, 3, 12))
        self.assertEqual(check_day(None, said, 90), said + timedelta(days=90))
        self.assertIsNone(check_day(None, None, 90))
        self.assertIsNone(check_day(None, said, None))

    def test_sealed_before_check_day_mixes_aware_and_naive(self):
        from routers.record_lock import sealed_before_check_day
        sealed = datetime(2026, 12, 13, 23, 39, tzinfo=timezone.utc)
        self.assertTrue(sealed_before_check_day(sealed, datetime(2027, 3, 12)))
        self.assertFalse(sealed_before_check_day(sealed, datetime(2025, 9, 2)))
        self.assertIsNone(sealed_before_check_day(sealed, None))
        self.assertIsNone(sealed_before_check_day(None, datetime(2027, 1, 1)))

    def test_seals_for_uses_the_group_of_each_call(self):
        from routers.record_lock import seals_for, sealed_at_for
        first = datetime(2026, 12, 9, 11, 6, tzinfo=timezone.utc)
        later = datetime(2026, 12, 13, 23, 39, tzinfo=timezone.utc)
        s = {"_group_rows": [(1, 100, first), (101, 150, later)]}
        self.assertEqual(sealed_at_for(s, 50), first)
        self.assertEqual(sealed_at_for(s, 120), later)
        self.assertIsNone(sealed_at_for(s, 151))
        db = MagicMock()
        res = MagicMock()
        res.fetchall.return_value = [
            (50, datetime(2025, 9, 2), datetime(2025, 6, 1), 90),    # checked before the seal
            (120, datetime(2027, 3, 12), datetime(2026, 12, 12), 90),  # open when sealed
        ]
        db.execute.return_value = res
        out = seals_for(db, s, [50, 120, 151])
        self.assertEqual(out["50"], {"sealed_at": first.isoformat(), "before_check_day": False})
        self.assertEqual(out["120"], {"sealed_at": later.isoformat(), "before_check_day": True})
        self.assertNotIn("151", out)
        self.assertEqual(seals_for(db, s, []), {})

    def test_group_file_lets_anyone_recompute_the_seal(self):
        import hashlib
        from routers.record_lock import get_record_group
        rows = [_row(i) for i in range(1, 6)]
        (b,) = _make_batches(rows, 5)
        db = MagicMock()
        res = MagicMock()
        res.fetchone.return_value = (b[0], b[1], b[2], 5, b[7], b[3], b[4], b[5], b[6])
        db.execute.return_value = res
        fn = getattr(get_record_group, "__wrapped__", get_record_group)
        out = fn(MagicMock(), 1, db)
        self.assertEqual([c[0] for c in out["calls"]], [1, 2, 3, 4, 5])
        h = hashlib.sha256()
        h.update(out["prev_seal"].encode("ascii"))
        h.update(b"\n")
        h.update(b"".join(bytes.fromhex(c[1]) for c in out["calls"]))
        self.assertEqual(h.hexdigest(), out["seal"])
        self.assertEqual(out["calls"][0][1], fingerprint(rows[0]).hex())

    def test_check_says_unknown_for_an_id_with_no_call(self):
        from routers.record_lock import check_call
        db = MagicMock()
        none = MagicMock(); none.fetchone.return_value = None
        db.execute.return_value = none
        self.assertEqual(check_call(db, 999999999)["status"], "unknown")
        exists = MagicMock(); exists.fetchone.return_value = (1,)
        db.execute.side_effect = [none, exists]
        self.assertEqual(check_call(db, 790000)["status"], "not_yet")


    def _summary(self, url, target=450.0):
        from routers.record_lock import _call_summary
        db = MagicMock()
        r = MagicMock()
        r.fetchone.return_value = ("LH", "bullish", target, datetime(2026, 12, 9), 365, None, "pending",
                                   9, "Some Firm", url, None, None)
        db.execute.return_value = r
        return _call_summary(db, 781400, datetime(2026, 12, 13, tzinfo=timezone.utc))

    def test_wall_st_call_keeps_target_and_source_off_the_public_check(self):
        out = self._summary("https://www.marketbeat.com/stocks/NYSE/LH/forecast/")
        self.assertIsNone(out["call"]["target_price"])
        self.assertIsNone(out["call"]["source_url"])
        self.assertEqual(out["call"]["withheld"], ["target_price", "source_url"])
        self.assertFalse(out["fingerprint_recomputable"])
        self.assertIn("can't be recomputed", out["fingerprint_note"])
        # what the call is, and its check day, still show
        self.assertEqual(out["call"]["ticker"], "LH")
        self.assertEqual(out["call"]["forecaster_name"], "Some Firm")
        self.assertTrue(out["sealed_before_check_day"])

    def test_a_call_with_no_source_link_is_treated_like_wall_st(self):
        out = self._summary(None)
        self.assertFalse(out["fingerprint_recomputable"])
        self.assertIsNone(out["call"]["target_price"])

    def test_youtube_and_x_calls_keep_their_public_link_and_target(self):
        for url in ("https://www.youtube.com/watch?v=EwycJdVYS8c", "https://youtu.be/EwycJdVYS8c",
                    "https://x.com/someone/status/1", "https://mobile.twitter.com/someone/status/1"):
            out = self._summary(url, target=30.0)
            self.assertEqual(out["call"]["source_url"], url)
            self.assertEqual(out["call"]["target_price"], 30.0)
            self.assertTrue(out["fingerprint_recomputable"])
            self.assertNotIn("withheld", out["call"])

    def test_lookalike_hosts_are_not_social(self):
        from routers.record_lock import is_public_social_call
        self.assertFalse(is_public_social_call("https://notyoutube.com/watch?v=1"))
        self.assertFalse(is_public_social_call("https://x.com.evil.example/post"))
        self.assertFalse(is_public_social_call("not a url"))


if __name__ == "__main__":
    unittest.main()
