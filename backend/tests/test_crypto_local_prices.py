"""Coins are scored from the local coin price table (fmp_crypto_prices),
never from price_bars, where BTC / ETH / XRP are ETFs with the same letters."""
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import price_fetch as pf
from services import return_display as rd


def _days_ago(n):
    return (datetime.utcnow().date() - timedelta(days=n)).strftime("%Y-%m-%d")


class TestFetchCryptoHistory(unittest.TestCase):
    def setUp(self):
        pf.clear_crypto_cache()

    def test_fresh_local_series_needs_no_live_call(self):
        local = {_days_ago(400): 30000.0, _days_ago(1): 90000.0}
        with mock.patch.object(pf, "local_crypto_history", return_value=local), \
             mock.patch.object(pf, "polygon_crypto_history") as poly, \
             mock.patch.object(pf, "tiingo_crypto_history") as tii:
            self.assertEqual(pf.fetch_crypto_history("BTC"), local)
        poly.assert_not_called()
        tii.assert_not_called()

    def test_old_local_series_is_topped_up_live_and_saved(self):
        local = {_days_ago(400): 30000.0, _days_ago(200): 60000.0}
        live = {_days_ago(200): 61000.0, _days_ago(1): 90000.0}
        with mock.patch.object(pf, "local_crypto_history", return_value=local), \
             mock.patch.object(pf, "polygon_crypto_history", return_value={}), \
             mock.patch.object(pf, "tiingo_crypto_history", return_value=live), \
             mock.patch.object(pf, "persist_crypto_bars") as save:
            got = pf.fetch_crypto_history("ETH")
        self.assertEqual(got[_days_ago(400)], 30000.0)   # history from the local table
        self.assertEqual(got[_days_ago(200)], 61000.0)   # live wins on overlap
        self.assertEqual(got[_days_ago(1)], 90000.0)
        save.assert_called_once_with("ETH", live)

    def test_no_local_rows_falls_back_to_live(self):
        live = {_days_ago(2): 2.5}
        with mock.patch.object(pf, "local_crypto_history", return_value={}), \
             mock.patch.object(pf, "polygon_crypto_history", return_value=live), \
             mock.patch.object(pf, "persist_crypto_bars"):
            self.assertEqual(pf.fetch_crypto_history("XRP"), live)

    def test_stock_ticker_is_not_crypto(self):
        with mock.patch.object(pf, "local_crypto_history") as loc:
            self.assertEqual(pf.fetch_crypto_history("AAPL"), {})
        loc.assert_not_called()

    def test_local_read_uses_coin_symbol_not_etf_ticker(self):
        db = mock.MagicMock()
        db.execute.return_value.fetchall.return_value = [(date(2025, 1, 2), 96000.5)]
        got = pf.local_crypto_history("btc", db=db)
        sql = str(db.execute.call_args[0][0])
        params = db.execute.call_args[0][1]
        self.assertIn("fmp_crypto_prices", sql)
        self.assertNotIn("price_bars", sql)
        self.assertEqual(params["s"], "BTCUSD")
        self.assertEqual(got, {"2025-01-02": 96000.5})

    def test_sub_cent_coins_keep_their_price(self):
        self.assertGreater(pf._crypto_round(0.00001234), 0)
        self.assertEqual(pf._crypto_round(0.00001234), 0.00001234)


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeDb:
    """Answers the unnest lookup with fixed closes per table."""

    def __init__(self, closes_by_table):
        self.closes = closes_by_table
        self.sqls = []

    def begin_nested(self):
        return mock.MagicMock(__enter__=lambda s: s, __exit__=lambda s, *a: False)

    def execute(self, sql, params):
        sql = str(sql)
        self.sqls.append((sql, params))
        table = "fmp_crypto_prices" if "fmp_crypto_prices" in sql else "price_bars"
        rows = []
        for idx, tk, td in zip(params["idxs"], params["tks"], params["tds"]):
            rows.append((idx, self.closes[table].get((tk, td))))
        return _FakeResult(rows)


class TestReturnDisplayCoins(unittest.TestCase):
    def test_btc_checked_against_coin_price_not_etf(self):
        pd, ed = date(2025, 1, 2), date(2025, 4, 2)
        db = _FakeDb({
            # BTC in price_bars is an ETF around $40: must never be used.
            "price_bars": {("BTC", pd): 40.0, ("BTC", ed): 44.0,
                           ("AAPL", pd): 100.0, ("AAPL", ed): 110.0},
            "fmp_crypto_prices": {("BTCUSD", pd): 96000.0, ("BTCUSD", ed): 84000.0},
        })
        out = rd.verified_true_returns_batch(db, [
            ("coin", "BTC", "bullish", 96000.0, pd, ed, 90),
            ("stock", "AAPL", "bullish", 100.0, pd, ed, 90),
        ])
        self.assertEqual(out["coin"], -12.5)
        self.assertEqual(out["stock"], 10.0)
        coin_sql = [p for s, p in db.sqls if "fmp_crypto_prices" in s][0]
        self.assertEqual(set(coin_sql["tks"]), {"BTCUSD"})
        bars_sql = [p for s, p in db.sqls if "price_bars" in s][0]
        self.assertNotIn("BTC", bars_sql["tks"])

    def test_collision_symbol_stays_on_price_bars(self):
        # LTC from a Wall St analyst is LTC Properties, the stock.
        self.assertFalse(rd._coin_priced("LTC"))
        self.assertTrue(rd._coin_priced("BTC"))
        self.assertFalse(rd._coin_priced("AAPL"))


if __name__ == "__main__":
    unittest.main()
