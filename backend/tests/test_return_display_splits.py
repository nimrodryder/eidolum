"""A call's shown return must not treat a stock split as the move.

price_bars holds some tickers unadjusted around a split. SITM split 3:1 on
2026-12-07 and the split table missed it, so the call page showed -49.6% on a
call scored as a hit at about +51% (live re-check 2026-12-26).

Run with:
    cd backend
    python -m unittest tests.test_return_display_splits -v
"""
import os
import sys
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from services import return_display as rd  # noqa: E402

D0, D1 = date(2026, 10, 1), date(2026, 12, 20)
SPLIT_DAY = date(2026, 12, 7)


class _Res:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class _Db:
    """Answers the three queries return_display makes: closes, jumps
    (ticker, bar_date, close, prev, next), split table."""

    def __init__(self, closes, jumps=(), listed=()):
        self.closes, self.jumps, self.listed = closes, list(jumps), list(listed)
        self.sqls = []

    def begin_nested(self):
        return mock.MagicMock(__enter__=lambda s: s, __exit__=lambda s, *a: False)

    def execute(self, sql, params):
        sql = str(sql)
        self.sqls.append(sql)
        if "LAG(close)" in sql:
            return _Res([j for j in self.jumps if j[0] in params["tks"]])
        if "fmp_splits" in sql:
            return _Res([l for l in self.listed if l[0] in params["tks"]])
        return _Res([(i, self.closes.get((tk, td))) for i, tk, td in
                     zip(params["idxs"], params["tks"], params["tds"])])


def _sitm_db(listed=()):
    return _Db({("SITM", D0): 268.0, ("SITM", D1): 135.2},
               jumps=[("SITM", SPLIT_DAY, 135.0, 405.0, 136.0)], listed=listed)


class SplitRatioTest(unittest.TestCase):
    def test_lasting_three_for_one(self):
        self.assertAlmostEqual(rd.split_ratio(405, 135, 136), 1 / 3, places=3)

    def test_reverse_split(self):
        self.assertAlmostEqual(rd.split_ratio(0.5, 5.02, 5.1), 10.04, places=2)

    def test_one_day_glitch_is_not_a_split(self):
        self.assertIsNone(rd.split_ratio(10, 5, 10))

    def test_crash_that_is_not_split_sized(self):
        self.assertIsNone(rd.split_ratio(10, 4.4, 4.3))


class BatchTest(unittest.TestCase):
    def setUp(self):
        rd._JUMP_CACHE.clear()

    def _one(self, db, outcome, direction="bullish"):
        return rd.verified_true_returns_batch(db, [
            ("k", "SITM", direction, 267.87, D0, D1, 80, outcome)])["k"]

    def test_unlisted_split_on_a_hit_shows_the_real_gain(self):
        v = self._one(_sitm_db(), "hit")
        self.assertAlmostEqual(v, 51.34, places=1)

    def test_unlisted_split_on_a_miss_shows_dash(self):
        self.assertIsNone(self._one(_sitm_db(), "miss"))

    def test_listed_split_is_taken_out_whatever_the_verdict(self):
        db = _sitm_db(listed=[("SITM", date(2026, 12, 8), 3.0, 1.0)])
        self.assertAlmostEqual(self._one(db, "miss"), 51.34, places=1)

    def test_listed_split_with_other_factor_does_not_count(self):
        db = _sitm_db(listed=[("SITM", date(2026, 12, 8), 2.0, 1.0)])
        self.assertIsNone(self._one(db, "miss"))

    def test_split_outside_the_window_changes_nothing(self):
        db = _Db({("AAA", D0): 100.0, ("AAA", D1): 110.0},
                 jumps=[("AAA", date(2027, 1, 5), 55.0, 110.0, 55.0)])
        out = rd.verified_true_returns_batch(db, [
            ("k", "AAA", "bullish", 100.0, D0, D1, 80, "miss")])
        self.assertEqual(out["k"], 10.0)

    def test_hit_that_still_shows_a_loss_shows_dash(self):
        db = _Db({("BBB", D0): 100.0, ("BBB", D1): 90.0})
        self.assertIsNone(rd.verified_true_returns_batch(db, [
            ("k", "BBB", "bullish", 100.0, D0, D1, 80, "hit")])["k"])

    def test_miss_with_a_loss_still_shows_it(self):
        db = _Db({("BBB", D0): 100.0, ("BBB", D1): 90.0})
        self.assertEqual(rd.verified_true_returns_batch(db, [
            ("k", "BBB", "bullish", 100.0, D0, D1, 80, "miss")])["k"], -10.0)

    def test_old_seven_field_items_still_work(self):
        db = _Db({("BBB", D0): 100.0, ("BBB", D1): 110.0})
        self.assertEqual(rd.verified_true_returns_batch(db, [
            ("k", "BBB", "bullish", 100.0, D0, D1, 80)])["k"], 10.0)

    def test_jump_lookup_failure_keeps_the_old_answer(self):
        class Broken(_Db):
            def execute(self, sql, params):
                if "LAG(close)" in str(sql):
                    raise RuntimeError("no window functions")
                return super().execute(sql, params)
        db = Broken({("BBB", D0): 100.0, ("BBB", D1): 110.0})
        self.assertEqual(rd.verified_true_returns_batch(db, [
            ("k", "BBB", "bullish", 100.0, D0, D1, 80, "hit")])["k"], 10.0)

    def test_jumps_are_cached_per_ticker(self):
        db = _sitm_db()
        self._one(db, "hit")
        self._one(db, "hit")
        self.assertEqual(sum("LAG(close)" in s for s in db.sqls), 1)


class BiggestCallsTest(unittest.TestCase):
    def setUp(self):
        rd._JUMP_CACHE.clear()

    def test_reverse_split_row_is_dropped_from_biggest_calls(self):
        from routers import leaderboard
        db = _Db({("REV", D0): 0.5, ("REV", D1): 5.0, ("OK", D0): 10.0, ("OK", D1): 30.0},
                 jumps=[("REV", date(2026, 11, 2), 5.0, 0.5, 5.1)])
        def row(i, tk, entry, ret):
            r = [None] * 20
            r[0], r[1], r[2], r[4], r[5], r[6], r[7], r[18], r[19] = (
                i, tk, "bullish", entry, "hit", ret, D0, D1, 80)
            return r
        kept = leaderboard._same_after_split_check(db, [row(1, "REV", 0.5, 900.0), row(2, "OK", 10.0, 200.0)])
        self.assertEqual([r[0] for r in kept], [2])


if __name__ == "__main__":
    unittest.main()
