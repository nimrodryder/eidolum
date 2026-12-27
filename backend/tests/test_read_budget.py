"""Hourly read budget, list depth cap and the address source switch."""
import asyncio
import json
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from starlette.requests import Request  # noqa: E402

import rate_limit  # noqa: E402
from middleware.read_budget import HourlyBudget, ReadBudgetMiddleware, counted  # noqa: E402
from utils.list_depth import list_max_rows, page_within_depth  # noqa: E402


def _scope(path="/api/tickers/NVDA/price", method="GET", headers=None):
    return {
        "type": "http", "method": method, "path": path, "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "client": ("10.0.0.1", 1234),
    }


def _run(mw, scope):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(msg):
        sent.append(msg)

    asyncio.run(mw(scope, receive, send))
    return sent


async def _ok_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


class Clock:
    def __init__(self, t=7200.0):
        self.t = t

    def __call__(self):
        return self.t


class TestHourlyBudget(unittest.TestCase):
    def test_refuses_after_budget_and_resets_next_hour(self):
        clock = Clock()
        b = HourlyBudget(3, clock=clock)
        self.assertEqual([b.take("a") for _ in range(4)], [True, True, True, False])
        self.assertTrue(b.take("b"))  # other visitors unaffected
        clock.t += 3600
        self.assertTrue(b.take("a"))

    def test_overflow_bucket_caps_memory(self):
        b = HourlyBudget(1, max_keys=2, clock=Clock())
        self.assertTrue(b.take("a"))
        self.assertTrue(b.take("b"))
        self.assertTrue(b.take("c"))   # first stranger goes to "overflow"
        self.assertFalse(b.take("d"))  # overflow already used its 1
        self.assertEqual(len(b._counts), 3)

    def test_counted_routes(self):
        self.assertTrue(counted("GET", "/api/forecaster/2"))
        self.assertFalse(counted("POST", "/api/forecaster/2"))
        # Paths the site's Vercel edge proxy serves are not counted.
        self.assertFalse(counted("GET", "/api/predictions/recent"))
        self.assertFalse(counted("GET", "/api/leaderboard"))
        self.assertFalse(counted("GET", "/api/admin/stats"))
        self.assertFalse(counted("GET", "/api/auth/me"))
        self.assertFalse(counted("GET", "/api/health"))
        self.assertFalse(counted("GET", "/sitemap.xml"))


class TestMiddleware(unittest.TestCase):
    def test_watch_by_default_and_zero_is_off(self):
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "", "API_HOURLY_BUDGET_MODE": ""}):
            mw = ReadBudgetMiddleware(_ok_app)
        self.assertEqual((mw.budget.per_hour, mw.mode), (1200, "watch"))
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "0", "API_HOURLY_DATA_MB": "0"}):
            mw = ReadBudgetMiddleware(_ok_app)
        self.assertIsNone(mw.budget)
        for _ in range(5):
            self.assertEqual(_run(mw, _scope())[0]["status"], 200)

    def test_429_with_retry_after_when_over(self):
        mw = ReadBudgetMiddleware(_ok_app, budget=HourlyBudget(2, clock=Clock()), mode="enforce")
        h = {"x-forwarded-for": "203.0.113.7"}
        statuses = [_run(mw, _scope(headers=h))[0]["status"] for _ in range(3)]
        self.assertEqual(statuses, [200, 200, 429])
        start = _run(mw, _scope(headers=h))[0]
        self.assertIn((b"retry-after", b"3600"), start["headers"])
        # A different visitor still gets through.
        self.assertEqual(_run(mw, _scope(headers={"x-forwarded-for": "203.0.113.8"}))[0]["status"], 200)

    def test_site_render_refreshes_not_counted(self):
        mw = ReadBudgetMiddleware(_ok_app, budget=HourlyBudget(1, clock=Clock()), mode="enforce")
        with patch.dict(os.environ, {"SITE_SERVER_KEY": "k"}):
            h = {"x-eidolum-site-key": "k", "x-forwarded-for": "198.51.100.1"}
            statuses = [_run(mw, _scope(headers=h))[0]["status"] for _ in range(3)]
        self.assertEqual(statuses, [200, 200, 200])


class TestAddressSource(unittest.TestCase):
    def _key(self, headers, source):
        env = {"RATE_LIMIT_IP_SOURCE": source} if source else {}
        with patch.dict(os.environ, env, clear=False):
            if not source:
                os.environ.pop("RATE_LIMIT_IP_SOURCE", None)
            return rate_limit.client_ip_key(Request(_scope(headers=headers)))

    def test_default_unchanged_leftmost(self):
        h = {"x-forwarded-for": "1.2.3.4, 203.0.113.9"}
        self.assertEqual(self._key(h, None), "1.2.3.4")
        self.assertEqual(self._key(h, "nonsense"), "1.2.3.4")

    def test_rightmost_ignores_caller_supplied_entry(self):
        h = {"x-forwarded-for": "1.2.3.4, 203.0.113.9"}
        self.assertEqual(self._key(h, "xff-last"), "203.0.113.9")

    def test_x_real_ip_with_fallback(self):
        self.assertEqual(self._key({"x-real-ip": "203.0.113.5", "x-forwarded-for": "9.9.9.9"}, "x-real-ip"),
                         "203.0.113.5")
        # Missing or junk X-Real-IP falls back to the rightmost entry.
        self.assertEqual(self._key({"x-real-ip": "junk", "x-forwarded-for": "9.9.9.9, 203.0.113.6"}, "x-real-ip"),
                         "203.0.113.6")

    def test_candidates(self):
        c = rate_limit.address_candidates(Request(_scope(headers={"x-forwarded-for": "a, b", "x-real-ip": "c"})))
        self.assertEqual(c, {"xff-first": "a", "xff-last": "b", "x-real-ip": "c", "xff_entries": 2})


