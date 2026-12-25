"""Hourly read budget, list depth cap and the address source switch."""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from starlette.requests import Request  # noqa: E402

import rate_limit  # noqa: E402
from middleware.read_budget import HourlyBudget, ReadBudgetMiddleware, counted  # noqa: E402
from utils.list_depth import list_max_rows, page_within_depth  # noqa: E402


def _scope(path="/api/predictions/recent", method="GET", headers=None):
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
        self.assertTrue(counted("GET", "/api/predictions/recent"))
        self.assertFalse(counted("POST", "/api/predictions/recent"))
        self.assertFalse(counted("GET", "/api/admin/stats"))
        self.assertFalse(counted("GET", "/api/auth/me"))
        self.assertFalse(counted("GET", "/api/health"))
        self.assertFalse(counted("GET", "/sitemap.xml"))


class TestMiddleware(unittest.TestCase):
    def test_watch_by_default_and_zero_is_off(self):
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "", "API_HOURLY_BUDGET_MODE": ""}):
            mw = ReadBudgetMiddleware(_ok_app)
        self.assertEqual((mw.budget.per_hour, mw.mode), (1200, "watch"))
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "0"}):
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
        return ReadBudgetMiddleware(_ok_app, budget=HourlyBudget(per_hour, clock=Clock()), mode=mode)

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
        with patch.dict(os.environ, {"API_HOURLY_BUDGET": "0", "API_HOURLY_BUDGET_MODE": "enforce"}):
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
            out = client_address.client_address(req)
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
