"""Plug-in gap list (services/plugin_demand.py): only screened gaps are kept,
counts and distinct days add up, old entries expire, the list is capped,
and nothing about the asker is stored. Runs on SQLite; also on Postgres when
TEST_PG_DSN is set."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from services import plugin_demand as pd  # noqa: E402

T1 = datetime(2026, 12, 15, 9, 0)
T1b = datetime(2026, 12, 15, 18, 0)
T2 = datetime(2026, 12, 16, 10, 0)



LISTED = ("ABCD", "ZZZZ", "EFGH", "OLD", "NEW", "AAA", "BBB", "CCC", "BAD", "NVDA")

class TestScreening(unittest.TestCase):
    def test_names_are_normalised(self):
        self.assertEqual(pd.clean_name("  @MeetKevin "), "meetkevin")
        self.assertEqual(pd.clean_name("Dan   Ives"), "dan ives")
        self.assertEqual(pd.clean_name("J.P. Morgan"), "j.p. morgan")
        self.assertEqual(pd.clean_name("מיכה סטוקס"), "מיכה סטוקס")

    def test_personal_or_junk_text_is_dropped(self):
        for bad in ("someone@example.com", "https://youtube.com/@x", "www.site.io",
                    "call me 054-1234567", "123456", "x", "", None, 42,
                    "is this guy any good at picking stocks or not really",
                    "a" * 61):
            self.assertIsNone(pd.clean_name(bad), bad)

    def test_tickers(self):
        self.assertEqual(pd.clean_ticker("$nvda"), "NVDA")
        self.assertEqual(pd.clean_ticker("BRK.B"), "BRK.B")
        self.assertEqual(pd.clean_ticker("ESLT.TA"), "ESLT.TA")
        for bad in ("", "NV DA", "DROP;TABLE", "A" * 13, None):
            self.assertIsNone(pd.clean_ticker(bad), bad)

    def test_keys(self):
        self.assertEqual(pd.entry_key("call", forecaster_id=7, ticker="nvda", direction="up"),
                         "plugin_demand:call:7:NVDA:up")
        self.assertEqual(pd.entry_key("call", forecaster_id="7", ticker="NVDA"),
                         "plugin_demand:call:7:NVDA:any")
        self.assertIsNone(pd.entry_key("call", forecaster_id=7))
        self.assertIsNone(pd.entry_key("forecaster", forecaster_id=0))
        self.assertIsNone(pd.entry_key("forecaster", forecaster_id="abc"))
        self.assertIsNone(pd.entry_key("question", value="anything"))

    def test_bad_input_never_touches_the_database(self):
        class Db:
            def execute(self, *a, **k):
                raise AssertionError("must not touch the database")

        self.assertFalse(pd.record(Db(), "name", "me@example.com"))
        self.assertFalse(pd.record(Db(), "nope", "x"))
        pd.forget(Db(), "ticker", "bad ticker")

    def test_a_database_error_never_breaks_an_answer(self):
        class Db:
            def execute(self, *a, **k):
                raise RuntimeError("db down")

            def rollback(self):
                pass

        self.assertFalse(pd.record(Db(), "ticker", "NVDA"))
        pd.forget(Db(), "ticker", "NVDA")


class _Base:
    dsn = "sqlite://"

    def setUp(self):
        self.engine = create_engine(self.dsn)
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS config"))
            c.execute(text("CREATE TABLE config (key VARCHAR PRIMARY KEY, value VARCHAR)"))
            c.execute(text("INSERT INTO config VALUES ('duels_enabled', 'true')"))
            # The listed-company list (IR2): only these symbols are kept.
            c.execute(text("DROP TABLE IF EXISTS company_profiles"))
            c.execute(text("CREATE TABLE company_profiles (ticker VARCHAR PRIMARY KEY)"))
            for t in LISTED:
                c.execute(text("INSERT INTO company_profiles VALUES (:t)"), {"t": t})
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def stored(self, key):
        v = self.db.execute(text("SELECT value FROM config WHERE key = :k"), {"k": key}).scalar()
        return json.loads(v) if v else None

    def test_asks_and_distinct_days(self):
        self.assertTrue(pd.record(self.db, "name", "Meet Kevin", via="request", now=T1))
        self.assertTrue(pd.record(self.db, "name", "@meetkevin", via="request", now=T1b))  # other spelling
        self.assertTrue(pd.record(self.db, "name", "meet kevin", via="request", now=T1b))
        self.assertTrue(pd.record(self.db, "name", "Meet  Kevin", via="request", now=T2))
        got = self.stored("plugin_demand:name:meet kevin")
        self.assertEqual((got["asks"], got["days"]), (3, 2))
        # The day only, never the time (red team IR1): notes sent by one
        # answer must not be matched up by a shared stamp.
        self.assertEqual(got["first"], "2026-12-15")
        self.assertEqual(got["last"], "2026-12-16")
        self.assertEqual(self.stored("plugin_demand:name:meetkevin")["asks"], 1)

    def test_old_full_stamp_is_cut_to_the_day_on_next_ask(self):
        key = "plugin_demand:ticker:ABCD"
        self.db.execute(text("INSERT INTO config (key, value) VALUES (:k, :v)"),
                        {"k": key, "v": json.dumps({"first": "2026-12-14T08:01:02Z",
                                                    "last": "2026-12-14T08:01:02Z",
                                                    "asks": 1, "days": 1})})
        self.db.commit()
        pd.record(self.db, "ticker", "ABCD", now=T1)
        got = self.stored(key)
        self.assertEqual((got["first"], got["last"], got["days"]), ("2026-12-14", "2026-12-15", 2))

    def test_only_the_gap_is_stored(self):
        pd.record(self.db, "call", forecaster_id=12, ticker="nvda", direction="up", now=T1)
        got = self.stored("plugin_demand:call:12:NVDA:up")
        self.assertEqual(set(got), {"first", "last", "asks", "days"})

    def test_pending_order_and_shape(self):
        pd.record(self.db, "ticker", "ZZZZ", now=T1)
        for t in (T1, T2):
            pd.record(self.db, "ticker", "ABCD", now=t)
        for _ in range(3):
            pd.record(self.db, "ticker", "EFGH", now=T2)
        pd.record(self.db, "call", forecaster_id=5, ticker="TSLA", direction="down", now=T2)
        pd.record(self.db, "forecaster", forecaster_id=9, now=T2)
        rows = pd.pending(self.db, kind="ticker", now=T2)
        self.assertEqual([r["ticker"] for r in rows], ["ABCD", "EFGH", "ZZZZ"])
        self.assertEqual(rows[0]["days_asked"], 2)
        call = pd.pending(self.db, kind="call", now=T2)[0]
        self.assertEqual((call["forecaster_id"], call["ticker"], call["direction"]),
                         (5, "TSLA", "down"))
        self.assertEqual(pd.pending(self.db, kind="forecaster", now=T2)[0]["forecaster_id"], 9)
        self.assertEqual(len(pd.pending(self.db, now=T2)), 5)
        self.assertEqual(pd.pending(self.db, kind="bogus"), [])
        # Unrelated config rows are never listed or touched.
        self.assertEqual(self.stored("duels_enabled"), True)

    def test_old_entries_expire(self):
        old = T2 - timedelta(days=pd.KEEP_DAYS + 1)
        pd.record(self.db, "ticker", "OLD", now=old)
        pd.record(self.db, "ticker", "NEW", now=T2)
        self.assertEqual([r["ticker"] for r in pd.pending(self.db, now=T2)], ["NEW"])
        self.assertEqual(pd.purge(self.db, now=T2), 1)
        self.assertIsNone(self.stored("plugin_demand:ticker:OLD"))
        self.assertEqual(self.stored("duels_enabled"), True)

    def test_cap_and_forget(self):
        old_cap = pd.MAX_PER_KIND
        pd.MAX_PER_KIND = 2
        try:
            pd.record(self.db, "ticker", "AAA", now=T1)
            pd.record(self.db, "ticker", "BBB", now=T1)
            self.assertFalse(pd.record(self.db, "ticker", "CCC", now=T1))
            self.assertTrue(pd.record(self.db, "ticker", "AAA", now=T1))  # known ones still count
            self.assertTrue(pd.record(self.db, "name", "other kind", via="request", now=T1))  # per-kind cap
            # Once old entries expire, room frees up.
            self.assertTrue(pd.record(self.db, "ticker", "CCC",
                                      now=T1 + timedelta(days=pd.KEEP_DAYS + 1)))
        finally:
            pd.MAX_PER_KIND = old_cap
        pd.forget(self.db, "ticker", "CCC")
        self.assertIsNone(self.stored("plugin_demand:ticker:CCC"))

    def test_summary_line(self):
        self.assertIsNone(pd.summary_line(self.db, now=T2))
        for _ in range(3):
            pd.record(self.db, "name", "Meet Kevin", via="request", now=T2)
        pd.record(self.db, "name", "Someone Else", via="request", now=T2)
        pd.record(self.db, "call", forecaster_id=1, ticker="NVDA", now=T2)
        line = pd.summary_line(self.db, now=T2)
        self.assertIn("2 שמות", line)
        self.assertIn("meet kevin, 3 פעמים", line)
        self.assertIn("1 קריאות", line)
        self.assertNotIn("מניות", line)
        # Older than a week: not in the weekly line.
        self.assertIsNone(pd.summary_line(self.db, now=T2 + timedelta(days=8)))

    def test_name_kept_only_from_the_request_page(self):
        # Red team IR3: plug-in answers never send a name, but older versions
        # in use did. Only the request page's own notes are kept.
        self.assertFalse(pd.record(self.db, "name", "Someone Typed", now=T1))
        self.assertIsNone(self.stored("plugin_demand:name:someone typed"))
        self.assertTrue(pd.record(self.db, "name", "Someone Typed", via="request", now=T1))

    def test_ticker_kept_only_when_listed(self):
        # A string that only looks like a symbol (initials, a surname, a
        # private company) is typed text: dropped (red team IR2).
        self.assertFalse(pd.record(self.db, "ticker", "JSMITH", now=T1))
        self.assertIsNone(self.stored("plugin_demand:ticker:JSMITH"))
        self.assertTrue(pd.record(self.db, "ticker", "ABCD", now=T1))
        self.assertTrue(pd.record(self.db, "ticker", "DOGE", now=T1))  # coin list
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE company_profiles"))
        # No list to check against: fail closed.
        self.assertFalse(pd.record(self.db, "ticker", "EFGH", now=T1))
        self.assertTrue(pd.record(self.db, "call", forecaster_id=1, ticker="ZZZZ", now=T1))

    def test_corrupt_row_is_reset_not_crash(self):
        self.db.execute(text("INSERT INTO config VALUES ('plugin_demand:ticker:BAD', 'not json')"))
        self.db.commit()
        self.assertTrue(pd.record(self.db, "ticker", "BAD", now=T1))
        self.assertEqual(self.stored("plugin_demand:ticker:BAD")["asks"], 1)


class TestSqlite(_Base, unittest.TestCase):
    pass


@unittest.skipUnless(os.environ.get("TEST_PG_DSN"), "TEST_PG_DSN not set")
class TestPostgres(_Base, unittest.TestCase):
    dsn = os.environ.get("TEST_PG_DSN", "")


class TestRouter(unittest.TestCase):
    def test_note_and_admin_list(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy.pool import StaticPool

        from database import get_db
        from rate_limit import limiter
        from routers import mcp_usage as r

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
        with engine.begin() as c:
            c.execute(text("CREATE TABLE config (key VARCHAR PRIMARY KEY, value VARCHAR)"))
        S = sessionmaker(bind=engine)

        def _db():
            d = S()
            try:
                yield d
            finally:
                d.close()

        app = FastAPI()
        app.state.limiter = limiter
        app.include_router(r.router, prefix="/api")
        app.dependency_overrides[get_db] = _db
        cl = TestClient(app)
        ok = cl.post("/api/mcp/demand", json={"kind": "name", "value": "Meet Kevin",
                                                       "via": "request"})
        self.assertEqual(ok.status_code, 204)
        cl.post("/api/mcp/demand", json={"kind": "call", "forecaster_id": 3,
                                         "ticker": "NVDA", "direction": "up"})
        # Screened out quietly (no error, nothing stored).
        self.assertEqual(cl.post("/api/mcp/demand",
                                 json={"kind": "name", "value": "a@b.co",
                                       "via": "request"}).status_code, 204)
        # A name from a plug-in answer (old versions still send them): dropped.
        self.assertEqual(cl.post("/api/mcp/demand",
                                 json={"kind": "name", "value": "Typed Person"}).status_code, 204)
        # Only the request page's marker is accepted.
        self.assertEqual(cl.post("/api/mcp/demand", json={"kind": "name", "value": "x y",
                                                          "via": "chat"}).status_code, 422)
        # Unknown kinds are a validation error.
        self.assertEqual(cl.post("/api/mcp/demand",
                                 json={"kind": "question", "value": "x"}).status_code, 422)
        res = cl.get("/api/admin/plugin-demand")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["count"], 2)
        self.assertEqual({g["kind"] for g in body["gaps"]}, {"name", "call"})
        self.assertEqual(cl.get("/api/admin/plugin-demand?kind=name").json()["count"], 1)


if __name__ == "__main__":
    unittest.main()
