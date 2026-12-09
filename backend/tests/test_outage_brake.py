"""2026-12-09: outages must never write permanent 'delisted' marks.

Runs against a real Postgres when TEST_PG_DSN is set (the SQL uses
Postgres-only syntax); skipped otherwise.
"""
import os
import sys
import unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

DSN = os.getenv("TEST_PG_DSN")

if DSN:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from jobs import retry_no_data as r
    from jobs import health_alert as h

TODAY = date.today()
NOW = datetime.utcnow()

DDL = """
DROP TABLE IF EXISTS predictions, price_bars, scraper_runs;
CREATE TABLE predictions (
  id SERIAL PRIMARY KEY, ticker TEXT, outcome TEXT, retry_count INT DEFAULT 0,
  evaluation_deferred BOOLEAN DEFAULT FALSE, prediction_date TIMESTAMP,
  evaluation_date TIMESTAMP, evaluation_summary TEXT, evaluated_at TIMESTAMP);
CREATE TABLE price_bars (ticker VARCHAR(20), bar_date DATE, close NUMERIC, PRIMARY KEY (ticker, bar_date));
CREATE TABLE scraper_runs (id SERIAL PRIMARY KEY, source VARCHAR(20), started_at TIMESTAMP,
  finished_at TIMESTAMP, status VARCHAR(20), items_inserted INT DEFAULT 0, error_message TEXT);
"""