class TestListDepth(unittest.TestCase):
    def test_default_and_off(self):
        with patch.dict(os.environ, {"PUBLIC_LIST_MAX_ROWS": ""}):
            self.assertEqual(list_max_rows(), 1000)
        with patch.dict(os.environ, {"PUBLIC_LIST_MAX_ROWS": "0"}):
            self.assertEqual(list_max_rows(), 0)
        with patch.dict(os.environ, {"PUBLIC_LIST_MAX_ROWS": "x"}):
            self.assertEqual(list_max_rows(), 1000)

    def test_page_within_depth(self):
        self.assertTrue(page_within_depth(50, 20, 1000))   # rows 981-1000
        self.assertFalse(page_within_depth(51, 20, 1000))
        self.assertTrue(page_within_depth(9999, 50, 0))


if __name__ == "__main__":
    unittest.main()


class TestFeedsUseFullVisibilityRule(unittest.TestCase):
    """/predictions/recent and /today apply the one site-wide rule, not a
    partial set of hide flags (until 2026-12-25 they skipped duplicates,
    no-claim, no-gradeable-claim, ambiguous symbols, holding disclosures and
    insider/congress rows)."""

    def _filters_used(self, fn, **kwargs):
        from unittest.mock import MagicMock
        q = MagicMock()
        q.filter.return_value = q
        q.order_by.return_value = q
        q.offset.return_value = q
        q.limit.return_value = q
        q.all.return_value = []
        q.count.return_value = 0
        db = MagicMock()
        db.query.return_value = q
        target = getattr(fn, "__wrapped__", fn)
        target(request=MagicMock(), db=db, **kwargs)
        return " ".join(str(c.args[0]) for c in q.filter.call_args_list if c.args)

    def test_recent_and_today(self):
        from routers import predictions as pr
        from services.prediction_visibility import visible_where_sql
        expected = visible_where_sql("predictions")
        recent = self._filters_used(pr.get_recent_predictions, page=1, per_page=20, ticker=None, direction=None)
        today = self._filters_used(pr.get_today_predictions)
        self.assertIn(expected, recent)
        self.assertIn(expected, today)


class TestWatchModeAndCheckPage(unittest.TestCase):
    """Watch mode counts but never refuses; the admin page sees the counts."""

    def _mw(self, per_hour, mode):
        return ReadBudgetMiddleware(_ok_app, budget=HourlyBudget(per_hour, clock=Clock()), mode=mode,
                                    saver=lambda pieces: None)

    def test_watch_never_refuses(self):
        mw = self._mw(2, "watch")
        h = {"x-forwarded-for": "203.0.113.5"}
        codes = [_run(mw, _scope(headers=h))[0]["status"] for _ in range(5)]
        self.assertEqual(codes, [200] * 5)
        self.assertEqual(mw.budget.over_budget(), 1)

    def test_modes(self):
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "3", "API_HOURLY_BUDGET_MODE": "enforce"}):
            self.assertEqual(ReadBudgetMiddleware(_ok_app).mode, "enforce")
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "3", "API_HOURLY_BUDGET_MODE": "nonsense"}):
            self.assertEqual(ReadBudgetMiddleware(_ok_app).mode, "watch")
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "0", "API_HOURLY_DATA_MB": "0",
                                     "API_HOURLY_BUDGET_MODE": "enforce"}):
            self.assertEqual(ReadBudgetMiddleware(_ok_app).mode, "off")

    def test_busiest_masked(self):
        from middleware.read_budget import mask_address
        b = HourlyBudget(100, clock=Clock())
        for _ in range(3):
            b.take("203.0.113.5")
        b.take("2001:db8:1:2::9")
        top = b.busiest(5)
        self.assertEqual(top[0], {"who": "203.0.113.x", "requests": 3})
        self.assertEqual(top[1]["who"], "2001:0db8:0001:…")
        self.assertEqual(mask_address("overflow"), "overflow")
        self.assertEqual(mask_address("site-render:3"), "other")

    def test_check_page_reports_budget(self):
        from middleware import read_budget
        from routers import client_address
        mw = self._mw(10, "watch")
        _run(mw, _scope(headers={"x-forwarded-for": "203.0.113.5"}))
        req = Request(_scope(path="/api/admin/client-address", headers={"x-forwarded-for": "203.0.113.5"}))
        with patch.object(client_address, "_is_admin_request", return_value=True):
            out = client_address.client_address(req, db=None)
        self.assertIs(read_budget.current_budget, mw.budget)
        self.assertEqual(out["budget"]["mode"], "watch")
        self.assertEqual(out["budget"]["per_hour"], 10)
        self.assertEqual(out["budget"]["busiest_this_hour"], [{"who": "203.0.113.x", "requests": 1}])


