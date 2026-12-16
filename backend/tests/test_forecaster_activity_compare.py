"""Watchlist activity and two-forecaster compare
(services/forecaster_activity.py, services/forecaster_compare.py).

The SQL runs against a real Postgres when TEST_PG_URL is set (a throwaway
local cluster); otherwise it is skipped.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import forecaster_compare as fcmp
from services.alpha_rank import ALPHA_MIN_CALLS

NOW = dt.datetime(2026, 12, 10, 12, 0)


class TestTally(unittest.TestCase):
    def test_sum_of_tallies(self):
        t = fcmp._sum([fcmp._tally(2, 1, 1), fcmp._tally(1, 0, 3)])
        self.assertEqual(t, {"scored": 8, "right": 3, "close": 1, "wrong": 4, "accuracy": 43.8})
        self.assertIsNone(fcmp._sum([])["accuracy"])


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        from services import sector_filter

        sector_filter._cache.update({"p": None, "ts": None, "at": 0.0})
        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors, "
                           "prediction_alpha_13w"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text)"))
            c.execute(text("INSERT INTO forecasters VALUES (7, 'A'), (8, 'B')"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, company_name text, sector text)"))
            c.execute(text("INSERT INTO ticker_sectors VALUES ('NVDA', 'NVIDIA', 'Technology'), "
                           "('AMD', 'AMD', 'Technology'), ('JPM', 'JPMorgan', 'Financial Services')"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, prediction_date timestamp, evaluation_date timestamp, "
                "window_days int, sector text, source_type text, verified_by text, "
                "source_timestamp_seconds int, conviction_level text, is_reported_speech boolean, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, "
                "is_holding_disclosure boolean, is_no_claim boolean, is_no_gradeable_claim boolean)"))
            c.execute(text(
                "CREATE TABLE prediction_alpha_13w (prediction_id int PRIMARY KEY, window_close date, "
                "alpha_13w float, stock_return float, spy_return float)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def _add(self, fid, ticker, direction, outcome, made, checked=None, reported=False,
             sector=None, alpha=None):
        with self.engine.begin() as c:
            pid = c.execute(self.text(
                "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, prediction_date, "
                "evaluation_date, window_days, sector, source_type, is_reported_speech) "
                "VALUES (:f, :t, :d, :o, :pd, :ed, 90, :s, 'article', :rs) RETURNING id"),
                {"f": fid, "t": ticker, "d": direction, "o": outcome, "pd": made,
                 "ed": checked or made + dt.timedelta(days=90), "s": sector, "rs": reported}).scalar()
            if alpha is not None:
                c.execute(self.text(
                    "INSERT INTO prediction_alpha_13w VALUES (:p, CURRENT_DATE - 30, :a, :a + 1, 1)"),
                    {"p": pid, "a": alpha})

    # ── exact counts per period ──
    def test_accuracy_periods_count_every_call(self):
        from services.forecaster_activity import accuracy_periods

        day = dt.timedelta(days=1)
        made = NOW - 900 * day
        for _ in range(3):
            self._add(7, "NVDA", "bullish", "hit", made, NOW - 10 * day)
        self._add(7, "AMD", "bearish", "near", made, NOW - 364 * day)      # last day inside 12 months
        self._add(7, "AMD", "bearish", "miss", made, NOW - 365 * day)      # just outside 12 months
        self._add(7, "JPM", "bullish", "incorrect", made, NOW - 729 * day)  # inside 2 years
        self._add(7, "JPM", "bullish", "correct", made, NOW - 731 * day)    # outside 2 years
        self._add(7, "JPM", "bullish", "hit", made, NOW - 5 * day, reported=True)  # hidden
        self._add(7, "JPM", "bullish", "pending", NOW - 5 * day)            # not scored
        self._add(8, "NVDA", "bullish", "hit", made, NOW - 5 * day)         # someone else

        out = accuracy_periods(self.db, 7, NOW)
        self.assertEqual(out["as_of"], "2026-12-10")
        y1, y2 = out["periods"]["last_12_months"], out["periods"]["last_2_years"]
        self.assertEqual((y1["scored"], y1["right"], y1["close"], y1["wrong"]), (4, 3, 1, 0))
        self.assertEqual((y2["scored"], y2["right"], y2["close"], y2["wrong"]), (6, 3, 1, 2))
        self.assertEqual(y1["accuracy"], 87.5)
        self.assertEqual(y1["from"], "2025-12-11")
        empty = accuracy_periods(self.db, 999, NOW)["periods"]["last_2_years"]
        self.assertEqual((empty["scored"], empty["accuracy"]), (0, None))

    # ── activity ──
    def test_activity_window(self):
        from services.forecaster_activity import forecaster_activity

        week_ago = NOW - dt.timedelta(days=3)
        self._add(7, "NVDA", "bullish", "hit", NOW - dt.timedelta(days=200), week_ago)
        self._add(7, "AMD", "bearish", "near", NOW - dt.timedelta(days=100), NOW - dt.timedelta(days=1))
        self._add(7, "JPM", "bullish", "miss", NOW - dt.timedelta(days=300), NOW - dt.timedelta(days=20))  # too old
        self._add(7, "NVDA", "bullish", "hit", NOW - dt.timedelta(days=200), week_ago, reported=True)  # hidden
        self._add(7, "AMD", "bullish", "pending", NOW - dt.timedelta(days=2))
        self._add(7, "JPM", "bearish", "pending", NOW - dt.timedelta(days=5))
        self._add(7, "JPM", "bearish", "pending", NOW - dt.timedelta(days=40))  # made too long ago
        self._add(8, "NVDA", "bullish", "hit", NOW - dt.timedelta(days=100), week_ago)  # someone else

        out = forecaster_activity(self.db, 7, 7, NOW)
        self.assertEqual(out["window"], {"from": "2026-12-03", "to": "2026-12-10", "days": 7})
        s = out["scored"]
        self.assertEqual((s["scored"], s["right"], s["close"], s["wrong"], s["accuracy"]), (2, 1, 1, 0, 75.0))
        self.assertEqual([c["ticker"] for c in s["calls"]], ["AMD", "NVDA"])  # newest result first
        self.assertEqual(s["calls"][1]["company_name"], "NVIDIA")
        n = out["new_calls"]
        self.assertEqual((n["count"], n["up"], n["down"]), (2, 1, 1))
        self.assertEqual([c["ticker"] for c in n["calls"]], ["AMD", "JPM"])
        self.assertEqual(out["last_call_date"], "2026-12-08")
        self.assertEqual(set(s["calls"][0]), {"id", "ticker", "company_name", "direction", "outcome",
                                              "prediction_date", "evaluation_date", "window_days"})

    def test_activity_quiet_forecaster(self):
        from services.forecaster_activity import forecaster_activity
        out = forecaster_activity(self.db, 8, 7, NOW)
        self.assertEqual(out["scored"]["scored"], 0)
        self.assertEqual(out["new_calls"]["count"], 0)
        self.assertIsNone(out["last_call_date"])

    # ── compare ──
    def _seed_compare(self):
        old = NOW - dt.timedelta(days=200)
        for i in range(ALPHA_MIN_CALLS):
            self._add(7, "NVDA", "bullish", "hit" if i % 2 else "miss", old, sector="Technology", alpha=4.0)
        self._add(7, "AMD", "bullish", "near", old, sector="Technology")
        self._add(7, "JPM", "bullish", "hit", old, sector="Financial Services")
        self._add(7, "NVDA", "bullish", "pending", NOW, sector="Technology")
        self._add(8, "NVDA", "bearish", "hit", old, sector="Technology", alpha=1.0)
        self._add(8, "NVDA", "bullish", "hit", old, sector="Technology")
        self._add(8, "JPM", "bullish", "miss", old, sector="Financial Services")

    def test_compare_all_sectors(self):
        self._seed_compare()
        out = fcmp.compare_forecasters(self.db, 7, 8)
        a, b = out["a"], out["b"]
        self.assertEqual((a["record"]["scored"], a["record"]["right"], a["record"]["close"]),
                         (ALPHA_MIN_CALLS + 2, ALPHA_MIN_CALLS // 2 + 1, 1))
        self.assertEqual((a["open"], a["stocks_called"]), (1, 3))
        self.assertEqual(a["up_vs_sp500"], {"calls": ALPHA_MIN_CALLS, "avg_alpha": 4.0,
                                            "avg_stock_return": 5.0, "avg_sp500_return": 1.0})
        self.assertEqual(b["up_vs_sp500"], {"calls": 0, "avg_alpha": None,
                                            "avg_stock_return": None, "avg_sp500_return": None})  # bearish only has alpha
        self.assertEqual(b["record"]["scored"], 3)
        sh = out["shared"]
        self.assertEqual(sh["tickers"], 2)  # NVDA and JPM
        self.assertEqual([t["ticker"] for t in sh["top"]], ["NVDA", "JPM"])
        self.assertEqual(sh["b"]["scored"], 3)
        self.assertEqual(sh["a"]["scored"], ALPHA_MIN_CALLS + 1)

    def test_compare_in_one_sector(self):
        self._seed_compare()
        out = fcmp.compare_forecasters(self.db, 7, 8, "Technology")
        self.assertEqual(out["sector"], "Technology")
        self.assertEqual(out["a"]["record"]["scored"], ALPHA_MIN_CALLS + 1)  # JPM left out
        self.assertEqual(out["b"]["record"]["scored"], 2)
        self.assertEqual(out["shared"]["tickers"], 1)
        self.assertEqual(out["shared"]["top"][0]["b"]["right"], 2)


if __name__ == "__main__":
    unittest.main()
