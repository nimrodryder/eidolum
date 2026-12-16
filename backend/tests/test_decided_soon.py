"""Open calls about to be decided (services/decided_soon.py).

The pure parts always run. The SQL runs against a real Postgres when
TEST_PG_URL is set (a throwaway local cluster); otherwise it is skipped.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import decided_soon as ds

NOW = dt.datetime(2026, 12, 12, 9, 0)


class TestQueryShape(unittest.TestCase):
    def test_query_keeps_the_visibility_filters_and_no_third_party_fields(self):
        captured = []

        class Db:
            def execute(self, stmt, params=None):
                captured.append((str(stmt), params))

                class R:
                    def fetchall(self_inner):
                        return []
                return R()

        out = ds.build_decided_soon(Db(), days=7, source="wallst", ticker="nvda", now=NOW)
        self.assertEqual((out["open_calls_decided"], out["calls"]), (0, []))
        self.assertEqual((out["from"], out["to"], out["ticker"]), ("2026-12-12", "2026-12-19", "NVDA"))
        sql, params = captured[0]
        self.assertEqual(params["ticker"], "NVDA")
        self.assertEqual(params["src"], "wallst")
        self.assertIn("source_timestamp_seconds IS NULL", sql)
        self.assertIn("is_reported_speech", sql)
        for col in ("target_price", "entry_price", "actual_return", "exact_quote",
                    "context", "source_url"):
            self.assertNotIn(col, sql)

    def test_unknown_source_is_ignored(self):
        class Db:
            def execute(self, stmt, params=None):
                self.params = params

                class R:
                    def fetchall(self_inner):
                        return []
                return R()

        db = Db()
        out = ds.build_decided_soon(db, days=7, source="reddit", now=NOW)
        self.assertNotIn("src", db.params)
        self.assertIsNone(out["source"])


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text, firm text)"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, company_name text)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, prediction_date timestamp, evaluation_date timestamp, "
                "window_days int, source_type text, verified_by text, source_timestamp_seconds int, "
                "conviction_level text, is_reported_speech boolean, is_ambiguous_symbol boolean, "
                "is_weak_basket_call boolean, is_holding_disclosure boolean, is_no_claim boolean, "
                "is_no_gradeable_claim boolean, target_price float)"))
            for fid, name, firm in [(1, "Ann Lee", "Big Bank"), (2, "Bo Park", "Small Bank"),
                                    (3, "Tube Guy", None), (4, "Site User", None)]:
                c.execute(text("INSERT INTO forecasters VALUES (:i, :n, :f)"),
                          {"i": fid, "n": name, "f": firm})
            c.execute(text("INSERT INTO ticker_sectors VALUES ('NVDA', 'NVIDIA')"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def _add(self, fid, ticker, direction, outcome, eval_in_days, src="article", ts=None,
             reported=False, n=1):
        ev = NOW + dt.timedelta(days=eval_in_days)
        with self.engine.begin() as c:
            for _ in range(n):
                c.execute(self.text(
                    "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, "
                    "prediction_date, evaluation_date, window_days, source_type, "
                    "source_timestamp_seconds, is_reported_speech, target_price) "
                    "VALUES (:f, :t, :d, :o, :pd, :ed, 90, :s, :ts, :rs, 999)"),
                    {"f": fid, "t": ticker, "d": direction, "o": outcome,
                     "pd": ev - dt.timedelta(days=90), "ed": ev, "s": src, "ts": ts,
                     "rs": reported})

    def test_lists_open_calls_in_the_window_with_each_record(self):
        # Ann: 40 checked (30 right, 4 close, 6 wrong) -> solid, 80%.
        self._add(1, "AAPL", "bullish", "hit", -200, n=30)
        self._add(1, "AAPL", "bullish", "near", -200, n=4)
        self._add(1, "AAPL", "bullish", "miss", -200, n=6)
        # Bo: 5 checked, all right -> not solid, listed after Ann.
        self._add(2, "MSFT", "bullish", "hit", -100, n=5)
        # Tube Guy: 35 checked at 50% -> solid but below Ann.
        self._add(3, "TSLA", "bullish", "hit", -50, src="youtube", ts=10, n=17)
        self._add(3, "TSLA", "bullish", "near", -50, src="youtube", ts=10, n=1)
        self._add(3, "TSLA", "bullish", "miss", -50, src="youtube", ts=10, n=17)

        self._add(1, "NVDA", "bullish", "pending", 3)
        self._add(1, "AMD", "bearish", "pending", 6)
        self._add(2, "NVDA", "bearish", "pending", 2)
        self._add(3, "TSLA", "bullish", "pending", 5, src="youtube", ts=12)
        # left out: outside the window, already past, neutral, hidden, community
        self._add(1, "META", "bullish", "pending", 9)
        self._add(1, "META", "bullish", "pending", -1)
        self._add(1, "META", "neutral", "pending", 2)
        self._add(1, "META", "bullish", "pending", 2, reported=True)
        self._add(3, "META", "bullish", "pending", 2, src="youtube", ts=None)
        self._add(4, "META", "bullish", "pending", 2, src="community")

        out = ds.build_decided_soon(self.db, days=7, now=NOW)
        self.assertEqual(out["open_calls_decided"], 4)
        self.assertEqual(out["by_source"], {"wallst": 3, "youtube": 1, "x": 0})
        order = [(c["forecaster_name"], c["ticker"]) for c in out["calls"]]
        self.assertEqual(order, [("Ann Lee", "NVDA"), ("Ann Lee", "AMD"),
                                 ("Tube Guy", "TSLA"), ("Bo Park", "NVDA")])
        first = out["calls"][0]
        self.assertEqual(first["record"], {"scored": 40, "right": 30, "close": 4,
                                           "wrong": 6, "accuracy": 80.0})
        self.assertEqual((first["days_left"], first["company_name"], first["firm"]),
                         (3, "NVIDIA", "Big Bank"))
        self.assertNotIn("target_price", first)

        only = ds.build_decided_soon(self.db, days=7, source="youtube", now=NOW)
        self.assertEqual([c["ticker"] for c in only["calls"]], ["TSLA"])
        nvda = ds.build_decided_soon(self.db, days=7, ticker="nvda", now=NOW)
        self.assertEqual([c["forecaster_name"] for c in nvda["calls"]], ["Ann Lee", "Bo Park"])

    def test_shared_records_give_the_same_list(self):
        # The API reads every record once and shares it between lists.
        self._add(1, "AAPL", "bullish", "hit", -200, n=30)
        self._add(1, "AAPL", "bullish", "miss", -200, n=10)
        self._add(2, "MSFT", "bullish", "hit", -100, n=5)
        self._add(3, "TSLA", "bullish", "near", -50, src="youtube", ts=10, n=2)
        self._add(1, "NVDA", "bullish", "pending", 3)
        self._add(2, "NVDA", "bearish", "pending", 2)
        self._add(3, "TSLA", "bullish", "pending", 5, src="youtube", ts=12)
        records = ds.build_records(self.db)
        self.assertEqual(records, {1: (30, 0, 10), 2: (5, 0, 0), 3: (0, 2, 0)})
        self.assertEqual(ds.build_records(self.db, [2, None]), {2: (5, 0, 0)})
        self.assertEqual(ds.build_records(self.db, []), {})
        for kw in ({}, {"source": "youtube"}, {"source": "x"}, {"ticker": "nvda"}):
            self.assertEqual(ds.build_decided_soon(self.db, days=7, now=NOW, records=records, **kw),
                             ds.build_decided_soon(self.db, days=7, now=NOW, **kw), kw)
        x = ds.build_decided_soon(self.db, days=7, source="x", now=NOW, records=records)
        self.assertEqual((x["open_calls_decided"], x["calls"]), (0, []))

    def test_one_caller_cannot_fill_the_list(self):
        self._add(1, "NVDA", "bullish", "pending", 2, n=5)
        self._add(2, "AMD", "bullish", "pending", 4)
        out = ds.build_decided_soon(self.db, days=7, now=NOW)
        names = [c["forecaster_name"] for c in out["calls"]]
        self.assertEqual(names.count("Ann Lee"), ds.MAX_CALLS_PER_FORECASTER)
        self.assertIn("Bo Park", names)
        self.assertEqual(out["open_calls_decided"], 6)  # the total still counts every call


if __name__ == "__main__":
    unittest.main()