class TestDayHistory(unittest.TestCase):
    def test_hours_kept_newest_first_and_capped(self):
        clock = Clock(7200.0)
        b = HourlyBudget(3, clock=clock)
        for hour in range(30):
            for _ in range(hour % 5):
                b.take("203.0.113.5")
            b.take("198.51.100.1")
            clock.t += 3600
        b.take("198.51.100.1")
        rows = b.history()
        self.assertEqual(len(rows), 25)          # 24 finished + current
        self.assertTrue(rows[0].get("current"))
        self.assertEqual(rows[1]["hour_start"], rows[0]["hour_start"] - 3600)
        last = rows[1]                           # hour 29: 4 + 1 requests
        self.assertEqual((last["visitors"], last["busiest"], last["busiest_who"], last["over"]),
                         (2, 4, "203.0.113.x", 1))


def _mem_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from models import Config
    engine = create_engine("sqlite://")
    Config.__table__.create(engine)
    return sessionmaker(bind=engine)()


class TestDeepAndBots(unittest.TestCase):
    def test_deep_reads(self):
        from middleware.read_budget import is_deep
        self.assertTrue(is_deep("/api/forecaster/12", b"page=2&limit=25"))
        self.assertTrue(is_deep("/api/forecaster/by-slug/dan-ives", b"page=3"))
        self.assertFalse(is_deep("/api/forecaster/12", b"limit=100"))
        self.assertFalse(is_deep("/api/forecaster/12/sectors", b"page=5"))
        self.assertTrue(is_deep("/api/analysts/JP%20Morgan/predictions", b"offset=200"))
        self.assertFalse(is_deep("/api/analysts/JP%20Morgan/predictions", b"offset=0"))
        self.assertTrue(is_deep("/api/predictions/recent", b"page=2"))
        self.assertFalse(is_deep("/api/predictions/recent", b"page=abc"))
        self.assertFalse(is_deep("/api/leaderboard", b"page=9"))

    def test_bot_names(self):
        from middleware.read_budget import bot_name
        gb = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
        self.assertEqual(bot_name(gb), "googlebot")
        self.assertEqual(bot_name("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; GPTBot/1.2)"), "gptbot")
        self.assertIsNone(bot_name("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"))
        self.assertIsNone(bot_name(""))

    def test_hour_line_counts(self):
        b = HourlyBudget(100, clock=Clock())
        b.take("203.0.113.5", deep=True)
        b.take("203.0.113.5")
        b.take("66.249.66.1", bot="googlebot")
        line = b.history()[0]
        self.assertEqual((line["requests"], line["deep"], line["bots"]), (3, 1, 1))
        self.assertEqual(b.busiest(5)[1], {"who": "66.249.66.x", "requests": 1, "bot": "googlebot"})

    def test_middleware_counts_deep_and_bot(self):
        saved = []
        mw = ReadBudgetMiddleware(_ok_app, budget=HourlyBudget(100, clock=Clock()), mode="watch",
                                  saver=saved.extend)
        scope = _scope(path="/api/forecaster/7", headers={"x-forwarded-for": "203.0.113.5",
                                                          "user-agent": "bingbot/2.0"})
        scope["query_string"] = b"page=4"
        _run(mw, scope)
        line = mw.budget.history()[0]
        self.assertEqual((line["deep"], line["bots"]), (1, 1))


