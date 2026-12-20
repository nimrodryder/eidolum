"""MCP plug-in usage counts: only known tools/modes, fixed app families,
one config row per day, no personal data. Runs on SQLite; also on Postgres
when TEST_PG_DSN is set (exercises SELECT ... FOR UPDATE)."""
import json
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from services import mcp_usage as u  # noqa: E402

DAY = date(2026, 12, 10)


class _Base:
    dsn = "sqlite://"

    def setUp(self):
        self.engine = create_engine(self.dsn)
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS config"))
            c.execute(text("CREATE TABLE config (key VARCHAR PRIMARY KEY, value VARCHAR)"))
            c.execute(text("INSERT INTO config VALUES ('duels_enabled', 'true')"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def stored(self, day=DAY):
        v = self.db.execute(text("SELECT value FROM config WHERE key = :k"),
                            {"k": f"mcp_usage:{day.isoformat()}"}).scalar()
        return json.loads(v) if v else None

    def test_counts_accumulate_in_one_row(self):
        for _ in range(3):
            self.assertTrue(u.record(self.db, "eidolum_get_forecaster", "hosted", "claude-ai", DAY))
        u.record(self.db, "eidolum_leaderboard", "local", "Claude Code", DAY)
        self.assertEqual(self.stored(), {
            "hosted|eidolum_get_forecaster|claude": 3,
            "local|eidolum_leaderboard|claude-code": 1,
        })
        n = self.db.execute(text("SELECT COUNT(*) FROM config WHERE key LIKE 'mcp_usage:%'")).scalar()
        self.assertEqual(n, 1)

    def test_unknown_tool_or_mode_is_ignored(self):
        self.assertFalse(u.record(self.db, "drop_table", "hosted", "x", DAY))
        self.assertFalse(u.record(self.db, "eidolum_overview", "cloud", "x", DAY))
        self.assertIsNone(self.stored())

    def test_free_text_client_never_stored(self):
        u.record(self.db, "eidolum_overview", "hosted", "john.doe@example.com laptop", DAY)
        self.assertEqual(self.stored(), {"hosted|eidolum_overview|other": 1})

    def test_corrupt_row_is_reset_not_crash(self):
        self.db.execute(text("INSERT INTO config VALUES ('mcp_usage:2026-12-10', 'not json')"))
        self.db.commit()
        self.assertTrue(u.record(self.db, "eidolum_overview", "local", None, DAY))
        self.assertEqual(self.stored(), {"local|eidolum_overview|other": 1})

    def test_daily_counts_and_summary(self):
        u.record(self.db, "eidolum_overview", "hosted", "claude-ai", date(2026, 12, 9))
        u.record(self.db, "eidolum_overview", "hosted", "cursor-vscode", date(2026, 12, 9))
        u.record(self.db, "eidolum_ticker_calls", "local", "claude-ai", DAY)
        u.record(self.db, "eidolum_overview", "local", "claude-ai", date(2026, 11, 1))  # outside 7d
        rows = u.daily_counts(self.db, days=7, today=DAY)
        self.assertEqual([r["day"] for r in rows], ["2026-12-10", "2026-12-09"])
        self.assertEqual(rows[1]["by_client"], {"claude": 1, "cursor": 1})
        line = u.summary_line(self.db, today=DAY)
        self.assertIn("2 שימושים אתמול", line)
        self.assertIn("3 ב-7 ימים", line)
        self.assertIn("דרך הקישור: 2", line)
        self.assertIn("התקנה מקומית: 1", line)

    def test_summary_when_unused(self):
        self.assertIn("אף אחד", u.summary_line(self.db, today=DAY))

    def test_outcome_kind_cards_version_buckets(self):
        u.record(self.db, "eidolum_ticker_calls", "hosted", "claude-ai", DAY, outcome="not_found",
                 input_kind="etf", cards="yes", version="0.24.2")
        u.record(self.db, "eidolum_ticker_calls", "local", "claude-ai", DAY, outcome="ok",
                 cards="unknown", version="0.23.0")
        self.assertEqual(self.stored(), {
            "hosted|eidolum_ticker_calls|claude": 1, "local|eidolum_ticker_calls|claude": 1,
            "o|eidolum_ticker_calls|not_found": 1, "o|eidolum_ticker_calls|ok": 1,
            "k|eidolum_ticker_calls|etf": 1, "c|hosted|yes": 1, "c|local|unknown": 1,
            "v|hosted|0.24.2": 1, "v|local|0.23.0": 1,
        })
        (row,) = u.daily_counts(self.db, days=1, today=DAY)
        self.assertEqual(row["total"], 2)  # extra buckets are not calls
        self.assertEqual(row["outcomes"], {"eidolum_ticker_calls": {"not_found": 1, "ok": 1}})
        self.assertEqual(row["input_kinds"], {"eidolum_ticker_calls": {"etf": 1}})

    def test_values_outside_the_closed_lists_are_dropped(self):
        u.record(self.db, "eidolum_overview", "hosted", None, DAY, outcome="exploded",
                 input_kind="my search text", cards="maybe", version="1.0; DROP TABLE")
        self.assertEqual(self.stored(), {"hosted|eidolum_overview|other": 1})

    def test_test_traffic_and_unknown_tools_are_counted_apart(self):
        u.record(self.db, "eidolum_overview", "hosted", "claude-ai", DAY, outcome="ok", test=True)
        u.record(self.db, "unknown_tool", "hosted", "claude-ai", DAY)
        self.assertEqual(self.stored(), {"test|eidolum_overview|claude": 1, "x|unknown_tool|-": 1})
        (row,) = u.daily_counts(self.db, days=1, today=DAY)
        self.assertEqual((row["total"], row["test_calls"], row["unknown_tool"]), (0, 1, 1))
        line = u.summary_line(self.db, today=date(2026, 12, 11))
        self.assertIn("1 בדיקות שלנו", line)
        self.assertIn("1 קריאות לכלים שלא קיימים", line)

    def test_page_events_count_apart_from_tool_calls(self):
        for e in ("page", "page", "try_own", "add_claude"):
            u.record(self.db, "page", "hosted", "Mozilla/5.0 something", DAY, outcome=e)
        u.record(self.db, "page", "hosted", None, DAY, outcome="NVDA,TSLA")   # not an event word
        u.record(self.db, "page", "local", None, DAY, outcome="page")         # page is hosted only
        self.assertEqual(self.stored(), {"p|page|page": 2, "p|page|try_own": 1, "p|page|add_claude": 1})
        (row,) = u.daily_counts(self.db, days=1, today=DAY)
        self.assertEqual(row["total"], 0)
        self.assertEqual(row["page"], {"page": 2, "try_own": 1, "add_claude": 1})

    def test_prompts_and_portfolio_windows_count_apart(self):
        u.record(self.db, "prompt", "hosted", "claude-ai", DAY, prompt="my_weekly_check")
        u.record(self.db, "prompt", "local", None, DAY, prompt="my_weekly_check")
        u.record(self.db, "prompt", "hosted", None, DAY, prompt="NVDA AAPL")  # not a prompt name
        u.record(self.db, "eidolum_portfolio_check", "hosted", "claude-ai", DAY, outcome="ok",
                 pf_size="2-5", pf_answered="all", pf_window="7")
        (row,) = u.daily_counts(self.db, days=1, today=DAY)
        self.assertEqual(row["total"], 1)  # the portfolio call; prompts are not tool calls
        self.assertEqual(row["prompts"], {"my_weekly_check": 2})
        self.assertEqual(row["portfolio"]["window"], {"7": 1})
        self.assertNotIn("NVDA", json.dumps(self.stored()))

    def test_failing_tool_turns_the_check_red(self):
        for _ in range(8):
            u.record(self.db, "eidolum_leaderboard", "hosted", None, DAY, outcome="ok")
        for _ in range(2):
            u.record(self.db, "eidolum_leaderboard", "hosted", None, DAY, outcome="failed")
        for _ in range(3):  # too few calls to judge
            u.record(self.db, "eidolum_compare", "hosted", None, DAY, outcome="failed")
        nxt = date(2026, 12, 11)
        self.assertEqual(u.failing_tools(self.db, nxt),
                         [{"tool": "eidolum_leaderboard", "calls": 10, "failed": 2, "share": 0.2}])
        ok, detail = u.failing_check(self.db, nxt)
        self.assertFalse(ok)
        self.assertIn("leaderboard: 2 מתוך 10", detail)
        ok, _ = u.failing_check(self.db, DAY)  # nothing yesterday
        self.assertTrue(ok)

    def test_exactly_ten_percent_is_not_red(self):
        for i in range(10):
            u.record(self.db, "eidolum_overview", "local", None, DAY,
                     outcome="failed" if i == 0 else "ok")
        self.assertEqual(u.failing_tools(self.db, date(2026, 12, 11)), [])


class TestMcpUsageSqlite(_Base, unittest.TestCase):
    pass


@unittest.skipUnless(os.getenv("TEST_PG_DSN"), "TEST_PG_DSN not set")
class TestMcpUsagePostgres(_Base, unittest.TestCase):
    dsn = os.getenv("TEST_PG_DSN", "")


class TestClientFamily(unittest.TestCase):
    def test_families(self):
        cases = {
            "claude-ai": "claude", "Claude Desktop": "claude", "claude-code": "claude-code",
            "Claude Code": "claude-code", "openai-mcp": "chatgpt", "cursor-vscode": "cursor",
            "Visual Studio Code": "vscode", "mcp-inspector": "inspector", "": "other",
            None: "other", "my-secret-tool": "other", "claude": "claude",
        }
        for raw, fam in cases.items():
            self.assertEqual(u.client_family(raw), fam, raw)


class TestRouter(unittest.TestCase):
    def test_ping_endpoint(self):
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
        res = cl.post("/api/mcp/usage", json={"tool": "eidolum_overview", "mode": "hosted",
                                               "client": "claude-ai"})
        self.assertEqual(res.status_code, 204)
        bad = cl.post("/api/mcp/usage", json={"tool": "x", "mode": "hosted"})
        self.assertEqual(bad.status_code, 204)  # ignored, not an error
        res = cl.get("/api/admin/mcp-usage?days=3")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["total"], 1)

        # A call that went wrong keeps its public arguments only.
        res = cl.post("/api/mcp/usage", json={
            "tool": "eidolum_ticker_calls", "mode": "hosted", "client": "claude-ai",
            "outcome": "not_found", "input_kind": "etf", "cards": "yes", "version": "0.24.2",
            "case": {"ticker": "VOO", "query": "my whole question", "forecaster": "Some Name"}})
        self.assertEqual(res.status_code, 204)
        # Test traffic keeps no case.
        cl.post("/api/mcp/usage", json={"tool": "eidolum_ticker_calls", "mode": "hosted",
                                         "outcome": "not_found", "test": True,
                                         "case": {"ticker": "ZZZ"}})
        cases = cl.get("/api/admin/plugin-failures").json()["cases"]
        self.assertEqual([(c["tool"], c["args"]) for c in cases],
                         [("eidolum_ticker_calls", {"ticker": "VOO"})])
        rep = cl.post("/api/admin/plugin-failures/replay",
                      json={"results": [{"id": cases[0]["id"], "outcome": "ok"}]}).json()
        self.assertEqual(rep["newly_fixed"], 1)


if __name__ == "__main__":
    unittest.main()
