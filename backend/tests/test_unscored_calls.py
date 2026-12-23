"""Calls kept on the site without a score (no date / fair value).

Unit checks on the SQL pieces, plus a Postgres run of the 13-week refresh when
TEST_PG_URL is set (a throwaway local cluster); skipped otherwise.
"""
import os
import unittest
from datetime import date, timedelta

from services.alpha_rank import ALPHA_TABLE
from services.prediction_visibility import UNSCORED_REASONS, unscored_sql


class TestSqlPieces(unittest.TestCase):
    def test_unscored_sql_names_both_reasons(self):
        s = unscored_sql("p")
        self.assertEqual(UNSCORED_REASONS, ("no_date", "fair_value"))
        self.assertIn("p.evaluation_deferred IS TRUE", s)
        self.assertIn("'no_date'", s)
        self.assertIn("'fair_value'", s)

    def test_fill_skips_them_and_prune_touches_only_the_side_table(self):
        from jobs import refresh_alpha_13w as job
        self.assertIn(f"NOT {unscored_sql('p')}", job._FILL_SQL)
        prune = job._PRUNE_SQL.upper()
        self.assertIn(f"DELETE FROM {ALPHA_TABLE.upper()} A", prune)
        for forbidden in ("UPDATE PREDICTIONS", "DELETE FROM PREDICTIONS", "TRUNCATE", "DROP "):
            self.assertNotIn(forbidden, prune)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestRefreshOnPostgres(unittest.TestCase):
    def setUp(self):
        from pathlib import Path

        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        ddl = (Path(__file__).resolve().parents[1] / "migrations" / "0026_prediction_alpha_13w.sql").read_text()
        ddl = ddl.split("-- The services run as", 1)[0]          # table + index only
        with self.engine.begin() as c:
            c.execute(text(f"DROP TABLE IF EXISTS predictions, price_bars, {ALPHA_TABLE}"))
            c.execute(text(ddl))
            c.execute(text(
                "CREATE TABLE predictions (id int PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, prediction_date timestamp, sector text, "
                "evaluation_deferred boolean NOT NULL DEFAULT false, evaluation_deferred_reason text)"))
            c.execute(text("CREATE TABLE price_bars (ticker text, bar_date date, close float)"))
            d0 = date(2025, 1, 6)
            for i in range(0, 120):
                d = d0 + timedelta(days=i)
                c.execute(text("INSERT INTO price_bars VALUES ('AAA', :d, :c), ('SPY', :d, 100)"),
                          {"d": d, "c": 10 + i * 0.1})
            c.execute(text(
                "INSERT INTO predictions VALUES "
                "(1, 7, 'AAA', 'bullish', '2025-01-05', 'Tech', false, NULL), "
                "(2, 7, 'AAA', 'bullish', '2025-01-05', 'Tech', true, 'no_date'), "
                "(3, 7, 'AAA', 'bullish', '2025-01-05', 'Tech', true, 'long_horizon_thesis')"))
            # A cached value from before the call was taken out of the score.
            c.execute(text(f"INSERT INTO {ALPHA_TABLE} (prediction_id, forecaster_id, alpha_13w, "
                           "stock_return, spy_return, entry_date, window_close) "
                           "VALUES (2, 7, 5, 5, 0, '2025-01-06', '2025-04-07')"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        with self.engine.begin() as c:
            c.execute(self.text(f"DROP TABLE IF EXISTS predictions, price_bars, {ALPHA_TABLE}"))

    def ids(self):
        return sorted(r[0] for r in self.db.execute(self.text(f"SELECT prediction_id FROM {ALPHA_TABLE}")))

    def test_refresh_drops_and_skips_unscored_and_undo_restores(self):
        from jobs.refresh_alpha_13w import refresh_alpha_13w
        out = refresh_alpha_13w(self.db, full=True, today=date(2026, 12, 8))
        self.assertEqual(out["pruned"], 1)
        self.assertEqual(self.ids(), [1, 3])              # long-term thesis is not affected
        # Undo = clear the flag; the next refresh computes the value again.
        self.db.execute(self.text("UPDATE predictions SET evaluation_deferred = false, "
                                  "evaluation_deferred_reason = NULL WHERE id = 2"))
        self.db.commit()
        out = refresh_alpha_13w(self.db, full=True, today=date(2026, 12, 8))
        self.assertEqual(out["pruned"], 0)
        self.assertEqual(self.ids(), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
