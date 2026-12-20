"""GET /api/activity/decided: calls on a few stocks whose check day fell in
the last N days (plug-in weekly portfolio check, 2026-12-20).

Red-team rules pinned here: window on the check day (not on when the scorer
ran), never after today, same row rules as the stock page record, per-stock
counts, slim rows without prices or quotes. SQL runs on a real Postgres when
TEST_PG_URL is set.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import decided_on_stocks as dos


class TestParseTickers(unittest.TestCase):
    def test_clean_list_order_kept_no_repeats(self):
        self.assertEqual(dos.parse_tickers(" nvda, AAPL,,brk.b,NVDA"), ["NVDA", "AAPL", "BRK.B"])

    def test_empty_bad_and_too_many_are_refused(self):
        for raw in (None, " , ", "AAPL,DROP TABLE", ",".join(f"T{i}" for i in range(26))):
            with self.assertRaises(ValueError):
                dos.parse_tickers(raw)
        self.assertEqual(len(dos.parse_tickers(",".join(f"T{i}" for i in range(25)))), 25)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    TODAY = dt.date(2026, 12, 20)

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.engine = create_engine(os.environ["TEST_PG_URL"])
        noon = dt.datetime(2026, 12, 20, 12, 0)
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, target_price float, entry_price float, outcome text, "
                "actual_return float, prediction_date timestamp, evaluation_date timestamp, "
                "evaluated_at timestamp, context text, exact_quote text, source_verbatim_quote text, "
                "source_type text, verified_by text, source_timestamp_seconds int, "
                "conviction_level text, is_reported_speech boolean, is_ambiguous_symbol boolean, "
                "is_weak_basket_call boolean, is_holding_disclosure boolean, is_no_claim boolean, "
                "is_no_gradeable_claim boolean)"))
            c.execute(text("INSERT INTO forecasters VALUES (1, 'Ann Lee'), (2, 'Tube Guy')"))

            def add(fid, ticker, days_ago, outcome="hit", scored_days_ago=None, **extra):
                cols = {"forecaster_id": fid, "ticker": ticker, "direction": "bullish",
                        "outcome": outcome, "actual_return": 5.0, "target_price": 999.0,
                        "source_verbatim_quote": "secret quote",
                        "prediction_date": noon - dt.timedelta(days=days_ago + 90),
                        "evaluation_date": noon - dt.timedelta(days=days_ago),
                        "evaluated_at": noon - dt.timedelta(
                            days=days_ago if scored_days_ago is None else scored_days_ago),
                        "source_type": "article", "verified_by": "fmp_grades", **extra}
                names = ", ".join(cols)
                vals = ", ".join(f":{k}" for k in cols)
                c.execute(text(f"INSERT INTO predictions ({names}) VALUES ({vals})"), cols)

            add(1, "NVDA", 0)                            # today: in
            add(1, "NVDA", 2, outcome="correct")
            add(1, "NVDA", 5, outcome="miss")
            add(1, "NVDA", 6, outcome="near")            # day 7 of a 7-day window: in
            add(1, "NVDA", 7)                            # day 8: out
            add(1, "NVDA", 120, scored_days_ago=1)       # re-scored yesterday, check day long ago: out
            add(1, "NVDA", -3)                           # check day in the future: out
            add(1, "NVDA", 1, outcome="pending")         # not scored: out
            add(2, "NVDA", 1, source_type="youtube", verified_by=None)  # YouTube, no video time: out
            add(1, "NVDA", 1, is_reported_speech=True)   # reported speech: out
            add(1, "AAPL", 3, outcome="incorrect")
            add(1, "TSLA", 1)                            # not asked for
            add(1, "PLTR", 2)                            # Wall St
            add(2, "PLTR", 1, source_type="youtube", verified_by=None,
                source_timestamp_seconds=30)             # YouTube with a video time
            for i in range(12):                          # capped at 10 rows, counts all 12
                add(1, "AMD", 1, outcome="hit" if i % 2 else "miss")
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def ask(self, tickers, days=7):
        return dos.decided_on_stocks(self.db, tickers, days=days, today=self.TODAY)

    def test_counts_window_and_rules(self):
        out = self.ask(["NVDA", "AAPL", "AMD", "SOFI"])
        self.assertEqual(out["window"], {"from": "2026-12-14", "to": "2026-12-20"})
        by = {t["ticker"]: t for t in out["tickers"]}
        self.assertEqual([t["ticker"] for t in out["tickers"]], ["NVDA", "AAPL", "AMD", "SOFI"])
        self.assertEqual(by["NVDA"], {"ticker": "NVDA", "decided": 4, "right": 2, "close": 1, "wrong": 1})
        self.assertEqual(by["AAPL"]["wrong"], 1)
        self.assertEqual(by["AMD"]["decided"], 12)
        self.assertEqual(by["SOFI"]["decided"], 0)

    def test_rows_slim_capped_and_newest_first(self):
        out = self.ask(["NVDA", "AMD"])
        amd = [c for c in out["calls"] if c["ticker"] == "AMD"]
        self.assertEqual(len(amd), dos.PER_TICKER)
        self.assertNotIn("TSLA", {c["ticker"] for c in out["calls"]})
        days = [c["check_day"] for c in out["calls"]]
        self.assertEqual(days, sorted(days, reverse=True))
        allowed = {"id", "ticker", "direction", "outcome", "check_day", "call_day",
                   "forecaster_id", "forecaster_name", "source"}
        for c in out["calls"]:
            self.assertEqual(set(c), allowed)
        self.assertNotIn("999", str(out))
        self.assertNotIn("secret quote", str(out))
        self.assertEqual(out["calls"][0]["source"], "wallst")

    def test_counts_match_stock_page_rule(self):
        """Same rows as a forecaster's record on the stock page
        (scored outcome + stock_record_filter_sql), restricted to the window."""
        from sqlalchemy import text
        from services.prediction_visibility import stock_record_filter_sql
        n = self.db.execute(text(f"""
            SELECT COUNT(*) FROM predictions p
            WHERE p.ticker = 'NVDA' AND p.outcome IN {dos._SCORED}
              AND p.evaluation_date >= '2026-12-14' AND p.evaluation_date < '2026-12-21'
              {stock_record_filter_sql("p")}
        """)).scalar()
        self.assertEqual(self.ask(["NVDA"])["tickers"][0]["decided"], n)

    def test_one_source_only(self):
        """The plug-in asks for Wall St only until YouTube / X call dates are
        fixed (PR 151): counts and rows both keep that source only."""
        both = self.ask(["PLTR"])
        self.assertEqual(both["tickers"][0]["decided"], 2)
        self.assertIsNone(both["source"])
        wall = dos.decided_on_stocks(self.db, ["PLTR"], days=7, today=self.TODAY, source="wallst")
        self.assertEqual(wall["source"], "wallst")
        self.assertEqual(wall["tickers"][0]["decided"], 1)
        self.assertEqual({c["source"] for c in wall["calls"]}, {"wallst"})
        tube = dos.decided_on_stocks(self.db, ["PLTR"], days=7, today=self.TODAY, source="youtube")
        self.assertEqual(tube["tickers"][0]["decided"], 1)
        self.assertEqual({c["source"] for c in tube["calls"]}, {"youtube"})

    def test_longer_window(self):
        out = self.ask(["NVDA"], days=30)
        self.assertEqual(out["tickers"][0]["decided"], 5)


class TestRoute(unittest.TestCase):
    def test_bad_list_is_422(self):
        from fastapi import HTTPException
        from routers import activity_hub as ah
        from starlette.requests import Request
        req = Request({"type": "http", "method": "GET", "path": "/api/activity/decided",
                       "headers": [], "query_string": b"", "client": ("1.2.3.4", 1)})
        with self.assertRaises(HTTPException) as e:
            ah.decided.__wrapped__(req, tickers="AAPL,DROP TABLE", days=7, source=None, db=None)
        self.assertEqual(e.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
