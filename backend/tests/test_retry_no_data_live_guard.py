"""2026-12-09: the retry-count zombie purge must not mark a ticker
'delisted' while price_bars shows it still trades (STX/WDC/SNDK were
killed during the price-API outage)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import retry_no_data as r


class TestStillTradingGuard(unittest.TestCase):
    def test_guard_checks_price_bars_since_eval_date_or_recent(self):
        g = r._STILL_TRADING_GUARD_SQL
        self.assertTrue(g.startswith("NOT ("))
        self.assertIn("EXISTS", g)
        self.assertIn("price_bars", g)
        self.assertIn("UPPER(predictions.ticker)", g)
        self.assertIn(f"predictions.evaluation_date >= CURRENT_DATE - {r.RECENT_EVAL_PROTECT_DAYS}", g)
        self.assertIn(f"CURRENT_DATE - {r.LIVE_TICKER_LOOKBACK_DAYS}", g)

    def test_retry_purge_uses_guard(self):
        import inspect
        src = inspect.getsource(r._purge_retry_exhausted)
        self.assertIn("{_STILL_TRADING_GUARD_SQL}", src)
        self.assertIn("Ticker unreachable via FMP/Tiingo/Polygon after 5 retry attempts", src)


if __name__ == "__main__":
    unittest.main()