class TestSavedHours(unittest.TestCase):
    """The day table survives a restart: lines are saved and joined."""

    def test_lines_due_every_ten_minutes_and_at_hour_end(self):
        clock = Clock(7200.0)
        b = HourlyBudget(100, clock=clock)
        b.take("203.0.113.5")
        self.assertEqual(b.pop_due(), [])            # nothing before 10 minutes
        clock.t += 601
        b.take("203.0.113.5")
        due = b.pop_due()
        self.assertEqual(len(due), 1)
        self.assertEqual((due[0]["hour_start"], due[0]["requests"], due[0]["proc"]), (7200, 2, 7200))
        clock.t = 7200 + 3600 + 5                     # next hour
        b.take("198.51.100.1")
        due = b.pop_due()
        self.assertEqual([d["hour_start"] for d in due], [7200])
        self.assertEqual(due[0]["requests"], 2)

    def test_restart_keeps_the_day(self):
        db = _mem_db()
        from services import read_budget_store as store
        h = 1_800_000_000 - (1_800_000_000 % 3600)
        # Process A: two hours, the second cut by a restart.
        store.save_pieces(db, [
            {"hour_start": h - 3600, "proc": 1, "visitors": 5, "requests": 50, "busiest": 30,
             "busiest_who": "203.0.113.x", "over": 0, "deep": 4, "bots": 2},
            {"hour_start": h, "proc": 1, "visitors": 3, "requests": 20, "busiest": 10,
             "busiest_who": "198.51.100.x", "over": 0, "deep": 0, "bots": 0},
        ], now=h + 100)
        # A saves its line for hour h again later (replaces, does not add).
        store.save_pieces(db, [{"hour_start": h, "proc": 1, "visitors": 4, "requests": 25,
                                "busiest": 12, "busiest_who": "198.51.100.x", "over": 0}], now=h + 700)
        # Process B starts in hour h.
        live = [{"hour_start": h, "proc": 2, "visitors": 2, "requests": 900, "busiest": 800,
                 "busiest_who": "192.0.2.x", "busiest_bot": "googlebot", "over": 0, "current": True}]
        rows = store.merged_hours(store.saved_pieces(db), live, now=h + 1200)
        self.assertEqual([r["hour_start"] for r in rows], [h, h - 3600])
        now_row = rows[0]
        self.assertEqual((now_row["visitors"], now_row["requests"], now_row["busiest"],
                          now_row["busiest_who"], now_row["busiest_bot"], now_row["parts"]),
                         (6, 925, 800, "192.0.2.x", "googlebot", 2))
        self.assertTrue(now_row.get("current"))
        self.assertEqual((rows[1]["deep"], rows[1]["bots"], rows[1]["parts"]), (4, 2, 1))

    def test_old_lines_dropped_and_bad_value_ignored(self):
        db = _mem_db()
        from models import Config
        from services import read_budget_store as store
        db.add(Config(key=store.KEY, value="not json"))
        db.commit()
        self.assertEqual(store.saved_pieces(db), [])
        now = 1_800_000_000
        store.save_pieces(db, [{"hour_start": now - 50 * 3600, "proc": 1, "requests": 1},
                               {"hour_start": now - 3600, "proc": 1, "requests": 1}], now=now)
        self.assertEqual([r["hour_start"] for r in store.saved_pieces(db)], [now - 3600])

    def test_saved_line_holds_no_full_address(self):
        b = HourlyBudget(100, clock=Clock())
        b.take("203.0.113.57")
        b.take("203.0.113.57", bot="googlebot")
        text = repr(b.piece(b.history()[0]))
        self.assertNotIn("203.0.113.57", text)
        self.assertIn("203.0.113.x", text)

    def test_worker_saves_nothing(self):
        b = HourlyBudget(100, clock=Clock())
        b._due.append(b.piece(b._summary()))     # an hour with no requests
        self.assertEqual(b.pop_due(), [])

    def test_check_page_joins_saved_hours(self):
        from middleware import read_budget
        from routers import client_address
        from services import read_budget_store as store
        db = _mem_db()
        clock = Clock(1_800_000_000.0)
        mw = ReadBudgetMiddleware(_ok_app, budget=HourlyBudget(10, clock=clock), mode="watch",
                                  saver=lambda p: None)
        h = int(clock.t - clock.t % 3600)
        store.save_pieces(db, [{"hour_start": h - 7200, "proc": 1, "visitors": 9, "requests": 99,
                                "busiest": 70, "busiest_who": "203.0.113.x", "over": 1}], now=clock.t)
        _run(mw, _scope(headers={"x-forwarded-for": "198.51.100.4"}))
        req = Request(_scope(path="/api/admin/client-address"))
        with patch.object(client_address, "_is_admin_request", return_value=True):
            out = client_address.client_address(req, db=db)
        hours = out["budget"]["hours"]
        self.assertIs(read_budget.current_budget, mw.budget)
        self.assertEqual([r["hour_start"] for r in hours], [h, h - 7200])
        self.assertTrue(hours[0]["current"])
        self.assertEqual(hours[1]["over"], 1)
        self.assertTrue(out["budget"]["hours_saved"])

    def test_background_save_never_raises(self):
        from services import read_budget_store as store
        with patch("database.BgSessionLocal", side_effect=RuntimeError("no db")):
            store.save_pieces_safely([{"hour_start": 0, "proc": 1, "requests": 1}])


class TestProfileDepthCap(unittest.TestCase):
    def test_clip(self):
        from utils.list_depth import clip_to_depth, profile_max_rows
        self.assertEqual(clip_to_depth(0, 100, 0), 100)
        self.assertEqual(clip_to_depth(950, 100, 1000), 50)
        self.assertEqual(clip_to_depth(1000, 25, 1000), 0)
        with patch.dict(os.environ, {"PUBLIC_PROFILE_MAX_ROWS": ""}):
            self.assertEqual(profile_max_rows(), 0)      # off by default
        with patch.dict(os.environ, {"PUBLIC_PROFILE_MAX_ROWS": "1000"}):
            self.assertEqual(profile_max_rows(), 1000)
        with patch.dict(os.environ, {"PUBLIC_PROFILE_MAX_ROWS": "x"}):
            self.assertEqual(profile_max_rows(), 0)

    def test_profile_page_past_cap_is_empty_without_a_query(self):
        from routers.forecasters import _get_preds

        class NoDb:
            def execute(self, *a, **k):
                raise AssertionError("no query past the cap")

        with patch.dict(os.environ, {"PUBLIC_PROFILE_MAX_ROWS": "1000"}):
            self.assertEqual(_get_preds(5, 41, 25, None, None, NoDb()), [])
            self.assertEqual(_get_preds(5, 11, 100, None, None, NoDb()), [])


