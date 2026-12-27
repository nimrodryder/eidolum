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

    def test_unlisted_drop_on_a_miss_is_kept_as_a_real_move(self):
        # the verdict cannot settle it, so the raw move stands (no "—")
        self.assertAlmostEqual(self._one(_sitm_db(), "miss"), -49.53, places=1)

    def test_biotech_style_crash_is_kept(self):
        # -50% overnight on trial news, stays down: split-sized but real
        db = _Db({("BIO", D0): 20.0, ("BIO", D1): 9.5},
                 jumps=[("BIO", date(2026, 11, 3), 10.0, 20.0, 9.8)])
        for outcome in ("miss", "near"):
            rd._JUMP_CACHE.clear()
            self.assertEqual(rd.verified_true_returns_batch(db, [
                ("k", "BIO", "bullish", 20.0, D0, D1, 80, outcome)])["k"], -52.5)
        rd._JUMP_CACHE.clear()
        # a bearish call on the crash is a hit with a real gain
        self.assertEqual(rd.verified_true_returns_batch(db, [
            ("k", "BIO", "bearish", 20.0, D0, D1, 80, "hit")])["k"], 52.5)

    def test_unlisted_big_rise_is_a_real_move(self):
        # Yahoo check 2026-12-27: unlisted 5x+ rises were real or matched Yahoo
        # (PROK 6.15x: Yahoo -100% on a short; DEO.BA, CCG, OPAD, BDRBF): kept
        db = _Db({("REV", D0): 1.0, ("REV", D1): 6.5},
                 jumps=[("REV", date(2026, 11, 3), 6.15, 1.0, 6.2)])
        out = rd.verified_true_returns_batch(db, [
            ("k", "REV", "bearish", 1.0, D0, D1, 80, "miss")])["k"]
        self.assertEqual(out, -100.0)
        rd._JUMP_CACHE.clear()
        out = rd.verified_true_returns_batch(db, [
            ("k", "REV", "bullish", 1.0, D0, D1, 80, "hit")])["k"]
        self.assertAlmostEqual(out, 550.0, places=1)

    def test_listed_reverse_split_is_taken_out(self):
        db = _Db({("REV", D0): 0.30, ("REV", D1): 6.25},
                 jumps=[("REV", date(2026, 11, 3), 4.5, 0.30, 4.6)], listed=[("REV", date(2026, 11, 3), 1, 15)])
        out = rd.verified_true_returns_batch(db, [
            ("k", "REV", "bullish", 0.30, D0, D1, 80, "miss")])["k"]
        self.assertAlmostEqual(out, 38.89, places=1)

    def test_foreign_listing_is_left_as_is(self):
        # MCD.BA / DEO.BA: ratio changes the split table does not cover
        db = _Db({("MCD.BA", D0): 100.0, ("MCD.BA", D1): 49.0},
                 jumps=[("MCD.BA", SPLIT_DAY, 49.0, 100.0, 49.5)], listed=[("MCD.BA", SPLIT_DAY, 2, 1)])
        out = rd.verified_true_returns_batch(db, [
            ("k", "MCD.BA", "bullish", 100.0, D0, D1, 80, "miss")])["k"]
        self.assertAlmostEqual(out, -51.0, places=1)
        self.assertFalse(rd._foreign("BRK.B"))

    def test_unlisted_rise_below_five_x_is_kept(self):
        # +200% that lasts (buyout-style): 3x is not taken out without the table
        db = _Db({("UP3", D0): 10.0, ("UP3", D1): 31.0},
                 jumps=[("UP3", date(2026, 11, 3), 30.0, 10.0, 30.5)])
        self.assertEqual(rd.verified_true_returns_batch(db, [
            ("k", "UP3", "bullish", 10.0, D0, D1, 80, "miss")])["k"], 210.0)

    def test_listed_split_is_taken_out_whatever_the_verdict(self):
        db = _sitm_db(listed=[("SITM", date(2026, 12, 8), 3.0, 1.0)])
        self.assertAlmostEqual(self._one(db, "miss"), 51.34, places=1)

    def test_listed_split_with_other_factor_does_not_count(self):
        db = _sitm_db(listed=[("SITM", date(2026, 12, 8), 2.0, 1.0)])
        self.assertAlmostEqual(self._one(db, "miss"), -49.53, places=1)

    def test_split_outside_the_window_changes_nothing(self):
        db = _Db({("AAA", D0): 100.0, ("AAA", D1): 110.0},
                 jumps=[("AAA", date(2027, 1, 5), 55.0, 110.0, 55.0)])
        out = rd.verified_true_returns_batch(db, [
            ("k", "AAA", "bullish", 100.0, D0, D1, 80, "miss")])
        self.assertEqual(out["k"], 10.0)

    def test_window_without_a_jump_is_shown_as_before_even_on_a_hit(self):
        db = _Db({("BBB", D0): 100.0, ("BBB", D1): 90.0})
        self.assertEqual(rd.verified_true_returns_batch(db, [
            ("k", "BBB", "bullish", 100.0, D0, D1, 80, "hit")])["k"], -10.0)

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
                 jumps=[("REV", date(2026, 11, 2), 5.0, 0.5, 5.1)], listed=[("REV", date(2026, 11, 2), 1, 10)])
        def row(i, tk, entry, ret):
            r = [None] * 20
            r[0], r[1], r[2], r[4], r[5], r[6], r[7], r[18], r[19] = (
                i, tk, "bullish", entry, "hit", ret, D0, D1, 80)
            return r
        kept = leaderboard._same_after_split_check(db, [row(1, "REV", 0.5, 900.0), row(2, "OK", 10.0, 200.0)])
        self.assertEqual([r[0] for r in kept], [2])


