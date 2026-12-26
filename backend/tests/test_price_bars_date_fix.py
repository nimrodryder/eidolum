"""2026-12-25: price_bars bars one trading day late (Saturday rows, repeated
days, missing Mondays). Tests for the date fix and the daily check."""
import os
import sys
import unittest
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs.price_bars_daily_increment import is_weekend, parse_grouped
from services import price_bars_check as pbc


def _ms(y, m, d, h, mi=0):
    return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp() * 1000)


class TestBarDateIsTheRequestedDay(unittest.TestCase):
    def test_end_of_window_timestamp_does_not_move_the_day(self):
        # Friday 11 Dec 2026. An end-of-window stamp (midnight New York =
        # 05:00 UTC Saturday) read in UTC gave 2026-12-12, a Saturday.
        payload = {"results": [{"T": "NVDA", "o": 1, "h": 2, "l": 0.5, "c": 1.5,
                                "v": 10, "t": _ms(2026, 12, 12, 5)}]}
        self.assertEqual(parse_grouped(payload, date(2026, 12, 11))[0]["date"], "2026-12-11")

    def test_without_requested_day_reads_new_york_time(self):
        # 01:00 UTC Thursday = 20:00 ET Wednesday (after-hours end of window).
        payload = {"results": [{"T": "SPY", "c": 600, "t": _ms(2026, 12, 10, 1)}]}
        self.assertEqual(parse_grouped(payload)[0]["date"], "2026-12-09")

    def test_close_time_stamp_same_day(self):
        payload = {"results": [{"T": "SPY", "c": 600, "t": _ms(2026, 12, 9, 21)}]}
        self.assertEqual(parse_grouped(payload)[0]["date"], "2026-12-09")

    def test_weekend(self):
        self.assertTrue(is_weekend(date(2026, 12, 12)))
        self.assertTrue(is_weekend("2026-12-13"))
        self.assertFalse(is_weekend(date(2026, 12, 14)))


class TestPriceStoreRefusesWeekends(unittest.TestCase):
    def test_weekday_filter(self):
        from services.price_store import _is_weekday_str
        self.assertTrue(_is_weekday_str("2026-12-11"))
        self.assertFalse(_is_weekday_str("2026-12-12"))
        self.assertFalse(_is_weekday_str("_current"))


class TestDailyCheck(unittest.TestCase):
    def test_weekend_rows(self):
        rows = [("SPY", date(2026, 12, 11)), ("SPY", date(2026, 12, 12))]
        self.assertEqual(pbc.find_weekend_rows(rows), [("SPY", date(2026, 12, 12))])

    def test_full_repeat_flags_only_exact_five_value_copies(self):
        rows = [
            ("SPY", date(2026, 12, 9), 1.0, 2.0, 0.5, 1.5, 100),
            ("SPY", date(2026, 12, 10), 1.0, 2.0, 0.5, 1.5, 100),   # copy of the 9th
            ("SPY", date(2026, 12, 11), 1.6, 2.1, 1.4, 1.5, 120),   # same close only
        ]
        self.assertEqual(pbc.find_full_repeats(rows),
                         [("SPY", date(2026, 12, 10), date(2026, 12, 9))])

    def test_missing_days_skip_holidays_and_weekends(self):
        have = {date(2026, 12, 21), date(2026, 12, 23), date(2026, 12, 24)}
        # 22nd missing; 25th is Christmas; 26/27 weekend
        self.assertEqual(pbc.find_missing_days(have, date(2026, 12, 21), date(2026, 12, 27)),
                         [date(2026, 12, 22)])

    def test_second_source_catches_a_one_day_shift(self):
        real = {date(2026, 12, d): c for d, c in [(14, 600.0), (15, 603.0), (16, 598.0), (17, 605.0)]}
        shifted = {date(2026, 12, 15): 600.0, date(2026, 12, 16): 603.0, date(2026, 12, 17): 598.0}
        self.assertEqual(len(pbc.compare_second_source(shifted, real)), 3)
        self.assertEqual(pbc.compare_second_source(real, dict(real)), [])


if __name__ == "__main__":
    unittest.main()


class TestSpikes(unittest.TestCase):
    def test_one_day_spike_flagged_real_move_not(self):
        from services.price_bars_check import find_spikes
        d = date(2026, 6, 10)
        rows = [
            ("BTC", 27.44, d, 61171.0, 28.11, "live"),      # coin quote inside the fund series
            ("TTD", 88.33, d, 54.23, 55.0, "fmp"),          # real drop that stays down
            ("AAA", 10.0, d, 5.0, 9.0, "fmp"),              # down and back within 15%
            ("BBB", 10.0, d, 15.0, 10.0, "fmp"),            # 1.5x: under the line
            ("CCC", 0.0, d, 5.0, 0.0, "fmp"),               # no usable previous close
        ]
        got = [r[0] for r in find_spikes(rows)]
        self.assertEqual(got, ["BTC", "AAA"])
