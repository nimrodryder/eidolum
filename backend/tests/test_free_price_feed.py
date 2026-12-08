"""Tests for the free price feed: Massive grouped-daily job and the
evaluator's use of local price_bars / FMP 429 backoff."""
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import historical_evaluator as he
from jobs.price_bars_daily_increment import days_to_fetch, parse_grouped


class TestDaysToFetch(unittest.TestCase):
    def test_first_run_starts_at_backfill_start_weekdays_only(self):
        days = days_to_fetch(None, date(2026, 12, 4), date(2026, 12, 8), 60)
        # Fri 4th, Mon 7th, Tue 8th (weekend skipped)
        self.assertEqual(days, [date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)])

    def test_resumes_after_last_done_and_caps(self):
        days = days_to_fetch(date(2026, 11, 2), date(2026, 6, 1), date(2026, 12, 8), 3)
        self.assertEqual(days, [date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5)])

    def test_never_older_than_free_plan_history(self):
        today = date(2026, 12, 8)
        days = days_to_fetch(None, date(2020, 1, 1), today, 1)
        self.assertGreater(days[0], today - timedelta(days=2 * 365))

    def test_up_to_date(self):
        self.assertEqual(days_to_fetch(date(2026, 12, 8), date(2026, 6, 1), date(2026, 12, 8), 60), [])


class TestParseGrouped(unittest.TestCase):
    def test_parses_and_filters(self):
        ts = int(datetime(2026, 12, 4, 21).timestamp() * 1000)
        payload = {"results": [
            {"T": "AAPL", "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 100.0, "t": ts},
            {"T": "BAD", "c": 0, "t": ts},
            {"T": "", "c": 3, "t": ts},
        ]}
        bars = parse_grouped(payload)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["ticker"], "AAPL")
        self.assertEqual(bars[0]["close"], 1.5)
        self.assertEqual(bars[0]["volume"], 100)
        self.assertEqual(parse_grouped({"resultsCount": 0}), [])


class TestFetchHistoryUsesLocal(unittest.TestCase):
    def setUp(self):
        he._history_cache.clear()
        self.today = datetime.utcnow().date()

    def _run(self, local, live):
        with mock.patch("services.price_store.get_history", return_value=local), \
             mock.patch("services.price_store.persist_bars_bulk", return_value=0), \
             mock.patch.object(he, "_try_fmp", return_value=live), \
             mock.patch.object(he, "_try_tiingo", return_value=live), \
             mock.patch.object(he, "_try_finnhub", return_value={}):
            return he._fetch_history("ZZZT", None, None)

    def test_fresh_local_skips_live(self):
        local = {(self.today - timedelta(days=1)).isoformat(): 10.0}
        with mock.patch.object(he, "_try_fmp") as fmp, mock.patch.object(he, "_try_tiingo") as ti, \
             mock.patch("services.price_store.get_history", return_value=local):
            out = he._fetch_history("ZZZT", None, None)
        self.assertEqual(out, local)
        fmp.assert_not_called()
        ti.assert_not_called()

    def test_stale_local_merges_live(self):
        old = (self.today - timedelta(days=60)).isoformat()
        new = (self.today - timedelta(days=1)).isoformat()
        out = self._run({old: 5.0}, {new: 6.0})
        self.assertEqual(out, {old: 5.0, new: 6.0})

    def test_stale_local_returned_when_live_fails(self):
        old = (self.today - timedelta(days=60)).isoformat()
        self.assertEqual(self._run({old: 5.0}, {}), {old: 5.0})


class TestFmpBackoff(unittest.TestCase):
    def test_429_blocks_further_calls(self):
        resp = mock.Mock(status_code=429)
        he._try_fmp._blocked_until = None
        with mock.patch.object(he, "FMP_KEY", "x"), mock.patch("httpx.get", return_value=resp) as g:
            self.assertEqual(he._try_fmp("AAPL"), {})
            self.assertEqual(he._try_fmp("MSFT"), {})
        self.assertEqual(g.call_count, 1)
        he._try_fmp._blocked_until = None


if __name__ == "__main__":
    unittest.main()
