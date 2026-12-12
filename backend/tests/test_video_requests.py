"""Requested YouTube videos Eidolum has not checked yet (services/video_requests.py).

Runs against a real Postgres when TEST_PG_URL is set (a throwaway local
cluster); otherwise only the input checks run.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import video_requests as vr

T1 = dt.datetime(2026, 12, 12, 9, 0)
T2 = dt.datetime(2026, 12, 13, 10, 0)


class TestInput(unittest.TestCase):
    def test_bad_ids_write_nothing(self):
        class Db:
            def execute(self, *a, **k):
                raise AssertionError("must not touch the database")

        for bad in ("", "short", "has space!!", "x" * 12, None, "../../etc/pa"):
            self.assertFalse(vr.record(Db(), bad))
            vr.forget(Db(), bad)

    def test_a_database_error_never_breaks_the_check(self):
        class Db:
            def execute(self, *a, **k):
                raise RuntimeError("db down")

            def rollback(self):
                pass

        self.assertFalse(vr.record(Db(), "Ab3_dEf-9hI"))
        vr.forget(Db(), "Ab3_dEf-9hI")


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS config"))
            c.execute(text("CREATE TABLE config (key varchar PRIMARY KEY, value text)"))
            c.execute(text("INSERT INTO config VALUES ('mcp_usage:2026-12-12', '{}')"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def test_counts_asks_lists_most_asked_first_and_forgets_found_videos(self):
        self.assertTrue(vr.record(self.db, "Ab3_dEf-9hI", now=T1))
        self.assertTrue(vr.record(self.db, "Ab3_dEf-9hI", now=T2))
        self.assertTrue(vr.record(self.db, "Zz9_yYx-8wV", now=T2))
        rows = vr.pending(self.db)
        self.assertEqual([(r["video_id"], r["asks"]) for r in rows],
                         [("Ab3_dEf-9hI", 2), ("Zz9_yYx-8wV", 1)])
        first = rows[0]
        self.assertEqual((first["first_asked"], first["last_asked"]),
                         ("2026-12-12T09:00:00Z", "2026-12-13T10:00:00Z"))
        self.assertEqual(first["url"], "https://www.youtube.com/watch?v=Ab3_dEf-9hI")
        self.assertEqual(set(first), {"video_id", "url", "asks", "first_asked", "last_asked"})

        vr.forget(self.db, "Ab3_dEf-9hI")
        self.assertEqual([r["video_id"] for r in vr.pending(self.db)], ["Zz9_yYx-8wV"])

    def test_the_list_is_capped(self):
        old = vr.MAX_REQUESTS
        vr.MAX_REQUESTS = 2
        try:
            self.assertTrue(vr.record(self.db, "aaaaaaaaaaa", now=T1))
            self.assertTrue(vr.record(self.db, "bbbbbbbbbbb", now=T1))
            self.assertFalse(vr.record(self.db, "ccccccccccc", now=T1))  # full: new video left out
            self.assertTrue(vr.record(self.db, "aaaaaaaaaaa", now=T2))   # known one still counts
        finally:
            vr.MAX_REQUESTS = old
        self.assertEqual(len(vr.pending(self.db)), 2)


if __name__ == "__main__":
    unittest.main()
