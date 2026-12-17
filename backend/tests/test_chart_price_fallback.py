"""Stock chart falls back to local price_bars when the free price API
returns nothing (rate limit), and does not keep an empty chart for an hour.

Run with:
    cd backend
    python -m unittest tests.test_chart_price_fallback -v
"""
import os
import sys
import time
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from routers import ticker_detail  # noqa: E402


class _Resp:
    status_code = 429

    def json(self):
        return {}


def _call(db, ticker, period="1m"):
    fn = getattr(ticker_detail.get_ticker_chart, "__wrapped__", ticker_detail.get_ticker_chart)
    return fn(request=None, ticker=ticker, period=period, db=db)


class ChartFallbackTest(unittest.TestCase):
    def setUp(self):
        eng = create_engine("sqlite://")
        with eng.begin() as c:
            c.execute(text("CREATE TABLE price_bars (ticker VARCHAR(20), bar_date DATE, close NUMERIC)"))
            today = date.today()
            for i in range(10):
                c.execute(text("INSERT INTO price_bars VALUES ('TSLA', :d, :c)"),
                          {"d": today - timedelta(days=i), "c": 400 + i})
            c.execute(text("INSERT INTO price_bars VALUES ('TSLA', :d, 1)"),
                      {"d": today - timedelta(days=400)})
        self.db = sessionmaker(bind=eng)()
        ticker_detail._chart_cache.clear()
        self.p = [mock.patch.object(ticker_detail.httpx, "get", return_value=_Resp()),
                  mock.patch.dict(os.environ, {"MASSIVE_API_KEY": "x"})]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_uses_price_bars_when_api_is_empty(self):
        out = _call(self.db, "tsla")
        self.assertEqual(len(out["prices"]), 10)  # the 400-day-old bar is outside 1m
        self.assertEqual(out["prices"][0]["close"], 409.0)
        self.assertLess(out["prices"][0]["date"], out["prices"][-1]["date"])

    def test_empty_chart_is_kept_one_minute_only(self):
        out = _call(self.db, "AMD")
        self.assertEqual(out["prices"], [])
        _, stamp = ticker_detail._chart_cache["AMD_1m"]
        ttl = ticker_detail._CHART_TTL_MARKET if ticker_detail._is_market_hours() else ticker_detail._CHART_TTL_CLOSED
        self.assertLessEqual(time.time() - stamp, ttl)
        self.assertGreater(time.time() - stamp, ttl - 61)

    def test_coin_skips_stock_sources(self):
        with mock.patch("services.price_fetch.fetch_crypto_history",
                        return_value={date.today().isoformat(): 90000.0}) as coin:
            out = _call(self.db, "BTC")
        coin.assert_called_once()
        self.assertEqual(out["prices"][0]["close"], 90000.0)
        ticker_detail.httpx.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
