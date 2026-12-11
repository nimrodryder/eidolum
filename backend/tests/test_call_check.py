"""One forecaster's record on one stock (services/call_check.py).

The tally always runs. The SQL runs against a real Postgres when TEST_PG_URL
is set (a throwaway local cluster); otherwise it is skipped.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import call_check as cc


class TestTally(unittest.TestCase):
    def test_mixed_era_outcomes(self):
        t = cc._tally(["hit", "correct", "near", "miss", "incorrect"])
        self.assertEqual(t, {"scored": 5, "right": 2, "close": 1, "wrong": 2, "accuracy": 50.0})
        self.assertIsNone(cc._tally([])["accuracy"])


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text)"))
            c.execute(text("INSERT INTO forecasters VALUES (7, 'UBS')"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, company_name text, sector text)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, prediction_date timestamp, evaluation_date timestamp, "
                "window_days int, sector text, source_type text, verified_by text, "
                "source_timestamp_seconds int, conviction_level text, is_reported_speech boolean, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, "
                "is_holding_disclosure boolean, is_no_claim boolean, is_no_gradeable_claim boolean)"))
            c.execute(text("INSERT INTO ticker_sectors VALUES ('NVDA', 'NVIDIA', 'SEMICONDUCTORS & RELATED DEVICES')"))
        self.db = sessionmaker(bind=self.engine)()
        self.n = 0

    def tearDown(self):
        self.db.close()

    def _add(self, fid, ticker, direction, outcome, reported=False, sector=None):
        self.n += 1
        day = dt.datetime(2026, 1, 1) + dt.timedelta(days=self.n)
        with self.engine.begin() as c:
            c.execute(self.text(
                "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, prediction_date, "
                "evaluation_date, window_days, sector, source_type, is_reported_speech) "
                "VALUES (:f, :t, :d, :o, :pd, :ed, 90, :s, 'article', :rs)"),
                {"f": fid, "t": ticker, "d": direction, "o": outcome, "pd": day,
                 "ed": day + dt.timedelta(days=90), "s": sector, "rs": reported})

    def test_record_on_one_stock(self):
        for o in ("hit", "correct", "near", "miss"):
            self._add(7, "NVDA", "bullish", o)
        self._add(7, "NVDA", "bearish", "incorrect")
        self._add(7, "NVDA", "bullish", "pending")
        self._add(7, "NVDA", "bullish", "hit", reported=True)   # hidden row
        self._add(7, "AAPL", "bullish", "hit")                  # another stock
        self._add(8, "NVDA", "bullish", "hit")                  # another forecaster

        out = cc.forecaster_on_ticker(self.db, 7, "nvda")
        self.assertEqual((out["ticker"], out["company_name"], out["sector"]),
                         ("NVDA", "NVIDIA", "Technology"))
        rec = out["on_ticker"]
        self.assertEqual((rec["scored"], rec["right"], rec["close"], rec["wrong"], rec["accuracy"]),
                         (5, 2, 1, 2, 50.0))
        self.assertEqual(rec["up"], {"scored": 4, "right": 2, "close": 1, "wrong": 1, "accuracy": 62.5})
        self.assertEqual(rec["down"]["wrong"], 1)
        self.assertEqual((rec["open"], rec["total_calls"]), (1, 6))
        self.assertEqual((rec["first_call_date"], rec["last_call_date"]), ("2026-01-02", "2026-01-07"))
        # latest call first; only outcome, direction and dates
        self.assertEqual(out["calls"][0]["outcome"], "pending")
        self.assertEqual(set(out["calls"][0]), {"id", "direction", "outcome", "prediction_date",
                                                "evaluation_date", "window_days"})

    def test_sector_follows_the_shared_rule(self):
        # The call's own stamped sector wins over the reference row.
        self._add(7, "NVDA", "bullish", "hit", sector="Healthcare")
        self.assertEqual(cc.forecaster_on_ticker(self.db, 7, "NVDA")["sector"], "Healthcare")

    def test_no_calls_on_the_stock(self):
        out = cc.forecaster_on_ticker(self.db, 7, "TSLA")
        self.assertEqual(out["on_ticker"]["total_calls"], 0)
        self.assertEqual(out["calls"], [])
        self.assertIsNone(out["sector"])
        self.assertIsNone(out["on_ticker"]["last_call_date"])

    def _endpoint(self, fid, ticker):
        from routers.forecasters import get_forecaster_on_ticker
        fn = getattr(get_forecaster_on_ticker, "__wrapped__", get_forecaster_on_ticker)
        return fn(request=None, forecaster_id=fid, ticker=ticker, db=self.db)

    def test_unknown_symbol_is_404_not_zeros(self):
        """Live finding 2026-12-10: a made-up symbol answered 200 with zeros."""
        from fastapi import HTTPException
        self._add(7, "AAPL", "bullish", "hit")
        with self.assertRaises(HTTPException) as e:
            self._endpoint(7, "ZZQX")
        self.assertEqual(e.exception.status_code, 404)
        # Known symbols still answer, also with no calls from this forecaster
        # (NVDA has a reference row) and under another spelling of a class.
        self.assertEqual(self._endpoint(7, "NVDA")["on_ticker"]["total_calls"], 0)
        self.assertEqual(self._endpoint(7, "aapl")["on_ticker"]["total_calls"], 1)
        self._add(7, "BRK.B", "bullish", "hit")
        self.assertEqual(self._endpoint(7, "BRK-B")["ticker"], "BRK.B")


if __name__ == "__main__":
    unittest.main()
