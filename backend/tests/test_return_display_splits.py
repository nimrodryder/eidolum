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


class RuleV5Test(unittest.TestCase):
    """2026-12-27 rgy1 (files-only Yahoo check after the bar repair): a split
    the table lists, whose day the bars show as the split PLUS that day's real
    move, was left raw because the jump is not within 3% of the split size
    (SITM 151753: 472.50 -> 130.09 = x0.275 on the listed 3:1 day; shown -61%,
    Yahoo +15%). v5 takes the listed factor out when every big move in the
    window confirms a listed split."""

    def setUp(self):
        rd._JUMP_CACHE.clear()

    def _one(self, db, tk, entry, d0, d1, outcome="hit", direction="bullish", stored=None):
        return rd.verified_true_returns_batch(db, [
            (1, tk, direction, entry, d0, d1, 365, outcome, stored)])[1]

    def test_listed_split_plus_a_real_fall_the_same_day(self):
        d0, d1, sd = date(2025, 12, 15), date(2026, 12, 15), date(2026, 12, 7)
        db = _Db({("SITM", d0): 340.0, ("SITM", d1): 130.3},
                 jumps=[("SITM", sd, 130.09, 472.50, 130.5)], listed=[("SITM", sd, 3, 1)])
        # 130.3 x 3 = 390.9 at the call's scale: +14.97%
        self.assertAlmostEqual(self._one(db, "SITM", 340.0, d0, d1), 14.97, places=1)

    def test_listed_reverse_split_with_a_crash_the_same_day(self):
        d0, d1, sd = date(2025, 12, 18), date(2026, 12, 18), date(2026, 12, 8)
        # 1:8 reverse; the day shows x6.3 (split and a 21% fall); exit 1.4284 x entry raw
        db = _Db({("APRE", d0): 1.0, ("APRE", d1): 1.4284},
                 jumps=[("APRE", sd, 1.89, 0.30, 1.88)], listed=[("APRE", sd, 1, 8)])
        self.assertAlmostEqual(self._one(db, "APRE", 1.0, d0, d1, "miss"), -82.14, places=1)

    def test_split_sized_jump_with_another_listed_factor_is_confirmed(self):
        d0, d1, sd = date(2025, 12, 18), date(2026, 12, 18), date(2026, 12, 8)
        # the day shows x6.0 (a split size, but the table lists 1:8)
        db = _Db({("APRE", d0): 1.0, ("APRE", d1): 1.4284},
                 jumps=[("APRE", sd, 1.80, 0.30, 1.79)], listed=[("APRE", sd, 1, 8)])
        self.assertAlmostEqual(self._one(db, "APRE", 1.0, d0, d1, "miss"), -82.14, places=1)

    def test_spin_off_ratio_is_not_taken_out(self):
        # v5r1: VRNT lists 1.963 on 2021-02-02 (a spin-off); the bars fall x0.66
        # that day. v4 leaves it raw (-19.66, as stored); v5 must not take it out.
        d0, d1, sd = date(2020, 12, 10), date(2021, 12, 10), date(2021, 2, 2)
        db = _Db({("VRNT", d0): 60.0, ("VRNT", d1): 48.204},
                 jumps=[("VRNT", sd, 47.0, 71.0, 47.2)], listed=[("VRNT", sd, 1963, 1000)])
        self.assertAlmostEqual(self._one(db, "VRNT", 60.0, d0, d1, "miss"), -19.66, places=1)

    def test_split_ratio_class(self):
        plain = (3, 2, 3 / 2, 5 / 4, 4 / 3, 6 / 5, 8 / 5, 7 / 4, 10, 100, 150,
                 1 / 8, 2 / 25, 1 / 20, 1 / 25, 1 / 3, 2 / 3, 3 / 4, 5 / 6, 1 / 35, 1 / 150,
                 1 / 12.5, 3.0000001, 0.33333334)
        for f in plain:
            self.assertEqual(rd._split_ratio_class(f), "plain", f)
        for f in (21 / 20, 11 / 10, 20 / 21, 1.15):
            self.assertEqual(rd._split_ratio_class(f), "small", f)
        for f in (1.963, 1.41, 1 / 1.41, 2.37, 0.0):
            self.assertEqual(rd._split_ratio_class(f), "other", f)

    def test_stock_dividend_in_the_window_does_not_block_v5(self):
        d0, d1, sd = date(2025, 12, 15), date(2026, 12, 15), date(2026, 12, 7)
        db = _Db({("SITM", d0): 340.0, ("SITM", d1): 130.3},
                 jumps=[("SITM", sd, 130.09, 472.50, 130.5)],
                 listed=[("SITM", sd, 3, 1), ("SITM", date(2026, 3, 2), 21, 20)])
        self.assertAlmostEqual(self._one(db, "SITM", 340.0, d0, d1), 14.97, places=1)

    def test_another_big_move_in_the_window_leaves_it_to_v4_under_v52(self):
        d0, d1, sd = date(2025, 12, 18), date(2026, 12, 18), date(2026, 12, 8)
        db = _Db({("APRE", d0): 1.0, ("APRE", d1): 1.4284},
                 jumps=[("APRE", sd, 1.89, 0.30, 1.88),
                        ("APRE", date(2026, 3, 2), 0.5, 1.0, 0.51)], listed=[("APRE", sd, 1, 8)])
        rd._V6 = False
        try:
            self.assertAlmostEqual(self._one(db, "APRE", 1.0, d0, d1, "miss"), 42.84, places=1)
        finally:
            rd._V6 = True
        rd._JUMP_CACHE.clear()
        # v6 without a stored return: unchanged
        self.assertAlmostEqual(self._one(db, "APRE", 1.0, d0, d1, "miss"), 42.84, places=1)
        # v6 with the stored return (= Yahoo): the real -50% stays in, the listed 1:8 comes out
        self.assertAlmostEqual(self._one(db, "APRE", 1.0, d0, d1, "miss", stored=-82.0), -82.14, places=1)
        # v6 never moves a row away from its stored return
        self.assertAlmostEqual(self._one(db, "APRE", 1.0, d0, d1, "miss", stored=40.0), 42.84, places=1)

    def test_v6_real_news_jump_does_not_block_the_listed_split(self):
        # XAIR 135983 (12-28): x2.5 on 2026-01-13 (news, in Yahoo's own series), listed 1:20 on
        # 2026-07-13 shown in the bars as x17.96; traded exit/entry 1.7222 -> holder lost 91.4%
        d0, d1, sd = date(2025, 7, 17), date(2026, 7, 17), date(2026, 7, 13)
        db = _Db({("XAIR", d0): 1.0, ("XAIR", d1): 1.7222},
                 jumps=[("XAIR", date(2026, 1, 13), 2.5, 1.0, 2.2),
                        ("XAIR", sd, 1.7962, 0.1, 1.3838)], listed=[("XAIR", sd, 1, 20)])  # next day x0.7704
        self.assertAlmostEqual(self._one(db, "XAIR", 1.0, d0, d1, "miss", stored=-91.39), -91.39, places=1)
        rd._JUMP_CACHE.clear()
        self.assertAlmostEqual(self._one(db, "XAIR", 1.0, d0, d1, "miss"), 72.22, places=1)  # no stored: as v5.2
        rd._JUMP_CACHE.clear()
        with mock.patch("services.price_store.get_close", lambda tk, d, db=None: {d0: 1.0, d1: 1.7222}.get(d)):
            got = rd.verified_true_return(db, "XAIR", "bullish", 1.0, d0, d1, 365, "miss", stored=-91.39)
        self.assertAlmostEqual(got, -91.39, places=1)

    def test_v6_a_move_that_comes_back_still_leaves_it_to_v4(self):
        # /8 in March, x8 back on the listed 1:8 day: one scale already (raw is right)
        d0, d1, sd = date(2025, 12, 18), date(2026, 12, 18), date(2026, 12, 8)
        db = _Db({("APRE", d0): 1.0, ("APRE", d1): 0.9},
                 jumps=[("APRE", date(2026, 3, 2), 0.125, 1.0, 0.126),
                        ("APRE", sd, 1.0, 0.125, 1.01)], listed=[("APRE", sd, 1, 8)])
        self.assertAlmostEqual(self._one(db, "APRE", 1.0, d0, d1, "miss", stored=-98.75), -10.0, places=1)

    def test_move_too_small_for_the_split_is_not_confirmed(self):
        d0, d1, sd = date(2025, 12, 18), date(2026, 12, 18), date(2026, 12, 8)
        # x2.5 on a listed 1:20 day: log ratio 0.31 of the split's
        db = _Db({("ABC", d0): 1.0, ("ABC", d1): 2.6},
                 jumps=[("ABC", sd, 2.5, 1.0, 2.5)], listed=[("ABC", sd, 1, 20)])
        self.assertAlmostEqual(self._one(db, "ABC", 1.0, d0, d1, "miss"), 160.0, places=1)

    def test_move_more_than_four_days_from_the_listing_is_not_confirmed(self):
        d0, d1 = date(2025, 12, 15), date(2026, 12, 15)
        db = _Db({("SITM", d0): 340.0, ("SITM", d1): 130.3},
                 jumps=[("SITM", date(2026, 12, 7), 130.09, 472.50, 130.5)],
                 listed=[("SITM", date(2026, 12, 14), 3, 1)])
        self.assertAlmostEqual(self._one(db, "SITM", 340.0, d0, d1, "miss"), -61.68, places=1)

    def test_move_the_wrong_way_is_not_confirmed(self):
        d0, d1, sd = date(2025, 12, 15), date(2026, 12, 15), date(2026, 12, 7)
        # a 3:1 forward split listed, but the bars rise x2.8 that day
        db = _Db({("XYZ", d0): 100.0, ("XYZ", d1): 290.0},
                 jumps=[("XYZ", sd, 280.0, 100.0, 281.0)], listed=[("XYZ", sd, 3, 1)])
        self.assertAlmostEqual(self._one(db, "XYZ", 100.0, d0, d1, "miss"), 190.0, places=1)

    def test_single_row_path_agrees_with_the_batch(self):
        d0, d1, sd = date(2025, 12, 15), date(2026, 12, 15), date(2026, 12, 7)
        db = _Db({("SITM", d0): 340.0, ("SITM", d1): 130.3},
                 jumps=[("SITM", sd, 130.09, 472.50, 130.5)], listed=[("SITM", sd, 3, 1)])
        closes = {d0: 340.0, d1: 130.3}
        with mock.patch("services.price_store.get_close", lambda tk, d, db=None: closes.get(d)):
            got = rd.verified_true_return(db, "SITM", "bullish", 340.0, d0, d1, 365, "hit")
        self.assertAlmostEqual(got, 14.97, places=1)


class RuleV6StretchTest(unittest.TestCase):
    def setUp(self):
        rd._JUMP_CACHE.clear()

    def test_can_stretch_stays_raw_even_with_a_stored_return(self):
        # the v3 CAN fixture (raw +28% right): v6 would give -94.88; stored is +28 -> not taken
        db = _Db({("CAN", date(2026, 1, 5)): 1.0, ("CAN", date(2026, 12, 8)): 1.28},
                 jumps=[("CAN", date(2026, 11, 20), 0.55, 1.0, 0.56),
                        ("CAN", date(2026, 12, 4), 1.25, 0.05, 1.26)],
                 listed=[("CAN", date(2026, 12, 4), 1, 25)])
        got = rd.verified_true_returns_batch(db, [
            (1, "CAN", "bullish", 1.0, date(2026, 1, 5), date(2026, 12, 8), 365, "hit", 28.0)])[1]
        self.assertAlmostEqual(got, 28.0, places=1)
