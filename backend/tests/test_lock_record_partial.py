"""lock_record: a partial batch seals every call before the first fresh one.

Regression (2026-12-22): any call from the last day held back the whole
partial batch, so with new calls arriving daily nothing was sealed after
2026-12-19. Runs the real job on Postgres when TEST_PG_URL is set.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestLockRecordPartial(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.engine = create_engine(os.environ["TEST_PG_URL"])
        here = os.path.dirname(__file__)
        ddl = open(os.path.join(here, "..", "migrations", "0028_record_lock.sql")).read()
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS record_lock_batches, predictions"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, target_price float, prediction_date timestamp, window_days int, "
                "source_url text)"
            ))
            c.exec_driver_sql(ddl)
        self.Session = sessionmaker(bind=self.engine)

    def _add(self, n, age_sql):
        from sqlalchemy import text
        with self.engine.begin() as c:
            for _ in range(n):
                c.execute(text(
                    "INSERT INTO predictions (forecaster_id, ticker, direction, target_price, "
                    f"prediction_date, window_days, source_url) VALUES (1, 'NVDA', 'bullish', 200, "
                    f"NOW() - INTERVAL '{age_sql}', 90, 'https://x/1')"
                ))

    def _run(self):
        from jobs.lock_record import lock_record
        db = self.Session()
        try:
            return lock_record(db)
        finally:
            db.close()

    def _sealed_to(self):
        from sqlalchemy import text
        with self.engine.begin() as c:
            return c.execute(text("SELECT COALESCE(MAX(to_id), 0) FROM record_lock_batches")).scalar()

    def test_old_calls_seal_even_when_a_fresh_call_follows(self):
        self._add(5, "3 days")   # ids 1-5
        self._add(1, "1 hour")   # id 6, fresh
        self._add(2, "40 days")  # ids 7-8: old date, but after the fresh one
        out = self._run()
        self.assertEqual(out["calls"], 5)
        self.assertEqual(self._sealed_to(), 5)
        # Nothing new is old enough yet: a second run seals nothing.
        self.assertEqual(self._run()["calls"], 0)

    def test_all_fresh_seals_nothing(self):
        self._add(3, "2 hours")
        self.assertEqual(self._run()["calls"], 0)
        self.assertEqual(self._sealed_to(), 0)

    def test_all_old_seals_everything(self):
        self._add(4, "2 days")
        self.assertEqual(self._run()["calls"], 4)
        self.assertEqual(self._sealed_to(), 4)


if __name__ == "__main__":
    unittest.main()