@unittest.skipUnless(DSN, "TEST_PG_DSN not set")
class TestOutageBrake(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(DSN)
        with self.engine.begin() as c:
            for stmt in DDL.split(";"):
                if stmt.strip():
                    c.execute(text(stmt))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    # helpers
    def bar(self, ticker, d):
        self.db.execute(text("INSERT INTO price_bars VALUES (:t, :d, 100) ON CONFLICT DO NOTHING"),
                        {"t": ticker, "d": d})

    def spy_fresh(self):
        for i in range(0, 40):
            self.bar("SPY", TODAY - timedelta(days=i))

    def pred(self, ticker, eval_days_ago, retry=5, outcome="no_data"):
        return self.db.execute(text(
            "INSERT INTO predictions (ticker, outcome, retry_count, prediction_date, evaluation_date) "
            "VALUES (:t, :o, :r, :p, :e) RETURNING id"),
            {"t": ticker, "o": outcome, "r": retry,
             "p": NOW - timedelta(days=eval_days_ago + 90),
             "e": NOW - timedelta(days=eval_days_ago)}).scalar()

    def outcome(self, pid):
        return self.db.execute(text("SELECT outcome FROM predictions WHERE id=:i"), {"i": pid}).scalar()

    # rule 3c
    def test_stale_market_data_marks_nothing(self):
        self.bar("SPY", TODAY - timedelta(days=20))   # price feed down for 20 days
        gone = self.pred("GONE", 400)
        r._reset_brake(self.db)
        self.assertEqual(r._purge_retry_exhausted(self.db, NOW), 0)
        self.assertEqual(self.outcome(gone), "no_data")

    def test_fresh_market_marks_real_delisting_only(self):
        self.spy_fresh()
        self.bar("LIVE", TODAY - timedelta(days=1))
        gone = self.pred("GONE", 100)
        live = self.pred("LIVE", 100)
        r._reset_brake(self.db)
        self.assertEqual(r._purge_retry_exhausted(self.db, NOW), 1)
        self.assertEqual(self.outcome(gone), "delisted")
        self.assertEqual(self.outcome(live), "no_data")
        self.assertIsNotNone(self.db.execute(
            text("SELECT evaluated_at FROM predictions WHERE id=:i"), {"i": gone}).scalar())

    def test_flood_over_cap_marks_nothing(self):
        self.spy_fresh()
        ids = [self.pred(f"G{i}", 100) for i in range(5)]
        old = r.MAX_DELISTED_PER_RUN
        r.MAX_DELISTED_PER_RUN = 3
        try:
            r._reset_brake(self.db)
            self.assertEqual(r._purge_retry_exhausted(self.db, NOW), 0)
        finally:
            r.MAX_DELISTED_PER_RUN = old
        self.assertEqual({self.outcome(i) for i in ids}, {"no_data"})

    # _purge_stale_fmp
    def _fmp_case(self, local_bars_after_fmp_end):
        self.spy_fresh()
        fmp_end = TODAY - timedelta(days=160)
        if local_bars_after_fmp_end:
            self.bar("STX", TODAY - timedelta(days=2))
            self.bar("STX", fmp_end + timedelta(days=30))
        pid = self.pred("STX", 30)
        prices = {(fmp_end - timedelta(days=i)).isoformat(): 100.0 for i in range(5)}
        preds = [{"id": pid, "evaluation_date": NOW - timedelta(days=30)}]
        r._reset_brake(self.db)
        fresh, n = r._purge_stale_fmp(preds, prices, self.db, NOW)
        return pid, fresh, n

    def test_fmp_stale_but_ticker_trades_is_not_marked(self):
        pid, fresh, n = self._fmp_case(local_bars_after_fmp_end=True)
        self.assertEqual(n, 0)
        self.assertEqual(fresh, [])
        self.assertEqual(self.outcome(pid), "no_data")

    def test_fmp_stale_and_no_local_bars_is_marked(self):
        pid, fresh, n = self._fmp_case(local_bars_after_fmp_end=False)
        self.assertEqual(n, 1)
        self.assertEqual(self.outcome(pid), "delisted")

    def test_fmp_purge_respects_stale_market(self):
        fmp_end = TODAY - timedelta(days=160)
        pid = self.pred("OLD", 30)
        prices = {fmp_end.isoformat(): 1.0}
        r._reset_brake(self.db)   # no SPY bars at all -> brake on
        fresh, n = r._purge_stale_fmp(
            [{"id": pid, "evaluation_date": NOW - timedelta(days=30)}], prices, self.db, NOW)
        self.assertEqual(n, 0)
        self.assertEqual(self.outcome(pid), "no_data")

    # health report
    def test_health_report_flags_outage(self):
        self.bar("SPY", TODAY - timedelta(days=12))
        self.db.execute(text("INSERT INTO scraper_runs (source, started_at, items_inserted, error_message) "
                             "VALUES ('x', :t, 0, '402 Payment Required')"), {"t": NOW - timedelta(hours=3)})
        rep = h.build_report(self.db, NOW)
        red = {c["name"] for c in rep["red"]}
        self.assertIn("מחירי שוק", red)
        self.assertIn("קריאות חדשות", red)
        self.assertIn("מקור: x", red)
        subject, html = h.render(rep)
        self.assertIn("בעיות", subject)
        self.assertIn("402 Payment Required", html)

    def test_health_report_all_green(self):
        self.spy_fresh()
        for i in range(3000):
            self.bar(f"T{i}", TODAY)
        for _ in range(40):
            self.pred("AAPL", -60, retry=0, outcome="pending")  # future eval, made recently
        self.db.execute(text("UPDATE predictions SET prediction_date = :p"), {"p": NOW - timedelta(days=1)})
        self.db.execute(text("INSERT INTO scraper_runs (source, started_at, items_inserted) "
                             "VALUES ('x', :t, 5)"), {"t": NOW - timedelta(hours=3)})
        rep = h.build_report(self.db, NOW)
        self.assertEqual(rep["red"], [], rep["red"])
        old = h.HEARTBEAT_WEEKDAY
        h.HEARTBEAT_WEEKDAY = (NOW.weekday() + 1) % 7   # not heartbeat day
        try:
            res = h.run_health_alert(self.db, NOW)
        finally:
            h.HEARTBEAT_WEEKDAY = old
        self.assertEqual(res, {"sent": False, "reason": "all ok", "red": 0})


if __name__ == "__main__":
    unittest.main()