if __name__ == "__main__":
    unittest.main()


class RuleV3Test(unittest.TestCase):
    """Yahoo check 2026-12-27: a listed or 5x jump next to a stretch at another
    scale that comes back must not be 'fixed' (the raw reading is one scale)."""

    def setUp(self):
        rd._JUMP_CACHE.clear()

    def _one(self, db, outcome="hit", direction="bullish", tk="CAN"):
        return rd.verified_true_returns_batch(db, [
            (1, tk, direction, 1.0, date(2026, 1, 5), date(2026, 12, 8), 365, outcome)])[1]

    def test_listed_reverse_split_with_a_stretch_drop_that_is_not_split_sized(self):
        # history adjusted at 1.0; a nominal stretch from 11-20 at /1.8 (not split-sized,
        # lasting); back x25-ish at the listed reverse split: raw 1.0 -> 1.28 is right
        db = _Db({("CAN", date(2026, 1, 5)): 1.0, ("CAN", date(2026, 12, 8)): 1.28},
                 jumps=[("CAN", date(2026, 11, 20), 0.55, 1.0, 0.56),
                        ("CAN", date(2026, 12, 4), 1.25, 0.05, 1.26)],
                 listed=[("CAN", date(2026, 12, 4), 1, 25)])
        self.assertAlmostEqual(self._one(db), 28.0, places=1)
        rd._JUMP_CACHE.clear()
        self.assertAlmostEqual(self._one(db, outcome="miss"), 28.0, places=1)

    def test_split_sized_jumps_both_ways(self):
        # /25 then x25 (the stretch is split-sized too): one scale already
        db = _Db({("CAN", date(2026, 1, 5)): 1.0, ("CAN", date(2026, 12, 8)): 0.43},
                 jumps=[("CAN", date(2026, 6, 1), 0.04, 1.0, 0.041),
                        ("CAN", date(2026, 10, 20), 1.0, 0.04, 1.01)],
                 listed=[("CAN", date(2026, 10, 20), 1, 25)])
        self.assertAlmostEqual(self._one(db, outcome="miss"), -57.0, places=1)

    def test_unlisted_rise_next_to_another_big_move_is_left(self):
        db = _Db({("NONOF", date(2026, 1, 5)): 1.0, ("NONOF", date(2026, 12, 8)): 1.05},
                 jumps=[("NONOF", date(2026, 3, 2), 10.0, 1.0, 10.1),
                        ("NONOF", date(2026, 3, 9), 6.0, 10.2, 6.1)])
        self.assertAlmostEqual(self._one(db, tk="NONOF"), 5.0, places=1)

    def test_a_one_day_spike_does_not_block(self):
        # a spike that comes back the next day is not a stretch: the listed split still counts
        db = _Db({("SITM", D0): 268.0, ("SITM", D1): 135.2},
                 jumps=[("SITM", SPLIT_DAY, 135.0, 405.0, 136.0),
                        ("SITM", date(2026, 11, 2), 500.0, 300.0, 301.0)],
                 listed=[("SITM", SPLIT_DAY, 3, 1)])
        got = rd.verified_true_returns_batch(db, [(1, "SITM", "bullish", 268.0, D0, D1, 80, "miss")])[1]
        self.assertAlmostEqual(got, 51.34, places=1)

    def test_listed_factor_is_the_tables_own(self):
        # jump 1/2.04 on the split day (real -2% that day) with a listed 2:1: take out 2, keep the -2%
        db = _Db({("ABC", D0): 100.0, ("ABC", D1): 49.0},
                 jumps=[("ABC", SPLIT_DAY, 49.0, 100.0, 49.5)], listed=[("ABC", SPLIT_DAY, 2, 1)])
        got = rd.verified_true_returns_batch(db, [(1, "ABC", "bullish", 100.0, D0, D1, 80, "miss")])[1]
        self.assertAlmostEqual(got, -2.0, places=1)
