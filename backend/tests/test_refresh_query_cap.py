"""Cache-refresh jobs cap their own query time (2026-12-22).

The background pool's connect-event `SET statement_timeout = 30s` is undone
when the connection first goes back to the pool, so pooled background
connections run with no statement limit. refresh_homepage_data and
refresh_global_stats hung for hours that way and blocked the maintenance
thread. They now set a per-transaction limit themselves."""
import os
import time
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from jobs._query_cap import cap_query_time

PG = os.getenv("TEST_PG_URL")
SRC_DIR = os.path.join(os.path.dirname(__file__), "..", "jobs")


class TestSourceCallsCap(unittest.TestCase):
    def test_both_refresh_jobs_cap_first(self):
        for name, fn in (("refresh_homepage_data.py", "def refresh_homepage_data(db)"),
                         ("refresh_global_stats.py", "def refresh_global_stats(db)")):
            src = open(os.path.join(SRC_DIR, name)).read()
            body = src[src.index(fn):]
            first_exec = min(i for i in (body.find("db.execute"), body.find("compute_homepage_payload(db)")) if i > 0)
            self.assertLess(body.find("cap_query_time(db)"), first_exec, name)
            self.assertGreater(body.find("cap_query_time(db)"), 0, name)


class TestCapOnSqlite(unittest.TestCase):
    def test_noop_on_sqlite(self):
        db = sessionmaker(bind=create_engine("sqlite://"))()
        cap_query_time(db)  # must not raise
        self.assertEqual(db.execute(text("select 1")).scalar(), 1)


@unittest.skipUnless(PG, "needs TEST_PG_URL")
class TestCapOnPostgres(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(PG, pool_size=1, max_overflow=0)
        self.S = sessionmaker(bind=self.engine)

    def tearDown(self):
        self.engine.dispose()

    def test_leaked_no_limit_is_capped_for_this_transaction_only(self):
        db = self.S()
        db.execute(text("SET statement_timeout = 0"))  # what batch jobs do
        db.commit()
        db.close()
        db = self.S()
        self.assertEqual(db.execute(text("show statement_timeout")).scalar(), "0")
        cap_query_time(db, "300ms")
        t = time.time()
        with self.assertRaises(Exception):
            db.execute(text("select pg_sleep(5)"))
        self.assertLess(time.time() - t, 3)
        db.rollback()
        # SET LOCAL ends with the transaction: nothing leaks to the next job.
        self.assertEqual(db.execute(text("show statement_timeout")).scalar(), "0")
        db.close()


if __name__ == "__main__":
    unittest.main()
