"""/api/activity/recently-scored with `tickers` and `days`: "what was decided
on my stocks this week" in one read (plug-in weekly check, 2026-12-20).

Unfiltered behaviour must stay as it was (30 days, 30 rows, old fallback).
The SQL runs against a real Postgres when TEST_PG_URL is set.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import activity_hub as ah


class TestParseTickers(unittest.TestCase):
    def test_clean_list_order_kept_no_repeats(self):
        self.assertEqual(ah.parse_tickers(" nvda, AAPL,,brk.b,NVDA"), ["NVDA", "AAPL", "BRK.B"])
        self.assertIsNone(ah.parse_tickers(None))
        self.assertIsNone(ah.parse_tickers(" , "))

    def test_bad_symbol_and_too_many_are_refused(self):
        with self.assertRaises(ValueError):
            ah.parse_tickers("AAPL,DROP TABLE")
        with self.assertRaises(ValueError):
            ah.parse_tickers(",".join(f"T{i}" for i in range(26)))
        self.assertEqual(len(ah.parse_tickers(",".join(f"T{i}" for i in range(25)))), 25)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text, accuracy_score float)"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, company_name text)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, target_price float, entry_price float, outcome text, "
                "actual_return float, prediction_date timestamp, evaluation_date timestamp, "
                "evaluated_at timestamp, context text, exact_quote text, source_verbatim_quote text, "
                "source_type text, verified_by text, source_timestamp_seconds int, "
                "conviction_level text, is_reported_speech boolean, is_ambiguous_symbol boolean, "
                "is_weak_basket_call boolean, is_holding_disclosure boolean, is_no_claim boolean, "
                "is_no_gradeable_claim boolean, evaluation_deferred boolean, "
                "evaluation_deferred_reason text)"))
            c.execute(text("INSERT INTO forecasters VALUES (1, 'Ann Lee', 60), (2, 'Tube Guy', 50)"))
            c.execute(text("INSERT INTO ticker_sectors VALUES ('NVDA', 'NVIDIA'), ('AAPL', 'Apple')"))
            now = dt.datetime.utcnow()

            def add(fid, ticker, days_ago, outcome="hit", ret=5.0, **extra):
                cols = {"forecaster_id": fid, "ticker": ticker, "direction": "bullish",
                        "outcome": outcome, "actual_return": ret,
                        "prediction_date": now - dt.timedelta(days=days_ago + 90),
                        "evaluation_date": now - dt.timedelta(days=days_ago),
                        "evaluated_at": now - dt.timedelta(days=days_ago),
                        "source_type": "wallst", **extra}
                names = ", ".join(cols)
                vals = ", ".join(f":{k}" for k in cols)
                c.execute(text(f"INSERT INTO predictions ({names}) VALUES ({vals})"), cols)

            add(1, "NVDA", 2)
            add(1, "NVDA", 5, outcome="miss", ret=-4.0)
            add(1, "NVDA", 20)                      # outside a 7-day window
            add(1, "AAPL", 3, outcome="near")
            add(1, "TSLA", 1)                        # not asked for
            add(2, "NVDA", 1, source_type="youtube")  # hidden: YouTube with no video time
            add(1, "NVDA", 1, is_reported_speech=True)  # hidden: reported speech
            add(1, "AAPL", 4, ret=0.0)               # no real return: left out as before
            for i in range(12):                      # many on one stock: capped per stock
                add(1, "AMD", 1 + i * 0.1)
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_filter_by_tickers_and_days(self):
        rows = ah.build_recently_scored(self.db, tickers=["NVDA", "AAPL"], days=7)
        self.assertEqual([(r["ticker"], r["outcome"]) for r in rows],
                         [("NVDA", "hit"), ("AAPL", "near"), ("NVDA", "miss")])
        self.assertTrue(all(r["type"] == "scored" for r in rows))
        self.assertEqual(rows[0]["company_name"], "NVIDIA")

    def test_tickers_alone_use_30_days_and_cap_per_stock(self):
        rows = ah.build_recently_scored(self.db, tickers=["AMD", "NVDA"])
        self.assertEqual(sum(r["ticker"] == "AMD" for r in rows), ah.RECENT_PER_TICKER)
        self.assertEqual(sum(r["ticker"] == "NVDA" for r in rows), 3)

    def test_nothing_decided_is_an_empty_list_not_a_fallback(self):
        self.assertEqual(ah.build_recently_scored(self.db, tickers=["MSFT"], days=7), [])

    def test_unfiltered_answer_is_unchanged(self):
        rows = ah.build_recently_scored(self.db)
        tickers = {r["ticker"] for r in rows}
        self.assertEqual(tickers, {"NVDA", "AAPL", "TSLA", "AMD"})
        self.assertEqual(len(rows), 17)  # 3 NVDA + 1 AAPL + 1 TSLA + 12 AMD (no per-stock cap)


if __name__ == "__main__":
    unittest.main()
