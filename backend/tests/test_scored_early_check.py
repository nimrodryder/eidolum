"""Daily check: calls scored before their exit-day close was in price_bars."""
from datetime import date, datetime

from services.price_bars_check import find_scored_early


def test_flags_score_taken_before_close_only():
    rows = [
        (1, "AAPL", datetime(2026, 12, 16), datetime(2026, 12, 16, 20, 15)),   # the old early score
        (2, "AAPL", datetime(2026, 12, 16), datetime(2026, 12, 17, 4, 30)),    # after the bar landed
        (3, "MSFT", date(2026, 12, 19), datetime(2026, 12, 21, 23, 0)),        # Sat -> Mon close not in yet
        (4, "MSFT", date(2026, 12, 19), datetime(2026, 12, 22, 5, 0)),
        (5, "X", None, datetime(2026, 12, 22, 5, 0)),
    ]
    assert [r[0] for r in find_scored_early(rows)] == [1, 3]


import os
import unittest

_DSN = os.environ.get("TEST_PG_DSN")


@unittest.skipUnless(_DSN, "needs TEST_PG_DSN")
class TestStillEarlyLine(unittest.TestCase):
    """27 Dec 2026: 18 calls scored early on 26 Dec 00:21Z showed on the 27 Dec
    02:40 line; the 48 h line would read 0 on 28 Dec while they stay wrong.
    The 30-day line keeps them until they are scored again after the close."""

    def setUp(self):
        import psycopg2
        c = psycopg2.connect(_DSN)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_se'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_se")
        c.close()
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        self.engine = create_engine("postgresql+psycopg2://postgres:pg@localhost/tdb_se")
        with self.engine.begin() as cx:
            cx.exec_driver_sql("DROP TABLE IF EXISTS predictions")
            cx.exec_driver_sql("""CREATE TABLE predictions (id BIGINT PRIMARY KEY, ticker TEXT, outcome TEXT,
                evaluation_date TIMESTAMP, evaluated_at TIMESTAMP, prediction_category TEXT)""")
            cx.exec_driver_sql("""INSERT INTO predictions VALUES
                (1, 'LEXX', 'miss', '2026-12-25', '2026-12-26 00:21', NULL),   -- early, never re-scored
                (2, 'AAA', 'hit', '2026-12-24', '2026-12-26 05:00', NULL),     -- after the close: fine
                (3, 'BBB', 'hit', '2026-12-25', '2026-12-29 05:00', NULL),     -- re-scored after the close
                (4, 'CCC', 'hit', '2026-12-01', '2026-12-01 20:00', NULL),     -- early, 27 days before
                (5, 'DDD', 'pending', '2026-12-25', '2026-12-26 00:21', NULL), -- not scored
                (6, 'EEE', 'miss', '2026-10-01', '2026-10-01 20:00', NULL)     -- early, outside 30 days""")
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_48h_line_forgets_and_30_day_line_keeps(self):
        from services.price_bars_check import STILL_EARLY_HOURS, check_scored_early
        night_27 = datetime(2026, 12, 27, 2, 40)
        night_28 = datetime(2026, 12, 28, 2, 40)
        self.assertEqual(check_scored_early(self.db, night_27)["count"], 1)
        self.assertEqual(check_scored_early(self.db, night_28)["count"], 0)   # the blind spot
        still = check_scored_early(self.db, night_28, hours=STILL_EARLY_HOURS)
        self.assertEqual(still["count"], 2)
        self.assertFalse(still["ok"])
        self.assertEqual(sorted(r.split()[0] for r in still["rows"]), ["1", "4"])