class TestEdgePathsAndDataMeter(unittest.TestCase):
    """Round 3: the site's Vercel edge calls are never counted; a call data
    meter limits how many megabytes of call rows one address takes an hour."""

    def test_edge_list_matches_the_proxy_allowlist(self):
        import re
        from middleware.read_budget import EDGE_PATHS
        js = open(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "api", "edge.js")).read()
        block = js[js.index("const ALLOWLIST = ["):]
        block = block[:block.index("];")]
        proxy = [m.replace("\\/", "/") for m in re.findall(r"/\^(.+?)\$/", block)]
        self.assertEqual(sorted(proxy), sorted(EDGE_PATHS))

    def test_edge_paths_never_counted_or_refused(self):
        from middleware.read_budget import is_edge_path
        mw = ReadBudgetMiddleware(_ok_app, budget=HourlyBudget(1, clock=Clock()), mode="enforce",
                                  saver=lambda p: None)
        h = {"x-forwarded-for": "76.76.21.21"}  # one shared address, like Vercel's
        for path in ("/api/leaderboard", "/api/homepage-data", "/api/firm/goldman-sachs",
                     "/api/predictions/recent", "/api/asset/NVDA/consensus"):
            self.assertTrue(is_edge_path(path), path)
            self.assertEqual([_run(mw, _scope(path, headers=h))[0]["status"] for _ in range(3)], [200] * 3)
        self.assertFalse(is_edge_path("/api/forecaster/2"))
        self.assertFalse(is_edge_path("/api/analysts/JP%20Morgan/predictions"))

    def test_data_routes(self):
        from middleware.read_budget import is_data_path
        for p in ("/api/forecaster/2", "/api/forecaster/by-slug/jp-morgan",
                  "/api/analysts/JP Morgan/predictions", "/api/predictions/detail/143066",
                  "/api/predictions/5/evidence", "/api/forecasters/9/disclosures",
                  "/api/forecaster/2/on-ticker/NVDA", "/api/user-predictions/4"):
            self.assertTrue(is_data_path(p), p)
        for p in ("/api/forecaster/2/sectors", "/api/forecaster/2/track-record", "/api/leaderboard",
                  "/api/analysts", "/api/tickers/NVDA/price"):
            self.assertFalse(is_data_path(p), p)

    @staticmethod
    def _big_app(size):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"x" * (size // 2), "more_body": True})
            await send({"type": "http.response.body", "body": b"x" * (size - size // 2)})
        return app

    def _mw(self, data_mode, mb=1, per_hour=1000):
        b = HourlyBudget(per_hour, clock=Clock(), data_per_hour=mb * 1_000_000)
        return ReadBudgetMiddleware(self._big_app(400_000), budget=b, mode="enforce",
                                    saver=lambda p: None, data_mode_override=data_mode)

    def test_enforce_refuses_call_data_only(self):
        mw = self._mw("enforce")
        h = {"x-forwarded-for": "203.0.113.9"}
        codes = [_run(mw, _scope("/api/forecaster/2", headers=h))[0]["status"] for _ in range(5)]
        # 400 KB each: after 3 answers (1.2 MB) the next one is refused.
        self.assertEqual(codes, [200, 200, 200, 429, 429])
        refused = _run(mw, _scope("/api/analysts/X/predictions", headers=h))
        self.assertEqual(refused[0]["status"], 429)
        self.assertIn(b"read a lot of calls", refused[1]["body"])
        # Other pages still work for the same visitor, and other visitors are fine.
        self.assertEqual(_run(mw, _scope("/api/forecaster/2/sectors", headers=h))[0]["status"], 200)
        other = {"x-forwarded-for": "203.0.113.10"}
        self.assertEqual(_run(mw, _scope("/api/forecaster/2", headers=other))[0]["status"], 200)
        top = mw.budget.busiest_data(5)
        self.assertEqual(top[0]["who"], "203.0.113.x")
        self.assertEqual(top[0]["data_mb"], 1.2)

    def test_watch_counts_but_never_refuses_and_hour_resets(self):
        mw = self._mw("watch")
        h = {"x-forwarded-for": "203.0.113.9"}
        codes = [_run(mw, _scope("/api/forecaster/2", headers=h))[0]["status"] for _ in range(5)]
        self.assertEqual(codes, [200] * 5)
        line = mw.budget.history()[0]
        self.assertEqual((line["data_mb"], line["busiest_data_mb"], line["data_over"]), (2.0, 2.0, 1))
        self.assertEqual(line["busiest_data_who"], "203.0.113.x")
        mw.budget.clock.t += 3600
        self.assertFalse(mw.budget.data_over("203.0.113.9"))
        self.assertEqual(mw.budget.history()[1]["data_mb"], 2.0)  # finished hour kept

    def test_defaults_and_settings(self):
        with patch.dict(os.environ, {"API_HOURLY_DATA_MB": "", "API_DATA_BUDGET_MODE": ""}):
            mw = ReadBudgetMiddleware(_ok_app, saver=lambda p: None)
        self.assertEqual((mw.budget.data_per_hour, mw.data_mode), (30_000_000, "watch"))
        with patch.dict(os.environ, {"API_HOURLY_DATA_MB": "12", "API_DATA_BUDGET_MODE": "enforce"}):
            mw = ReadBudgetMiddleware(_ok_app, saver=lambda p: None)
        self.assertEqual((mw.budget.data_per_hour, mw.data_mode), (12_000_000, "enforce"))
        with patch.dict(os.environ, {"API_HOURLY_DATA_MB": "0", "API_DATA_BUDGET_MODE": "enforce"}):
            mw = ReadBudgetMiddleware(_ok_app, saver=lambda p: None)
        self.assertEqual(mw.data_mode, "off")
        # Request budget off, data meter on: requests are counted but never refused.
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "0", "API_HOURLY_DATA_MB": "5",
                                     "API_HOURLY_BUDGET_MODE": "enforce"}):
            mw = ReadBudgetMiddleware(_ok_app, saver=lambda p: None)
        self.assertEqual([_run(mw, _scope())[0]["status"] for _ in range(3)], [200] * 3)

    def test_site_render_not_metered(self):
        mw = self._mw("enforce")
        with patch.dict(os.environ, {"SITE_SERVER_KEY": "k"}):
            h = {"x-eidolum-site-key": "k", "x-forwarded-for": "198.51.100.1"}
            codes = [_run(mw, _scope("/api/forecaster/2", headers=h))[0]["status"] for _ in range(5)]
        self.assertEqual(codes, [200] * 5)

    def test_saved_hours_add_data(self):
        from services.read_budget_store import merged_hours
        h = 7200
        pieces = [
            {"hour_start": h, "proc": 1, "visitors": 2, "requests": 9, "data_mb": 3.5,
             "busiest_data_mb": 3.0, "busiest_data_who": "1.2.3.x", "data_over": 0},
            {"hour_start": h, "proc": 2, "visitors": 1, "requests": 4, "data_mb": 31.0,
             "busiest_data_mb": 31.0, "busiest_data_who": "5.6.7.x", "data_over": 1},
        ]
        line = merged_hours(pieces, [], now=h + 10)[0]
        self.assertEqual((line["data_mb"], line["busiest_data_mb"], line["busiest_data_who"], line["data_over"]),
                         (34.5, 31.0, "5.6.7.x", 1))

    def test_check_page_reports_data_budget(self):
        from routers import client_address
        mw = self._mw("watch")
        _run(mw, _scope("/api/forecaster/2", headers={"x-forwarded-for": "203.0.113.5"}))
        req = Request(_scope(path="/api/admin/client-address", headers={"x-forwarded-for": "203.0.113.5"}))
        with patch.object(client_address, "_is_admin_request", return_value=True):
            out = client_address.client_address(req, db=None)
        self.assertEqual(out["data_budget"]["mode"], "watch")
        self.assertEqual(out["data_budget"]["mb_per_hour"], 1)
        self.assertEqual(out["data_budget"]["busiest_this_hour"][0]["data_mb"], 0.4)
        self.assertFalse(out["budget"]["edge_paths_counted"])


class TestExpertPageSharedLimit(unittest.TestCase):
    def test_both_expert_routes_share_one_allowance(self):
        import ast
        src = open(os.path.join(os.path.dirname(__file__), "..", "routers", "forecasters.py")).read()
        tree = ast.parse(src)
        found = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in ("get_forecaster", "get_forecaster_by_slug"):
                for d in node.decorator_list:
                    if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "shared_limit":
                        found[node.name] = [k.value.value for k in d.keywords if k.arg == "scope"]
        self.assertEqual(found, {"get_forecaster": ["expert-page"], "get_forecaster_by_slug": ["expert-page"]})


class TestFirmListLowLimit(unittest.TestCase):
    def test_firm_list_route_is_10_per_minute(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "routers", "analysts.py")).read()
        i = src.index('@router.get("/analysts/{name}/predictions")')
        self.assertIn('@limiter.limit("10/minute")', src[i:i + 300])


class TestCallsMeter(unittest.TestCase):
    """Forecasts per visitor per hour and per day; the day count survives restarts."""

    def test_count_calls(self):
        from middleware.calls_meter import count_calls
        import json as _j
        self.assertEqual(count_calls(_j.dumps({"id": 2, "predictions": [{}] * 25}).encode()), 25)
        self.assertEqual(count_calls(_j.dumps({"total": 9, "predictions": [{}] * 50}).encode()), 50)
        self.assertEqual(count_calls(_j.dumps([{}, {}, {}]).encode()), 3)
        self.assertEqual(count_calls(_j.dumps({"id": 7, "ticker": "KLAC", "outcome": "hit"}).encode()), 1)
        self.assertEqual(count_calls(b"not json"), 0)
        self.assertEqual(count_calls(b""), 0)

    @staticmethod
    def _rows_app(n):
        import json as _j
        body = _j.dumps({"id": 1, "predictions": [{"id": i} for i in range(n)]}).encode()

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": body[:10], "more_body": True})
            await send({"type": "http.response.body", "body": body[10:]})
        return app

    def _mw(self, mode, per_hour=100, per_day=0, clock=None, loader=None, app=None):
        from middleware.calls_meter import CallsMeter
        clock = clock or Clock()
        meter = CallsMeter(per_hour, per_day, clock=clock, loader=loader)
        b = HourlyBudget(10_000, clock=clock)
        return ReadBudgetMiddleware(app or self._rows_app(25), budget=b, mode="enforce", saver=lambda p: None,
                                    calls=meter, calls_mode_override=mode, day_saver=lambda p: None)

    def test_hourly_enforce_on_call_routes_only(self):
        mw = self._mw("enforce", per_hour=100)
        h = {"x-forwarded-for": "203.0.113.20"}
        codes = [_run(mw, _scope("/api/forecaster/2", headers=h))[0]["status"] for _ in range(6)]
        # 25 per answer: after 5 answers (125 > 100) the next is refused.
        self.assertEqual(codes, [200, 200, 200, 200, 200, 429])
        self.assertEqual(_run(mw, _scope("/api/forecaster/2/sectors", headers=h))[0]["status"], 200)
        self.assertEqual(_run(mw, _scope("/api/forecaster/2", headers={"x-forwarded-for": "203.0.113.21"}))[0]["status"], 200)
        top = mw.calls.busiest(lambda k: k, 1)[0]
        self.assertEqual((top["calls_hour"], top["calls_today"]), (125, 125))

    def test_watch_never_refuses_and_hour_line_has_calls(self):
        mw = self._mw("watch", per_hour=50)
        h = {"x-forwarded-for": "203.0.113.20"}
        self.assertEqual([_run(mw, _scope("/api/forecaster/2", headers=h))[0]["status"] for _ in range(4)], [200] * 4)
        line = mw.budget.history()[0]
        self.assertEqual((line["calls"], line["busiest_calls"], line["calls_over"]), (100, 100, 1))
        mw.budget.clock.t += 3600
        _run(mw, _scope("/api/tickers/NVDA/price", headers=h))  # turns the hour
        finished = mw.budget.history()[1]
        self.assertEqual(finished["calls"], 100)  # the finished hour keeps its count

    def test_daily_limit_and_restart_baseline(self):
        from middleware.calls_meter import CallsMeter, hash_key
        clock = Clock(t=86400 * 3 + 7200)
        day = 86400 * 3
        saved = [{"day": day, "proc": 1, "top": {hash_key("203.0.113.30"): 180}},
                 {"day": day - 86400, "proc": 1, "top": {hash_key("203.0.113.30"): 9999}}]
        mw = self._mw("enforce", per_hour=0, per_day=200, clock=clock, loader=lambda: saved)
        h = {"x-forwarded-for": "203.0.113.30"}
        # 180 saved by an earlier process today + 25 = 205 > 200: the next ask is refused.
        codes = [_run(mw, _scope("/api/forecaster/2", headers=h))[0]["status"] for _ in range(2)]
        self.assertEqual(codes, [200, 429])
        refused = _run(mw, _scope("/api/forecaster/2", headers=h))
        self.assertIn(b"today", refused[1]["body"])
        # A new day starts clean.
        clock.t += 86400
        self.assertEqual(_run(mw, _scope("/api/forecaster/2", headers=h))[0]["status"], 200)

    def test_day_piece_saves_hashed_heavy_visitors_only(self):
        from middleware.calls_meter import CallsMeter, hash_key, SAVE_MIN
        clock = Clock()
        m = CallsMeter(0, 1000, clock=clock)
        m.add("203.0.113.40", SAVE_MIN)
        m.add("203.0.113.41", 5)
        piece = m.day_piece()
        self.assertEqual(piece["top"], {hash_key("203.0.113.40"): SAVE_MIN})
        self.assertNotIn("203.0.113.40", json.dumps(piece))
        clock.t += 600
        m.add("203.0.113.40", 1)
        self.assertEqual(len(m.pop_due()), 1)  # saved every 10 minutes

    def test_store_keeps_two_days(self):
        from services.read_budget_store import save_day_pieces, DAY_KEY
        db = _mem_db()
        now = 86400 * 10 + 100
        save_day_pieces(db, [{"day": 86400 * 7, "proc": 1, "top": {"a": 300}}], now=now)
        save_day_pieces(db, [{"day": 86400 * 10, "proc": 2, "top": {"b": 250}}], now=now)
        save_day_pieces(db, [{"day": 86400 * 10, "proc": 2, "top": {"b": 400}}], now=now)
        from models import Config
        rows = json.loads(db.query(Config).filter(Config.key == DAY_KEY).first().value)
        self.assertEqual(rows, [{"day": 86400 * 10, "proc": 2, "top": {"b": 400}}])

    def test_env_defaults(self):
        with patch.dict(os.environ, {"API_HOURLY_CALLS": "", "API_DAILY_CALLS": "", "API_CALLS_BUDGET_MODE": ""}):
            mw = ReadBudgetMiddleware(_ok_app)
        self.assertEqual((mw.calls.per_hour, mw.calls.per_day, mw.calls_mode), (3000, 10000, "watch"))
        with patch.dict(os.environ, {"API_HOURLY_CALLS": "0", "API_DAILY_CALLS": "0"}):
            mw = ReadBudgetMiddleware(_ok_app)
        self.assertIsNone(mw.calls)


class TestEdgePathSwitch(unittest.TestCase):
    """API_COUNT_EDGE_PATHS: edge paths stay uncounted until the edge proxy sends the site key."""

    def test_counted_switch(self):
        from middleware.read_budget import counted, is_data_path
        self.assertFalse(counted("GET", "/api/asset/NVDA/consensus"))
        self.assertTrue(counted("GET", "/api/asset/NVDA/consensus", True))
        self.assertFalse(is_data_path("/api/asset/NVDA/consensus"))
        self.assertTrue(is_data_path("/api/asset/NVDA/consensus", True))
        self.assertTrue(is_data_path("/api/ticker/NVDA/detail"))
        self.assertTrue(is_data_path("/api/analysts/JP%20Morgan"))

    def test_env_default_off(self):
        from middleware.read_budget import count_edge_paths
        with patch.dict(os.environ, {"API_COUNT_EDGE_PATHS": ""}):
            self.assertFalse(count_edge_paths())
            self.assertFalse(ReadBudgetMiddleware(_ok_app).count_edge)
        with patch.dict(os.environ, {"API_COUNT_EDGE_PATHS": "on"}):
            self.assertTrue(ReadBudgetMiddleware(_ok_app).count_edge)

    @staticmethod
    def _stock_app():
        import json as _j
        body = _j.dumps({"ticker": "NVDA", "recent_predictions": [{"id": i} for i in range(20)],
                         "pending_predictions": [{"id": i} for i in range(50)],
                         "top_accurate_forecasters": [{"id": 1}]}).encode()

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": body})
        return app

    def test_stock_page_metered_only_when_switched_on(self):
        from middleware.calls_meter import CallsMeter
        h = {"x-forwarded-for": "203.0.113.50"}
        for on, expect in ((False, None), (True, 70)):
            clock = Clock()
            meter = CallsMeter(100, 0, clock=clock)
            mw = ReadBudgetMiddleware(self._stock_app(), budget=HourlyBudget(10_000, clock=clock), mode="enforce",
                                      saver=lambda p: None, calls=meter, calls_mode_override="enforce",
                                      day_saver=lambda p: None, count_edge=on)
            codes = [_run(mw, _scope("/api/asset/NVDA/consensus", headers=h))[0]["status"] for _ in range(3)]
            top = meter.busiest(lambda k: k, 1)
            if expect is None:
                self.assertEqual((codes, top), ([200] * 3, []))
            else:
                # 70 per answer: 140 > 100 after two, the third is refused.
                self.assertEqual(codes, [200, 200, 429])
                self.assertEqual(top[0]["calls_hour"], 140)

    def test_count_calls_stock_keys(self):
        from middleware.calls_meter import count_calls
        import json as _j
        body = _j.dumps({"pending_predictions": [{}] * 3, "recent_evaluated": [{}] * 4, "bulls": [{}] * 9}).encode()
        self.assertEqual(count_calls(body), 7)

    def test_edge_proxy_with_key_counts_the_visitor(self):
        from middleware.calls_meter import CallsMeter
        clock = Clock()
        meter = CallsMeter(100, 0, clock=clock)
        mw = ReadBudgetMiddleware(self._stock_app(), budget=HourlyBudget(10_000, clock=clock), mode="enforce",
                                  saver=lambda p: None, calls=meter, calls_mode_override="watch",
                                  day_saver=lambda p: None, count_edge=True)
        edge = {"x-forwarded-for": "76.76.21.1", "x-eidolum-site-key": "k-test",
                "x-eidolum-visitor-ip": "198.51.100.7"}
        with patch.dict(os.environ, {"SITE_SERVER_KEY": "k-test"}):
            _run(mw, _scope("/api/asset/NVDA/consensus", headers=edge))
        self.assertEqual([b["who"] for b in meter.busiest(lambda k: k, 5)], ["198.51.100.7"])


class TestPluginHostLine(unittest.TestCase):
    """Site-key traffic with no visitor address: one counted line, never refused."""

    def test_counted_never_refused(self):
        from middleware.calls_meter import CallsMeter, SHARED_KEY
        clock = Clock()
        meter = CallsMeter(30, 40, clock=clock)
        mw = ReadBudgetMiddleware(TestCallsMeter._rows_app(25), budget=HourlyBudget(10_000, clock=clock,
                                  data_per_hour=10), mode="enforce", saver=lambda p: None, calls=meter,
                                  calls_mode_override="enforce", data_mode_override="enforce",
                                  day_saver=lambda p: None)
        h = {"x-eidolum-site-key": "k-test", "x-forwarded-for": "76.76.21.1"}
        with patch.dict(os.environ, {"SITE_SERVER_KEY": "k-test"}):
            codes = [_run(mw, _scope(f"/api/forecaster/{i}", headers=h))[0]["status"] for i in range(4)]
        self.assertEqual(codes, [200] * 4)
        from middleware.read_budget import mask_address
        top = meter.busiest(mask_address, 1)[0]
        self.assertEqual((top["who"], top["calls_hour"]), (SHARED_KEY, 100))
        line = mw.budget.history()[0]
        self.assertEqual((line["plugin_calls"], line["calls_over"], line["data_over"]), (100, 0, 0))
