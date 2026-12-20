"""End-to-end tests: a real MCP client talks to the server in-process,
and the server talks to a fake Eidolum API built from tests/fixtures."""

from __future__ import annotations

import json
import pathlib
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from mcp import Client

from eidolum_mcp import server as server_mod
from eidolum_mcp import shape
from eidolum_mcp.client import EidolumClient
from eidolum_mcp.server import build_server

TODAY = date(2026, 12, 9)
NOW = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)

FIX = pathlib.Path(__file__).parent / "fixtures"


def fx(name: str) -> Any:
    return json.loads((FIX / f"{name}.json").read_text())


def _leaderboard_route(request: httpx.Request) -> tuple[int, Any]:
    """Like the API: rows of a board limited to a period say which period."""
    rows, q = fx("leaderboard"), request.url.params
    if "date_from" in q or "date_to" in q:
        for r in rows:
            r["period_from"], r["period_to"] = q.get("date_from"), q.get("date_to")
    return 200, rows


# The test record: calls up to this id are sealed; this one was corrected.
SEALED_THROUGH = 783_783
CORRECTED_ID = 7001
# Still-open fixture calls (decided soon, the open call in a video): their
# check day is after 9 Dec 2026, so a 9 Dec seal came before it.
OPEN_IDS = frozenset({8001, 8002, 8003, 8004, 8005, 504})


def _labels_route(request: httpx.Request) -> tuple[int, Any]:
    """Like GET /api/record/labels: sealed ids get a label and a seal date;
    newer ids are left out (not sealed yet). Ids 781000 and up were sealed on
    13 Dec 2026 before their check day; older ids on 9 Dec 2026, after their
    check day, except the still-open calls in OPEN_IDS (before it)."""
    labels, seals = {}, {}
    for part in request.url.params.get("ids", "").split(",")[:200]:
        if not part.isdigit() or int(part) > SEALED_THROUGH:
            continue
        pid = int(part)
        labels[part] = "corrected" if pid == CORRECTED_ID else "locked"
        late = pid >= 781_000
        seals[part] = {
            "sealed_at": "2026-12-13T05:00:02+00:00" if late else "2026-12-09T11:06:12+00:00",
            "before_check_day": late or pid in OPEN_IDS,
        }
    return 200, {"available": True, "labels": labels, "seals": seals, "verified_at": "2026-12-19T07:01:08Z"}


# Requests the plug-in sends for the proof every answer carries (proof.py):
# seal labels, the sealed record's status, and the source dates.
PROOF_PATHS = ("/api/record/labels", "/api/record/status")


def data_paths(api: "FakeAPI") -> list[str]:
    """The paths a tool read for its data, without the proof requests."""
    return [r.url.path for r in api.requests if r.url.path not in PROOF_PATHS]


class FakeAPI:
    """Routes GET paths to fixtures and records every request."""

    def __init__(self, overrides: dict[str, tuple[int, Any]] | None = None):
        self.requests: list[httpx.Request] = []
        self.routes: dict[str, tuple[int, Any]] = {
            "/api/analysts": (200, fx("search")),
            "/api/leaderboard": _leaderboard_route,
            "/api/forecaster/1106": (200, fx("forecaster")),
            "/api/forecaster/by-slug/nathan-race": (200, fx("forecaster")),
            "/api/forecaster/1106/track-record": (200, fx("track_record")),
            "/api/forecaster/1106/sectors": (200, fx("sectors")),
            "/api/asset/AAPL/consensus": (200, fx("consensus")),
            "/api/homepage-stats": (200, fx("homepage_stats")),
            "/api/activity/scored-summary": (200, fx("scored_summary")),
            "/api/forecaster/1106/on-ticker/WAL": (200, fx("on_ticker")),
            "/api/forecaster/8188": (200, fx("forecaster_8188")),
            "/api/forecaster/1106/activity": (200, fx("activity")),
            "/api/forecasters/compare": (200, fx("compare")),
            "/api/simple/video-check": (200, {"status": "not_tracked", "video_id": "dQw4w9WgXcQ"}),
            "/api/activity/decided-soon": (200, {"window_days": 7, "from": "2026-12-09", "to": "2026-12-16",
                                                 "open_calls_decided": 0, "by_source": {}, "calls": []}),
            "/api/sources/showdown": (200, {"period": "2y", "from": "2024-12-09", "to": "2026-12-09",
                                            "sources": {}}),
            "/api/simple/best-experts-now": (200, fx("best_experts_now")),
            "/api/simple/ticker/AAPL": (200, fx("simple_ticker")),
            "/api/record/labels": _labels_route,
            "/api/record/status": (200, fx("record_status")),
        }
        self.routes.update(overrides or {})

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(request.url.path, (404, {"detail": "Not found"}))
        status, body = route(request) if callable(route) else route
        return httpx.Response(status, json=body)

    def client(self) -> EidolumClient:
        return EidolumClient(
            base_url="https://api.test", transport=httpx.MockTransport(self.handler), retry_pause=0
        )


async def call(
    api: FakeAPI,
    tool: str,
    args: dict[str, Any] | None = None,
    **server_kwargs: Any,
):
    server_kwargs.setdefault("report_usage", False)
    # A fixed clock: two answers built a second apart must still compare equal.
    server_kwargs.setdefault("now", lambda: NOW)
    server = build_server(client_factory=api.client, today=lambda: TODAY, **server_kwargs)
    async with Client(server) as c:
        return await c.call_tool(tool, args or {})


def data(result) -> dict[str, Any]:
    assert not result.is_error, result.content
    return result.structured_content


# ── safety: what must never come out ────────────────────────────────────────

LEAK_MARKERS = (
    "VENDOR TEXT",
    "vendor.example",
    "vendor_feed",
    "vendor_id",
    "111.0",
    "380.0",
)


def assert_no_leaks(out: dict[str, Any]) -> None:
    shape.assert_safe(out)
    text = json.dumps(out)
    for marker in LEAK_MARKERS:
        assert marker not in text, f"leaked {marker!r}"
    for key in (
        "target_price",
        "entry_price",
        "exact_quote",
        "source_url",
        "verified_by",
        "actual_return",
    ):
        assert f'"{key}"' not in text


async def test_lists_read_only_tools():
    server = build_server(client_factory=FakeAPI().client)
    async with Client(server) as c:
        tools = (await c.list_tools()).tools
    names = sorted(t.name for t in tools)
    assert names == [
        "eidolum_check_call",
        "eidolum_compare",
        "eidolum_decided_soon",
        "eidolum_get_forecaster",
        "eidolum_leaderboard",
        "eidolum_overview",
        "eidolum_portfolio_check",
        "eidolum_recently_scored",
        "eidolum_search_forecasters",
        "eidolum_source_showdown",
        "eidolum_ticker_calls",
        "eidolum_top_calls_now",
        "eidolum_verify_call",
        "eidolum_video_check",
        "eidolum_watchlist",
    ]
    for t in tools:
        assert t.annotations.read_only_hint is True
        assert t.annotations.destructive_hint is False


async def test_only_get_requests_are_sent():
    api = FakeAPI()
    for tool, args in [
        ("eidolum_search_forecasters", {"query": "miller"}),
        ("eidolum_get_forecaster", {"forecaster": "1106"}),
        ("eidolum_leaderboard", {}),
        ("eidolum_ticker_calls", {"ticker": "aapl"}),
        ("eidolum_overview", {}),
        ("eidolum_recently_scored", {}),
        ("eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"}),
        ("eidolum_video_check", {"url": "https://youtu.be/dQw4w9WgXcQ"}),
        ("eidolum_decided_soon", {"ticker": "nvda"}),
        ("eidolum_source_showdown", {"sector": "tech"}),
    ]:
        data(await call(api, tool, args))
    assert api.requests and all(r.method == "GET" for r in api.requests)
    assert all(
        "authorization" not in r.headers and "cookie" not in r.headers
        for r in api.requests
    )


# ── anonymous usage ping ────────────────────────────────────────────────────


def _pings(api: FakeAPI) -> list[dict[str, Any]]:
    return [
        json.loads(r.content)
        for r in api.requests
        if r.method == "POST" and r.url.path == "/api/mcp/usage"
    ]


async def test_usage_ping_is_one_small_post_per_tool_call():
    api = FakeAPI({"/api/mcp/usage": (204, None)})
    data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"},
                    report_usage=True, mode="hosted"))
    data(await call(api, "eidolum_overview", report_usage=True))
    pings = _pings(api)
    assert [p["tool"] for p in pings] == ["eidolum_get_forecaster", "eidolum_overview"]
    assert [p["mode"] for p in pings] == ["hosted", "local"]
    # Only these fields from closed lists: never the arguments or the question
    # (a call that went fine carries no case).
    base = {"tool", "mode", "client", "outcome", "cards", "version"}
    # Part I1: the profile's answer also names which forecaster (our id).
    assert set(pings[0]) == base | {"item_kind", "item"}
    assert (pings[0]["item_kind"], pings[0]["item"]) == ("forecaster", "1106")
    assert set(pings[1]) == base
    assert [p["outcome"] for p in pings] == ["ok", "ok"]
    # All data reads are still GET.
    assert all(
        r.method == "GET"
        for r in api.requests
        if r.url.path not in ("/api/mcp/usage", "/api/mcp/demand")
    )


async def test_usage_ping_failure_never_breaks_the_answer():
    api = FakeAPI({"/api/mcp/usage": (500, {"detail": "boom"})})
    out = data(await call(api, "eidolum_overview", report_usage=True))
    assert out
    assert len(_pings(api)) == 1


async def test_usage_ping_off_by_env(monkeypatch):
    monkeypatch.setenv("EIDOLUM_MCP_USAGE", "off")
    api = FakeAPI({"/api/mcp/usage": (204, None)})
    data(await call(api, "eidolum_overview", report_usage=None))
    assert _pings(api) == []


async def test_client_cache_returns_copies_and_expires():
    api = FakeAPI()
    c = EidolumClient(
        base_url="https://api.test",
        transport=httpx.MockTransport(api.handler),
        cache_seconds=60,
    )
    a = await c.get("/api/homepage-stats")
    a["mutated"] = True
    b = await c.get("/api/homepage-stats")
    assert "mutated" not in b
    assert len(api.requests) == 1
    c._cache_seconds = 0  # cache off: always fetches
    await c.get("/api/homepage-stats")
    assert len(api.requests) == 2
    await c.aclose()


# ── each tool ───────────────────────────────────────────────────────────────


async def test_search():
    out = data(
        await call(
            FakeAPI(), "eidolum_search_forecasters", {"query": "miller", "limit": 5}
        )
    )
    assert_no_leaks(out)
    mark = out["matches"][1]
    assert mark == {
        "id": 1142,
        "name": "Mark Miller",
        "source": "Wall St",
        "scored_calls": 89,
        "last_call_date": "2026-01-15",
        "eidolum_url": "https://www.eidolum.com/forecaster/1142",
    }


async def test_search_no_match_gives_hint():
    api = FakeAPI({"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "zzzz"}))
    assert out["matches"] == [] and "hint" in out


async def test_get_forecaster_by_id_and_slug():
    by_id = data(
        await call(
            FakeAPI(),
            "eidolum_get_forecaster",
            {"forecaster": "1106", "recent_calls": 2},
        )
    )
    by_slug = data(
        await call(
            FakeAPI(),
            "eidolum_get_forecaster",
            {"forecaster": "Nathan Race", "recent_calls": 2},
        )
    )
    assert by_id == by_slug
    assert_no_leaks(by_id)

    acc = by_id["accuracy"]
    # career comes from prediction_counts, not the misnamed total_predictions
    career = acc["career"]
    assert (
        career["scored_calls"],
        career["right"],
        career["close"],
        career["wrong"],
    ) == (51, 40, 3, 8)
    assert career["accuracy_pct"] == 81.4 == round((40 + 3 / 2) / 51 * 100, 1)
    assert "sample_warning" not in career
    # periods group by check date: BUSE 2026-10-31 hit, EQBK 2026-10-08 close, UMBF 2026-07-31 hit
    last12 = acc["last_12_months"]
    assert (
        last12["scored_calls"],
        last12["right"],
        last12["close"],
        last12["accuracy_pct"],
    ) == (3, 2, 1, 83.3)
    assert "not proven yet" in last12["sample_warning"]

    ret = by_id["return_vs_sp500"]
    assert ret["last_2_years"] == {
        "up_calls_measured": 50,
        "avg_13_week_return_above_sp500_pct": 0.64,
    }
    assert ret["career"]["avg_13_week_return_above_sp500_pct"] == round(
        (390.87 - 353.61) / 76, 2
    )
    assert ret["career"]["up_calls_measured"] == 76
    assert (
        "last_12_months" not in ret
    )  # series is thinned out in the fixture, so no exact 12-month figure
    assert "120" in ret["last_12_months_note"]

    up = by_id["vs_always_saying_up"]
    assert (
        up["calls"],
        up["direction_right_pct"],
        up["always_up_pct"],
        up["edge_pts"],
    ) == (52, 65.4, 69.2, -3.8)
    assert up["verdict"] == "did no better than always saying up"

    s = by_id["summary"]
    assert (
        "51 scored calls" in s and "81.4% accuracy" in s and "+0.6% vs the S&P 500" in s
    )
    assert "65.4%" in s and "69.2%" in s

    assert by_id["sectors"] == [
        {"sector": "Financial Services", "accuracy_pct": 81.4, "scored_calls": 51}
    ]
    assert (
        by_id["forecaster"]["still_active"] is False
        and by_id["forecaster"]["open_calls"] == 34
    )

    calls = by_id["recent_scored_calls"]
    assert len(calls) == 2
    assert calls[1] == {
        "ticker": "EQBK",
        "company": "Equity Bancshares Inc",
        "direction": "up",
        "call_date": "2025-10-08",
        "check_date": "2026-10-08",
        "window_days": 365,
        "result": "close",
        "sector": "Financial Services",
        "eidolum_url": "https://www.eidolum.com/prediction/143317",
        "seal": "sealed 2026-12-09, after its check day",
    }
    assert "not investment advice" in by_id["note"]


async def test_small_sample_is_flagged_in_summary():
    track = fx("track_record") | {
        "recent_calls": 17,
        "beat_market_pct": 53.01,
        "direction_calls": 19,
        "direction_right_pct": 94.7,
        "always_up_pct": 84.2,
    }
    api = FakeAPI({"/api/forecaster/1106/track-record": (200, track)})
    out = data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"}))
    assert "not proven yet" in out["return_vs_sp500"]["last_2_years"]["sample_warning"]
    assert out["vs_always_saying_up"]["edge_pts"] == 10.5
    assert "17 calls" in out["summary"] and "Caution" in out["summary"]


async def test_twelve_month_return_when_series_has_every_call():
    series = []
    e = m = 0.0
    for d, stock, spy in [
        ("2024-03-01", 10, 2),
        ("2026-02-01", 5, 1),
        ("2026-11-01", -3, 2),
    ]:
        e, m = e + stock, m + spy
        series.append({"date": d, "expert": e, "market": m})
    track = fx("track_record") | {
        "total_picks": 3,
        "profit_expert": e,
        "profit_market": m,
        "series": series,
    }
    api = FakeAPI({"/api/forecaster/1106/track-record": (200, track)})
    ret = data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"}))[
        "return_vs_sp500"
    ]
    # last 12 months = the 2026-02 and 2026-11 calls: (4 + -5) / 2
    assert ret["last_12_months"]["avg_13_week_return_above_sp500_pct"] == -0.5
    assert ret["last_12_months"]["up_calls_measured"] == 2
    assert ret["career"]["avg_13_week_return_above_sp500_pct"] == round((12 - 5) / 3, 2)


async def test_periods_use_the_api_exact_counts_not_a_capped_page():
    """A prolific forecaster has more calls in 2 years than the pages hold. The
    API's own period counts are used, so no count is silently capped."""
    pages_seen = []

    def profile(request):
        if request.url.params.get("filter") == "pending":  # the open-calls list
            return 200, {"predictions": []}
        page = int(request.url.params.get("page", "1"))
        pages_seen.append(page)
        body = dict(fx("forecaster"))
        body["predictions"] = _page(100, TODAY - timedelta(days=(page - 1) * 20), 0)
        return 200, body

    exact = {
        "forecaster_id": 1106,
        "as_of": TODAY.isoformat(),
        "periods": {
            "last_12_months": {"days": 365, "scored": 640, "right": 300, "close": 40, "wrong": 300},
            "last_2_years": {"days": 730, "scored": 1310, "right": 600, "close": 110, "wrong": 600},
        },
    }
    api = FakeAPI(
        {"/api/forecaster/1106": profile, "/api/forecaster/1106/accuracy-periods": (200, exact)}
    )
    out = data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"}))
    acc = out["accuracy"]
    assert acc["last_2_years"]["scored_calls"] == 1310
    assert (acc["last_2_years"]["right"], acc["last_2_years"]["wrong"]) == (600, 600)
    assert acc["last_2_years"]["accuracy_pct"] == 50.0
    assert acc["last_12_months"]["scored_calls"] == 640
    assert "coverage_note" not in acc["last_2_years"]
    assert "coverage_note" not in acc["last_12_months"]
    assert "may miss some" not in out["summary"]
    assert pages_seen == [1]  # no extra pages just to count
    assert len(out["recent_scored_calls"]) == 10


async def test_capped_period_says_how_many_calls_it_counted():
    """Without the API's counts the periods come from at most 500 calls: the
    answer must say so, with the number, instead of passing 500 off as the total."""

    def profile(request):
        if request.url.params.get("filter") == "pending":  # the open-calls list
            return 200, {"predictions": []}
        page = int(request.url.params.get("page", "1"))
        body = dict(fx("forecaster"))
        body["predictions"] = _page(100, TODAY - timedelta(days=page), 0)
        return 200, body

    for periods in (None, {"periods": {"last_2_years": {"right": "9", "close": 0, "wrong": 1}}}):
        routes = {"/api/forecaster/1106": profile}
        if periods is not None:  # an answer in the wrong shape is not trusted
            routes["/api/forecaster/1106/accuracy-periods"] = (200, periods)
        out = data(await call(FakeAPI(routes), "eidolum_get_forecaster", {"forecaster": "1106"}))
        y2 = out["accuracy"]["last_2_years"]
        assert y2["scored_calls"] == 500
        assert "500 most recent scored calls only" in y2["coverage_note"]
        assert "may miss some" in out["summary"]


def test_card_flags_a_capped_period():
    from eidolum_mcp.card import CARD_HTML

    assert 'block.coverage_note ? fmt(n) + "+ calls"' in CARD_HTML
    assert "so each period has more." in CARD_HTML


def _page(n: int, newest: date, step_days: int) -> list[dict]:
    out = []
    for i in range(n):
        d = newest - timedelta(days=i * step_days)
        out.append(
            {
                "id": 900000 + i,
                "ticker": "TST",
                "direction": "bullish",
                "outcome": "hit",
                "prediction_date": (d - timedelta(days=90)).isoformat() + "T00:00:00",
                "evaluation_date": d.isoformat() + "T00:00:00",
                "window_days": 90,
            }
        )
    return out


async def test_pages_back_far_enough_and_reports_coverage():
    pages_seen = []

    def profile(request):
        if request.url.params.get("filter") == "pending":  # the open-calls list
            return 200, {"predictions": []}
        page = int(request.url.params.get("page", "1"))
        pages_seen.append(page)
        assert (
            "filter" not in request.url.params
        )  # filter=evaluated returns nothing on the live API
        body = dict(fx("forecaster"))
        start = TODAY - timedelta(days=(page - 1) * 100 * 5)
        body["predictions"] = _page(100, start, 5)  # 100 calls ~ 500 days per page
        return 200, body

    out = data(
        await call(
            FakeAPI({"/api/forecaster/1106": profile}),
            "eidolum_get_forecaster",
            {"forecaster": "1106"},
        )
    )
    assert pages_seen == [
        1,
        2,
        3,
    ]  # page 3 reaches back past 2 years + 1 year of call length
    acc = out["accuracy"]
    assert (
        acc["last_12_months"]["scored_calls"] == 73
    )  # checks at 0,5,...,360 days ago (365 is outside)
    assert "coverage_note" not in acc["last_2_years"]

    pages_seen.clear()
    monkey_cap = server_mod.MAX_CALL_PAGES
    server_mod.MAX_CALL_PAGES = 2
    try:
        out = data(
            await call(
                FakeAPI({"/api/forecaster/1106": profile}),
                "eidolum_get_forecaster",
                {"forecaster": "1106"},
            )
        )
    finally:
        server_mod.MAX_CALL_PAGES = monkey_cap
    assert pages_seen == [1, 2]
    assert "coverage_note" in out["accuracy"]["last_2_years"]
    # Two pages reach back ~1,090 days: enough to hold every call checked in
    # the last 12 months, so that period is complete and not flagged.
    assert "coverage_note" not in out["accuracy"]["last_12_months"]


async def test_get_forecaster_survives_missing_extras():
    api = FakeAPI(
        {
            "/api/forecaster/1106/track-record": (500, {}),
            "/api/forecaster/1106/sectors": (500, {}),
        }
    )
    out = data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"}))
    assert (
        "return_vs_sp500" not in out
        and "sectors" not in out
        and "vs_always_saying_up" not in out
    )
    assert out["accuracy"]["career"]["scored_calls"] == 51


async def test_get_forecaster_not_found_is_actionable():
    res = await call(
        FakeAPI(), "eidolum_get_forecaster", {"forecaster": "no-such-person"}
    )
    assert res.is_error
    assert "eidolum_search_forecasters" in res.content[0].text


async def test_get_forecaster_rejects_path_tricks():
    api = FakeAPI()
    res = await call(api, "eidolum_get_forecaster", {"forecaster": "../admin/users"})
    assert res.is_error and api.requests == []


async def test_leaderboard_filters_and_shape():
    api = FakeAPI()
    out = data(
        await call(
            api,
            "eidolum_leaderboard",
            {
                "source": "youtube",
                "sector": "Technology",
                "timeframe": "long",
                "sort": "accuracy",
                "limit": 2,
            },
        )
    )
    assert_no_leaks(out)
    q = api.requests[0].url.params
    assert (q["source"], q["sector"], q["timeframe"], q["sort"], q["limit"]) == (
        "youtube",
        "Technology",
        "long",
        "accuracy",
        "25",  # more than the answer lists, so the card can fill up with analysts
    )
    assert len(out["rows"]) == 2
    first = out["rows"][0]
    assert (
        first["rank"] == 1
        and first["name"] == "Nathan Race"
        and first["source"] == "Wall St"
    )
    # no alpha_calls -> the board fell back to accuracy; the old per-window alpha is
    # dropped and the 2-year 13-week figure is filled in from the track record
    assert "avg_return" not in first
    assert first["return_vs_sp500"] == {
        "up_calls_measured": 50,
        "avg_13_week_return_above_sp500_pct": 0.64,
        "period": "last_2_years",
        "covers": "all of their up calls, not only the filtered ones",
    }
    assert "filter_note" in out
    assert out["ranked_by"].startswith("accuracy")
    assert first["vs_always_saying_up"]["edge_pts"] == -3.8
    assert (
        "return_vs_sp500" not in out["rows"][1]
    )  # no track record for 8188 in the fake API
    assert "vs_always_saying_up" not in out["rows"][1]


async def test_leaderboard_default_sends_no_filters():
    api = FakeAPI()
    data(await call(api, "eidolum_leaderboard", {}))
    # Only the 30-up-call floor of the site's Best board (2026-12-15).
    assert dict(api.requests[0].url.params) == {"limit": "25", "min_predictions": "30"}


async def test_leaderboard_market_board_rows():
    rows = fx("leaderboard")
    for r, (a, n) in zip(rows, [(53.01, 17), (9.1, 64), (7.49, 36)]):
        r["alpha"], r["alpha_calls"] = a, n
    # The plain moves behind the gap (API 2026-12-16): stocks and the S&P 500.
    rows[0]["avg_stock_return_13w"], rows[0]["avg_sp500_return_13w"] = 62.11, 9.1
    out = data(
        await call(
            FakeAPI({"/api/leaderboard": (200, rows)}), "eidolum_leaderboard", {}
        )
    )
    first = out["rows"][0]
    assert first["return_vs_sp500"] == {
        "up_calls_measured": 17,
        "avg_13_week_return_above_sp500_pct": 53.01,
        "avg_13_week_stock_return_pct": 62.11,
        "avg_13_week_sp500_return_pct": 9.1,
        "period": "last_2_years",
    }
    # Only plain averages: no weighted or "adjusted" figure reaches the reader.
    assert "ranked_as_return_pct" not in json.dumps(out)
    assert "avg_13_week_stock_return_pct" not in out["rows"][1]["return_vs_sp500"]
    assert any("17 up calls" in w for w in first["sample_warnings"])
    assert "sample_warnings" not in out["rows"][1]
    assert out["ranked_by"].startswith("how much their stocks beat the S&P 500")


async def test_leaderboard_rejects_unknown_source():
    res = await call(FakeAPI(), "eidolum_leaderboard", {"source": "community"})
    assert res.is_error


async def test_ticker_calls():
    out = data(
        await call(FakeAPI(), "eidolum_ticker_calls", {"ticker": "$aapl", "limit": 5})
    )
    assert_no_leaks(out)
    assert (
        out["ticker"] == "AAPL"
        and out["eidolum_url"] == "https://www.eidolum.com/asset/AAPL"
    )
    assert out["call_counts"]["up"] == 1012 and out["call_counts"]["open"] == 187
    checked = out["recent_checked_calls"]
    assert [c["result"] for c in checked] == ["right", "wrong"]  # pending one excluded
    assert (
        checked[1]["forecaster"]["name"] == "Jefferies"
        and checked[1]["direction"] == "down"
    )
    # The fixture's list is 100% on 5-6 calls: too few, so nobody is ranked.
    assert out["most_accurate_on_this_ticker"] == []
    assert "No forecaster" in out["most_accurate_note"]
    assert out["open_calls"][0]["check_date"] == "2027-01-08"
    assert "bulls" not in out and "description" not in out


async def test_ticker_calls_without_open():
    out = data(
        await call(
            FakeAPI(), "eidolum_ticker_calls", {"ticker": "AAPL", "include_open": False}
        )
    )
    assert "open_calls" not in out


async def test_ticker_unknown_and_invalid():
    res = await call(FakeAPI(), "eidolum_ticker_calls", {"ticker": "ZZZZQ"})
    assert res.is_error and "no calls" in res.content[0].text
    api = FakeAPI()
    res = await call(api, "eidolum_ticker_calls", {"ticker": "AA/../x"})
    assert res.is_error and api.requests == []


async def test_overview():
    out = data(await call(FakeAPI(), "eidolum_overview"))
    assert_no_leaks(out)
    assert out["forecasters_tracked"] == 5867 and out["calls_scored"] == 467769
    assert "months_of_data" not in out


async def test_overview_says_what_date_each_source_is_updated_through():
    out = data(await call(FakeAPI(), "eidolum_overview"))
    fresh = {f["source"]: f for f in out["data_freshness"]}
    assert set(fresh) == {"Wall St", "YouTube", "X"}
    assert fresh["Wall St"]["updated_through"] == "2026-12-08"
    assert fresh["Wall St"]["is_current"] is True
    # a collection gap is spelled out instead of looking like a quiet period
    assert fresh["Wall St"]["thin_coverage_months"] == ["2026-07 to 2026-11"]
    assert "do not read silence" in fresh["Wall St"]["freshness_note"]
    # X: newest call is 9 days old -> not current, and the note says so
    assert fresh["X"]["is_current"] is False
    assert "2026-11-30" in fresh["X"]["freshness_note"]


async def test_overview_still_works_when_the_summary_endpoint_is_missing():
    api = FakeAPI({"/api/activity/scored-summary": (404, {"detail": "Not found"})})
    out = data(await call(api, "eidolum_overview"))
    assert out["calls_scored"] == 467769 and "data_freshness" not in out


# ── what was checked lately ─────────────────────────────────────────────────


async def test_recently_scored_all_sources():
    api = FakeAPI()
    out = data(await call(api, "eidolum_recently_scored"))
    assert_no_leaks(out)
    assert [r for r in api.requests if r.url.path == "/api/activity/scored-summary"][0].url.params["days"] == "7"
    assert out["period"] == {"from": "2026-12-02", "to": "2026-12-09", "days": 7}
    assert out["checked"] == {
        "calls_checked": 435, "right": 191, "close": 62, "wrong": 182, "accuracy_pct": 51.0
    }
    by = {r["source"]: r for r in out["by_source"]}
    assert by["Wall St"]["calls_checked"] == 412
    assert "Only 5 calls" in by["X"]["sample_warning"]
    top = out["most_right_in_period"][0]
    assert (top["name"], top["firm"], top["right"], top["overall_accuracy_pct"]) == (
        "Nathan Race", "Piper Sandler", 7, 74.2
    )
    assert top["eidolum_url"] == "https://www.eidolum.com/forecaster/1106"
    first = out["latest_checked_calls"][0]
    assert first == {
        "ticker": "NVDA", "company": "NVIDIA", "direction": "up", "result": "right",
        "call_date": "2026-09-09", "check_date": "2026-12-08", "window_days": 90,
        "forecaster": {"id": 1106, "name": "Nathan Race",
                       "eidolum_url": "https://www.eidolum.com/forecaster/1106"},
        "source": "Wall St", "eidolum_url": "https://www.eidolum.com/prediction/9001",
        "seal": "sealed 2026-12-09, after its check day",
    }
    assert [c["result"] for c in out["latest_checked_calls"]] == ["right", "wrong", "close", "wrong"]
    assert len(out["data_freshness"]) == 3
    assert "small sample" in out["how_to_read"]


async def test_recently_scored_one_source_and_limit():
    out = data(await call(FakeAPI(), "eidolum_recently_scored",
                          {"days": 14, "source": "youtube", "limit": 1}))
    assert out["source"] == "YouTube" and "by_source" not in out
    assert out["checked"]["calls_checked"] == 18
    assert "Only 18 calls" in out["checked"]["sample_warning"]
    assert [f["name"] for f in out["most_right_in_period"]] == ["The Swedish Investor"]
    assert [c["ticker"] for c in out["latest_checked_calls"]] == ["TSLA"]


async def test_recently_scored_rejects_bad_arguments():
    api = FakeAPI()
    for args in ({"days": 0}, {"days": 90}, {"source": "reddit"}, {"limit": 500}):
        res = await call(api, "eidolum_recently_scored", args)
        assert res.is_error, args
    assert api.requests == []


def test_freshness_thin_months_and_ranges():
    assert shape._month_ranges(["2026-07", "2026-08", "2026-11", "2025-12", "2026-01"]) == [
        "2025-12 to 2026-01", "2026-07 to 2026-08", "2026-11",
    ]
    steady = {"latest_call_date": "2026-12-09", "calls_last_7d": 5, "calls_last_30d": 20,
              "monthly_calls": [{"month": f"2026-{m:02d}", "calls": 20} for m in range(1, 13)]}
    row = shape.source_freshness("x", steady, TODAY)
    assert row["is_current"] is True
    assert "thin_coverage_months" not in row and "freshness_note" not in row
    # a source that was always tiny has no "typical month" to compare with
    tiny = {"latest_call_date": None, "monthly_calls": [{"month": "2026-11", "calls": 0}]}
    assert shape.source_freshness("x", tiny, TODAY) == {"source": "X", "is_current": False}


async def test_api_errors_become_tool_errors():
    api = FakeAPI({"/api/leaderboard": (429, {})})
    res = await call(api, "eidolum_leaderboard", {})
    assert res.is_error and "rate limit" in res.content[0].text


# ── the guard itself ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        {"target_price": 1},
        {"rows": [{"exact_quote": "x"}]},
        {"link": "https://vendor.example/a"},
        {"link": "https://www.eidolum.com.evil.example/a"},
    ],
)
def test_guard_blocks(bad):
    with pytest.raises(shape.UnsafeOutput):
        shape.assert_safe(bad)


def test_guard_allows_eidolum_links():
    shape.assert_safe({"eidolum_url": "https://www.eidolum.com/forecaster/1"})


async def test_leaderboard_hides_split_that_does_not_add_up():
    rows = fx("leaderboard")
    rows[0]["evaluated_predictions"] = 24  # sector-filtered count, split still all-time
    api = FakeAPI({"/api/leaderboard": (200, rows)})
    out = data(await call(api, "eidolum_leaderboard", {"sector": "Technology"}))
    first, second = out["rows"][0], out["rows"][1]
    assert first["scored_calls"] == 24 and "right" not in first and "wrong" not in first
    assert (second["right"], second["close"], second["wrong"]) == (43, 6, 8)


async def test_paging_stops_at_first_open_call():
    pages_seen = []

    def profile(request):
        if request.url.params.get("filter") == "pending":  # the open-calls list
            return 200, {"predictions": []}
        page = int(request.url.params.get("page", "1"))
        pages_seen.append(page)
        body = dict(fx("forecaster"))
        rows = _page(100, TODAY, 1)
        if page == 1:
            for r in rows[60:]:
                r["outcome"] = "pending"
        body["predictions"] = rows
        return 200, body

    out = data(
        await call(
            FakeAPI({"/api/forecaster/1106": profile}),
            "eidolum_get_forecaster",
            {"forecaster": "1106"},
        )
    )
    assert pages_seen == [1]
    assert out["accuracy"]["last_12_months"]["scored_calls"] == 60


def test_sample_warning_grammar():
    from eidolum_mcp.evidence import sample_warning

    assert (
        sample_warning(1, "scored calls")
        == "Only 1 scored call: not proven yet (a record needs 30)."
    )
    assert sample_warning(1, "up/down calls").startswith("Only 1 up/down call:")
    assert sample_warning(40) is None


# ── demo fixes (2026-12-09) ─────────────────────────────────────────────────


async def test_ticker_best_list_needs_ten_calls_and_asks_api_for_it():
    body = fx("consensus")
    body["top_accurate_forecasters"] = [
        {"id": 1, "name": "Tiny Bank", "ticker_accuracy": 100, "ticker_predictions": 4,
         "ranking": "shrunk_three_tier"},
        {"id": 2, "name": "Timothy Arcuri", "firm": "UBS", "ticker_accuracy": 72.5,
         "ticker_predictions": 40, "ticker_right": 27, "ticker_close": 4,
         "ticker_wrong": 9, "ranking": "shrunk_three_tier"},
        {"id": 3, "name": "Joseph Moore", "ticker_accuracy": 61.0,
         "ticker_predictions": 50, "ticker_right": 28, "ticker_close": 5,
         "ticker_wrong": 17, "ranking": "shrunk_three_tier"},
    ]
    api = FakeAPI({"/api/asset/NVDA/consensus": (200, body)})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "NVDA", "limit": 1}))
    best = out["most_accurate_on_this_ticker"]
    assert [b["name"] for b in best] == ["Timothy Arcuri"]  # limit respected
    assert best[0]["firm"] == "UBS"
    assert (best[0]["right"], best[0]["close"], best[0]["wrong"]) == (27, 4, 9)
    assert "short streak" in out["most_accurate_note"]
    q = [r for r in api.requests if r.url.path.endswith("/consensus")][-1].url.params
    # The API applies its own minimum now; an older API without top_min_used
    # still gets the 10-call filter here (Tiny Bank's 4 calls are left out).
    assert "top_min_scored" not in q and q["top_limit"] == "25"
    assert out["most_accurate_min_calls"] == 10


async def test_search_shows_accuracy_only_when_three_tier():
    rows = [
        {"id": 1, "name": "UBS", "platform": "institutional", "scored_predictions": 9095,
         "accuracy": 49.3, "accuracy_basis": "three_tier", "firm": None},
        {"id": 2, "name": "Old API row", "platform": "institutional",
         "scored_predictions": 9095, "accuracy": 43.7},
        {"id": 3, "name": "Timothy Arcuri", "platform": "institutional",
         "scored_predictions": 146, "accuracy": 65.4, "accuracy_basis": "three_tier",
         "firm": " UBS "},
    ]
    out = data(
        await call(
            FakeAPI({"/api/analysts": (200, rows)}),
            "eidolum_search_forecasters",
            {"query": "ubs"},
        )
    )
    m = {r["id"]: r for r in out["matches"]}
    assert m[1]["accuracy_pct"] == 49.3 and "firm" not in m[1]
    assert "accuracy_pct" not in m[2]  # right-only figure is never shown
    assert m[3]["firm"] == "UBS"


def test_activity_states():
    today = TODAY
    assert shape.activity(True, "2026-06-01", today) == {"still_active": False}
    assert shape.activity(False, "2026-12-01", today) == {"still_active": True}
    gap = shape.activity(False, "2026-06-20T00:00:00", today)
    assert gap["still_active"] == "unknown"
    assert "2026-06-20" in gap["activity_note"]
    assert shape.activity(None, "2026-06-20", today) == {}


async def test_leaderboard_feed_gap_is_not_inactive():
    out = data(await call(FakeAPI(), "eidolum_leaderboard", {}))
    rows = {r["id"]: r for r in out["rows"]}
    assert rows[1106]["still_active"] is False
    assert rows[10256]["still_active"] == "unknown"
    assert "activity_note" in rows[10256]


async def test_profile_shows_firm_when_present():
    body = fx("forecaster")
    body["firm"] = "UBS"
    body["is_dormant"] = False
    api = FakeAPI({"/api/forecaster/1106": (200, body)})
    out = data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"}))
    f = out["forecaster"]
    assert f["firm"] == "UBS"
    assert f["still_active"] == "unknown"  # last call 2026-06-18, feed paused


# ── audit fixes (2026-12-10) ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "given, sent",
    [
        ("technology", "Technology"),
        ("Information Technology", "Technology"),
        ("health care", "Healthcare"),
        ("Financials", "Financial Services"),
        ("Consumer Discretionary", "Consumer Cyclical"),
        ("consumer staples", "Consumer Defensive"),
        ("Real-Estate", "Real Estate"),
        ("crypto", "Crypto"),
        ("Communication Services", "Communication Services"),
    ],
)
async def test_leaderboard_sector_names_are_mapped(given, sent):
    # The API matches sector names exactly; "technology" used to return an
    # empty board with no explanation.
    api = FakeAPI()
    out = data(await call(api, "eidolum_leaderboard", {"sector": given}))
    assert api.requests[0].url.params["sector"] == sent
    assert out["filters"]["sector"] == sent


async def test_leaderboard_unknown_sector_lists_valid_names():
    api = FakeAPI()
    res = await call(api, "eidolum_leaderboard", {"sector": "Cannabis"})
    assert res.is_error
    assert "Technology" in res.content[0].text and "Crypto" in res.content[0].text
    assert api.requests == []


async def test_leaderboard_empty_board_gives_hint():
    out = data(
        await call(
            FakeAPI({"/api/leaderboard": (200, [])}),
            "eidolum_leaderboard",
            {"sector": "Utilities", "timeframe": "long"},
        )
    )
    assert out["rows"] == [] and "Drop a filter" in out["hint"]


async def test_leaderboard_down_calls():
    rows = fx("leaderboard")
    for r, (a, n) in zip(rows, [(18.17, 44), (16.43, 46), (21.99, 16)]):
        r["alpha"], r["alpha_calls"], r["alpha_direction"] = a, n, "bearish"
    rows[0]["avg_stock_return_13w"], rows[0]["avg_sp500_return_13w"] = -10.07, 8.1
    api = FakeAPI({"/api/leaderboard": (200, rows)})
    out = data(await call(api, "eidolum_leaderboard", {"direction": "down"}))
    assert api.requests[0].url.params["direction"] == "bearish"
    first = out["rows"][0]
    assert first["return_vs_sp500"] == {
        "down_calls_measured": 44,
        "avg_13_week_lag_of_stock_vs_sp500_pct": 18.17,
        "avg_13_week_stock_return_pct": -10.07,
        "avg_13_week_sp500_return_pct": 8.1,
        "period": "last_2_years",
    }
    assert "up_calls_measured" not in json.dumps(out["rows"])
    assert out["ranked_by"].startswith("how far the stocks they called down")
    assert any("16 down calls" in w for w in out["rows"][2]["sample_warnings"])


async def test_zero_scored_calls_never_show_zero_accuracy():
    search = [
        {
            "id": 10214,
            "name": "Jonathan Goldman",
            "platform": "institutional",
            "accuracy": 0,
            "accuracy_basis": "three_tier",
            "scored_predictions": 0,
            "total_predictions": 12,
        }
    ]
    out = data(
        await call(
            FakeAPI({"/api/analysts": (200, search)}),
            "eidolum_search_forecasters",
            {"query": "goldman"},
        )
    )
    m = out["matches"][0]
    assert "accuracy_pct" not in m and m["scored_calls"] == 0
    assert m["sample_warning"] == "No scored calls yet, so there is nothing to judge."

    rows = fx("leaderboard")[:1]
    rows[0].update(
        {"accuracy_rate": 0.0, "evaluated_predictions": 0, "scored_count": 0,
         "hits": 0, "nears": 0, "misses": 0}
    )
    out = data(
        await call(FakeAPI({"/api/leaderboard": (200, rows)}), "eidolum_leaderboard", {})
    )
    assert "accuracy_pct" not in out["rows"][0]


async def test_ticker_call_rows_carry_no_unsized_accuracy():
    out = data(await call(FakeAPI(), "eidolum_ticker_calls", {"ticker": "AAPL"}))
    assert "overall_accuracy_pct" not in json.dumps(out)


@pytest.mark.parametrize(
    "given, path",
    [
        ("BTC-USD", "/api/asset/BTC/consensus"),
        ("brk/b", "/api/asset/BRK.B/consensus"),
        ("BRK-B", "/api/asset/BRK.B/consensus"),
    ],
)
async def test_ticker_other_spellings(given, path):
    body = fx("consensus")
    body["ticker"] = path.split("/")[3]
    api = FakeAPI({path: (200, body)})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": given}))
    assert [r.url.path for r in api.requests if r.url.path.startswith("/api/asset/")][-1] == path
    assert out["ticker"] == body["ticker"]
    if given.upper().replace("/", ".") != body["ticker"]:
        assert out["looked_up_as"] == body["ticker"]


async def test_ticker_first_spelling_is_one_request():
    api = FakeAPI()
    data(await call(api, "eidolum_ticker_calls", {"ticker": "AAPL"}))
    # One stock page, plus the stock page's "top-ranked forecasters now" line,
    # plus the date each source is updated through (proof.py, data_through).
    assert data_paths(api) == [
        "/api/asset/AAPL/consensus", "/api/simple/ticker/AAPL", "/api/activity/scored-summary",
    ]


async def test_ticker_known_but_no_calls():
    empty = {
        "ticker": "ZZZ",
        "total_predictions": 0,
        "recent_predictions": [],
        "top_accurate_forecasters": [],
        "pending_predictions": [],
    }
    out = data(
        await call(
            FakeAPI({"/api/asset/ZZZ/consensus": (200, empty)}),
            "eidolum_ticker_calls",
            {"ticker": "ZZZ"},
        )
    )
    assert "no calls on it yet" in out["most_accurate_note"]


async def test_unknown_ticker_error_explains_symbol_vs_name():
    res = await call(FakeAPI(), "eidolum_ticker_calls", {"ticker": "Apple"})
    text = res.content[0].text
    assert res.is_error and "not the company name" in text and "BTC" in text

# ── should I trust this call? ───────────────────────────────────────────────


async def test_check_call_by_id_reads_narrow_to_wide():
    api = FakeAPI()
    out = data(
        await call(
            api, "eidolum_check_call", {"forecaster": "1106", "ticker": "$wal", "direction": "up"}
        )
    )
    assert_no_leaks(out)
    assert out["forecaster"]["id"] == 1106
    assert out["stock"] == {
        "ticker": "WAL",
        "company": "Western Alliance Bancorporation",
        "sector": "Financial Services",
        "eidolum_url": "https://www.eidolum.com/asset/WAL",
    }
    here = out["on_this_stock"]
    assert (here["scored_calls"], here["right"], here["close"], here["wrong"]) == (12, 8, 1, 3)
    assert here["accuracy_pct"] == 70.8
    # 12 calls on one stock passes the stock threshold of 10: no caution.
    assert here["evidence"] == "solid"
    assert "sample_warning" not in here
    assert here["same_direction_calls"]["direction"] == "up"
    assert here["same_direction_calls"]["scored_calls"] == 10
    assert here["down_calls"]["scored_calls"] == 2
    assert here["open_calls"] == 2
    assert here["latest_calls"][0] == {
        "direction": "up",
        "call_date": "2026-05-20",
        "check_date": "2027-05-20",
        "window_days": 365,
        "result": "open",
        "eidolum_url": "https://www.eidolum.com/prediction/7004",
        "seal": "sealed 2026-12-09, after its check day",
        "seal_check_url": "https://www.eidolum.com/record/check/7004",
    }
    # the stock's sector is matched against the forecaster's sector records
    assert out["in_this_sector"]["sector"] == "Financial Services"
    assert out["in_this_sector"]["scored_calls"] == 51
    # overall: accuracy AND return vs the S&P 500 AND the always-up comparison
    assert out["overall"]["accuracy"]["scored_calls"] == 51
    assert out["overall"]["return_vs_sp500"]["period"] == "last_2_years"
    assert out["overall"]["vs_always_saying_up"]["always_up_pct"] == 69.2
    s = out["summary"]
    assert "On WAL, Nathan Race has 12 checked calls: 8 right, 1 close, 3 wrong (70.8% accuracy)." in s
    assert "Of those, 10 were up calls" in s
    # 12 calls on one stock clears the stock threshold of 10.
    assert "too few calls to show skill" not in s
    assert "Overall: " in s and "S&P 500" in s
    assert "buy" not in s.lower() and "sell" not in s.lower()
    # no consensus for WAL in the fake API: the answer still stands
    assert "everyone_on_this_stock" not in out
    paths = [r.url.path for r in api.requests]
    assert "/api/analysts" not in paths  # an id needs no search
    assert "/api/forecaster/1106/on-ticker/WAL" in paths


async def test_check_call_by_name_picks_exact_match_and_lists_the_rest():
    search = [
        {"id": 9270, "name": "Nathan Race Partners", "platform": "institutional", "scored_predictions": 310},
        {"id": 1106, "name": "Nathan Race", "platform": "institutional", "scored_predictions": 51},
        # found only because the letters sit inside a word: not a "did you mean"
        {"id": 9271, "name": "Jonathan Racer", "platform": "institutional", "scored_predictions": 90},
    ]
    crowd = dict(fx("consensus"), ticker="WAL")
    crowd["top_accurate_forecasters"] = [
        {"id": 5, "name": "Someone Else", "ticker_accuracy": 80.0, "ticker_predictions": 15},
        {"id": 77, "name": "Lucky Three", "ticker_accuracy": 100, "ticker_predictions": 3},
        {"id": 1106, "name": "Nathan Race", "ticker_accuracy": 70.8, "ticker_predictions": 12},
    ]
    api = FakeAPI(
        {"/api/analysts": (200, search), "/api/asset/WAL/consensus": (200, crowd)}
    )
    out = data(await call(api, "eidolum_check_call", {"forecaster": "nathan race", "ticker": "WAL"}))
    assert_no_leaks(out)
    assert out["forecaster"]["name"] == "Nathan Race"
    assert [m["id"] for m in out["other_matches"]] == [9270]
    assert "same_direction_calls" not in out["on_this_stock"]
    crowd_out = out["everyone_on_this_stock"]
    # ranked only among forecasters with 10+ scored calls on the stock
    assert crowd_out["rank_among_most_accurate_here"] == 2
    assert crowd_out["up_pct"] == 59.6
    q = next(r for r in api.requests if r.url.path == "/api/analysts")
    assert q.url.params["q"] == "nathan race"


async def test_check_call_no_record_on_the_stock_says_so():
    empty = {
        "forecaster_id": 1106, "ticker": "TSLA", "company_name": None, "sector": None,
        "on_ticker": {
            "scored": 0, "right": 0, "close": 0, "wrong": 0, "accuracy": None,
            "up": {"scored": 0, "right": 0, "close": 0, "wrong": 0},
            "down": {"scored": 0, "right": 0, "close": 0, "wrong": 0},
            "open": 1, "total_calls": 1, "first_call_date": "2026-05-01",
            "last_call_date": "2026-05-01",
        },
        "calls": [],
    }
    api = FakeAPI({"/api/forecaster/1106/on-ticker/TSLA": (200, empty)})
    out = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "TSLA"}))
    assert out["on_this_stock"]["evidence"] == "none"
    assert "no checked calls on TSLA" in out["summary"]
    assert "(1 still open)" in out["summary"]
    assert "in_this_sector" not in out
    assert out["overall"]["accuracy"]["scored_calls"] == 51  # the wide record is still given


async def test_check_call_works_before_the_new_endpoint_is_live():
    # Older API: no on-ticker route. The sector and overall record still come back.
    api = FakeAPI(
        {
            "/api/forecaster/1106/on-ticker/AAPL": (404, {"detail": "Not found"}),
        }
    )
    out = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "AAPL"}))
    assert_no_leaks(out)
    assert "on_this_stock" not in out
    assert "not available right now" in out["summary"]
    assert out["stock"]["sector"] == "Technology"
    assert out["everyone_on_this_stock"]["calls_tracked"] == 1698


async def test_check_call_errors_are_actionable():
    api = FakeAPI({"/api/analysts": (200, [])})
    r = await call(api, "eidolum_check_call", {"forecaster": "nobody at all", "ticker": "AAPL"})
    assert r.is_error and "eidolum_search_forecasters" in r.content[0].text
    r = await call(FakeAPI(), "eidolum_check_call", {"forecaster": "1106", "ticker": "../x"})
    assert r.is_error and "plain symbol" in r.content[0].text
    r = await call(FakeAPI(), "eidolum_check_call", {"forecaster": "999999", "ticker": "AAPL"})
    assert r.is_error and "eidolum_search_forecasters" in r.content[0].text
    r = await call(FakeAPI(), "eidolum_check_call", {"forecaster": "1106", "ticker": "ZZZZ"})
    assert r.is_error and "no calls on 'ZZZZ'" in r.content[0].text
    r = await call(
        FakeAPI(), "eidolum_check_call", {"forecaster": "1106", "ticker": "AAPL", "direction": "sideways"}
    )
    assert r.is_error


# ── visual scorecard (MCP Apps) ─────────────────────────────────────────────


async def test_scorecard_is_offered_on_every_tool_and_served_as_an_app_page():
    from eidolum_mcp import __version__
    from eidolum_mcp.card import CARD_URI, LEGACY_CARD_URI

    server = build_server(client_factory=FakeAPI().client, report_usage=False)
    async with Client(server) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
        resources = (await c.list_resources()).resources
        page = (await c.read_resource(CARD_URI)).contents[0]
    with_card = sorted(n for n, t in tools.items() if t.meta)
    assert with_card == sorted(tools) == [
        "eidolum_check_call",
        "eidolum_compare",
        "eidolum_decided_soon",
        "eidolum_get_forecaster",
        "eidolum_leaderboard",
        "eidolum_overview",
        "eidolum_portfolio_check",
        "eidolum_recently_scored",
        "eidolum_search_forecasters",
        "eidolum_source_showdown",
        "eidolum_ticker_calls",
        "eidolum_top_calls_now",
        "eidolum_verify_call",
        "eidolum_video_check",
        "eidolum_watchlist",
    ]
    for n in with_card:
        assert tools[n].meta["ui"] == {"resourceUri": CARD_URI}
        assert tools[n].meta["ui/resourceUri"] == CARD_URI  # older spelling
    # The address carries the version, so apps that keep a copy of the card
    # by address fetch a fresh one after every update; the old address stays.
    assert CARD_URI == f"ui://eidolum/scorecard-{__version__}.html"
    assert sorted(str(r.uri) for r in resources) == sorted([CARD_URI, LEGACY_CARD_URI, "eidolum://method"])
    assert page.mime_type == "text/html;profile=mcp-app"
    assert page.text.startswith("<!doctype html>")


def _nvda_body() -> dict:
    """A stock whose best-record list mixes analysts, a YouTube channel and an X account."""
    body = fx("consensus")
    body.update({"ticker": "NVDA", "company_name": "NVIDIA Corporation"})

    def row(i, name, source, n, right, close, firm=None):
        return {"id": i, "name": name, "firm": firm, "source": source, "ticker_predictions": n,
                "ticker_right": right, "ticker_close": close, "ticker_wrong": n - right - close,
                "ticker_accuracy": round((right + close / 2) / n * 100, 1),
                "ranking": "shrunk_three_tier"}

    body["top_accurate_forecasters"] = [
        row(1, "Chip Channel", "youtube", 30, 24, 2),
        row(2, "Dana Whitfield", "wallst", 40, 27, 4, "Northbank"),
        row(3, "Omar Reyes", "wallst", 50, 30, 6, "Harbor Securities"),
        row(4, "Semis Trader", "x", 22, 14, 2),
        row(5, "Lena Fischer", "wallst", 44, 25, 6, "Alder & Co"),
        row(6, "Priya Nair", "wallst", 36, 20, 5, "Kestrel Capital"),
        row(7, "Old API Row", None, 60, 40, 5),
        row(8, "Tom Okafor", "wallst", 31, 16, 5, "Linden Research"),
        row(9, "Mia Castellan", "wallst", 28, 14, 4, "Summit Partners"),
    ]
    return body


async def test_ticker_rows_say_where_each_forecaster_comes_from():
    """The stock card lists Wall St analysts only, so every row of the
    best-record list must carry its source. An unknown source stays empty."""
    api = FakeAPI({"/api/asset/NVDA/consensus": (200, _nvda_body())})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "NVDA"}))
    best = out["most_accurate_on_this_ticker"]
    assert [(b["name"], b.get("source")) for b in best[:4]] == [
        ("Chip Channel", "YouTube"),
        ("Dana Whitfield", "Wall St"),
        ("Omar Reyes", "Wall St"),
        ("Semis Trader", "X"),
    ]
    assert "source" not in next(b for b in best if b["name"] == "Old API Row")
    assert out["most_accurate_min_calls"] == 10


async def test_stock_card_gets_five_wall_st_analysts_however_short_the_list():
    """The card's analysts come from the whole ranked list, not from the first
    `limit` rows: other sources near the top must not push analysts off it."""
    api = FakeAPI({"/api/asset/NVDA/consensus": (200, _nvda_body())})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "NVDA", "limit": 3}))
    assert [b["name"] for b in out["most_accurate_on_this_ticker"]] == [
        "Chip Channel", "Dana Whitfield", "Omar Reyes",
    ]
    wall_st = out["wall_st_most_accurate_on_this_ticker"]
    assert [b["name"] for b in wall_st] == [
        "Dana Whitfield", "Omar Reyes", "Lena Fischer", "Priya Nair", "Tom Okafor",
    ]
    # Rows already listed above are named by their place there, not repeated.
    assert [b.get("same_as_row") for b in wall_st] == [2, 3, None, None, None]
    full = [out["most_accurate_on_this_ticker"][b["same_as_row"] - 1] if b.get("same_as_row") else b for b in wall_st]
    assert all(b["source"] == "Wall St" and b["scored_calls_on_this_ticker"] >= 10 for b in full)
    assert full[0]["right"] + full[0]["close"] + full[0]["wrong"] == 40

    # No Wall St analyst with a real record: an empty list, so the card says so.
    body = _nvda_body()
    body["top_accurate_forecasters"] = [
        f for f in body["top_accurate_forecasters"] if f["source"] in ("youtube", "x")
    ]
    out = data(await call(FakeAPI({"/api/asset/NVDA/consensus": (200, body)}),
                          "eidolum_ticker_calls", {"ticker": "NVDA"}))
    assert out["wall_st_most_accurate_on_this_ticker"] == []

    # An API that does not say where rows come from: no Wall St list at all.
    body = _nvda_body()
    for f in body["top_accurate_forecasters"]:
        f.pop("source")
    out = data(await call(FakeAPI({"/api/asset/NVDA/consensus": (200, body)}),
                          "eidolum_ticker_calls", {"ticker": "NVDA"}))
    assert "wall_st_most_accurate_on_this_ticker" not in out


def test_stock_card_lists_wall_st_analysts_only():
    from eidolum_mcp.card import CARD_HTML

    # It reads the Wall St list the tool prepared for it.
    assert "d.wall_st_most_accurate_on_this_ticker" in CARD_HTML

    # The card keeps a row only when its source is Wall St, and shows at most five.
    assert 'b.source === "Wall St"' in CARD_HTML
    assert "var TICKER_ROWS = 5, TICKER_SHOWN = 3;" in CARD_HTML
    assert "else if (d.ticker && d.call_counts) renderTicker(d);" in CARD_HTML


# ── leaderboard: one period, and the leaderboard card ───────────────────────


def _board_body(period: tuple[str, str] | None = None, by_return: bool = True) -> list[dict]:
    """A board where other sources hold many of the first places. Names are made up."""

    def row(i, name, platform, n, right, close, alpha, alpha_n):
        r = {"id": i, "name": name, "platform": platform, "rank": i,
             "evaluated_predictions": n, "scored_count": n, "accuracy_rate": round((right + close / 2) / n * 100, 1),
             "hits": right, "nears": close, "misses": n - right - close, "pending_count": 3,
             "is_dormant": False, "last_prediction_at": "2026-12-01T00:00:00"}
        if by_return:
            r.update({"alpha": alpha, "alpha_calls": alpha_n, "alpha_direction": "bullish", "ranked_by": "alpha"})
        if period:
            r["period_from"], r["period_to"] = period
        return r

    return [
        row(1, "Chip Channel", "youtube", 60, 40, 5, 21.4, 48),
        row(2, "Dana Whitfield", "institutional", 120, 70, 12, 14.2, 64),
        row(3, "Channel Two", "youtube", 45, 28, 4, 12.9, 30),
        row(4, "Semis Trader", "x", 38, 20, 6, 11.0, 22),
        row(5, "Omar Reyes", "institutional", 96, 52, 10, 9.6, 51),
        row(6, "Lena Fischer", "institutional", 88, 45, 11, 7.3, 40),
        row(7, "Channel Three", "youtube", 52, 30, 2, 6.8, 33),
        row(8, "Priya Nair", "institutional", 70, 33, 9, 5.1, 17),
        row(9, "Tom Okafor", "institutional", 64, 30, 8, 4.4, 36),
        row(10, "Mia Castellan", "institutional", 58, 25, 9, 2.0, 29),
    ]


def _board_api(seen: list, **kw):
    def route(request):
        seen.append(dict(request.url.params))
        q = request.url.params
        period = (q["date_from"], q["date_to"]) if "date_from" in q else None
        return 200, _board_body(period, **kw)

    return FakeAPI({"/api/leaderboard": route})


async def test_leaderboard_for_one_year():
    """'Who was best in tech last year?' The year reaches the API as a date
    range, and every figure on a row says it covers that year."""
    seen: list = []
    api = _board_api(seen)
    out = data(await call(api, "eidolum_leaderboard", {"sector": "tech", "year": 2025, "limit": 3}))
    assert_no_leaks(out)
    assert (seen[0]["date_from"], seen[0]["date_to"], seen[0]["sector"]) == (
        "2025-01-01", "2025-12-31", "Technology")
    assert out["period"]["from"] == "2025-01-01" and out["period"]["to"] == "2025-12-31"
    assert out["period"]["label"] == "2025"
    assert "checked in this period" in out["period"]["what_it_covers"]
    assert [r["name"] for r in out["rows"]] == ["Chip Channel", "Dana Whitfield", "Channel Two"]
    assert out["rows"][0]["return_vs_sp500"]["period"] == "2025-01-01 to 2025-12-31"
    assert "in the asked period" in out["ranked_by"] and "2 years" not in out["ranked_by"]
    assert "fall in the period" in out["filter_note"]
    # The 2-year track record says nothing about one year: not fetched, not shown.
    assert data_paths(api) == ["/api/leaderboard", "/api/activity/scored-summary"]
    assert all("vs_always_saying_up" not in r for r in out["rows"])


async def test_leaderboard_current_year_and_custom_dates():
    seen: list = []
    out = data(await call(_board_api(seen), "eidolum_leaderboard", {"year": 2026}))
    assert out["period"] == {**out["period"], "from": "2026-01-01", "to": TODAY.isoformat(),
                             "label": "2026 so far"}
    assert seen[0]["date_to"] == TODAY.isoformat()

    out = data(await call(_board_api(seen), "eidolum_leaderboard", {"date_from": "2026-03-01"}))
    assert (out["period"]["from"], out["period"]["to"]) == ("2026-03-01", TODAY.isoformat())
    assert "label" not in out["period"]

    out = data(await call(_board_api(seen), "eidolum_leaderboard",
                          {"date_from": "2025-07-01", "date_to": "2025-09-30"}))
    assert (seen[-1]["date_from"], seen[-1]["date_to"]) == ("2025-07-01", "2025-09-30")
    assert out["rows"][0]["return_vs_sp500"]["period"] == "2025-07-01 to 2025-09-30"


@pytest.mark.parametrize(
    "args, says",
    [
        ({"year": 2025, "date_from": "2025-01-01"}, "either year or date_from"),
        ({"year": 2027}, "has not started yet"),
        ({"date_from": "2025-06-01", "date_to": "2025-01-01"}, "must not be after"),
        ({"date_from": "2025-02-30"}, "must be a date like"),
    ],
)
async def test_leaderboard_refuses_a_bad_period_before_calling_the_api(args, says):
    api = FakeAPI()
    res = await call(api, "eidolum_leaderboard", args)
    assert res.is_error and says in res.content[0].text
    assert api.requests == []


async def test_leaderboard_never_passes_the_two_year_board_off_as_a_period():
    # An API that does not know the period params ignores them and returns the
    # usual board, whose rows do not say which period they cover.
    old_api = FakeAPI({"/api/leaderboard": (200, fx("leaderboard"))})
    res = await call(old_api, "eidolum_leaderboard", {"year": 2025})
    assert res.is_error and "cannot limit the leaderboard to a period" in res.content[0].text


async def test_leaderboard_period_with_no_rows_says_why():
    out = data(await call(FakeAPI({"/api/leaderboard": (200, [])}), "eidolum_leaderboard", {"year": 2025}))
    assert out["rows"] == [] and "in this period" in out["hint"]
    assert out["period"]["label"] == "2025"


async def test_leaderboard_card_gets_five_proven_records_however_short_the_list():
    """The card's names come from every fetched row, not from the first
    `limit` rows, and from every source, each with its source (Nimrod,
    2026-12-17: why does it say only Wall Street?)."""
    seen: list = []
    out = data(await call(_board_api(seen), "eidolum_leaderboard", {"limit": 3}))
    assert seen[0]["limit"] == "25"
    assert len(out["rows"]) == 3
    top = out["card_top"]
    # Only proven records, any source: Priya Nair (17 calls to rise) and Mia
    # Castellan (29) are not proven yet, so the card does not list them.
    assert [(b["name"], b["source"]) for b in top] == [
        ("Chip Channel", "YouTube"), ("Dana Whitfield", "Wall St"), ("Channel Two", "YouTube"),
        ("Omar Reyes", "Wall St"), ("Lena Fischer", "Wall St"),
    ]
    # A row already listed in full is named by its rank there, not repeated.
    by_id = {r["id"]: r for r in out["rows"]}
    for b in top:
        if b["id"] in by_id:
            assert set(b) == {"id", "name", "same_as_row", "source"} and by_id[b["id"]]["rank"] == b["same_as_row"]
    top = [by_id.get(b["id"], b) if "same_as_row" in b else b for b in top]
    first = next(b for b in top if b["name"] == "Dana Whitfield")
    assert first["return_vs_sp500"]["avg_13_week_return_above_sp500_pct"] == 14.2
    assert first["right"] + first["close"] + first["wrong"] == first["scored_calls"] == 120
    assert first["eidolum_url"].startswith("https://www.eidolum.com/")
    assert out["ranked_on"] == "return_on_up_calls"

    # Ranked by accuracy when asked, or when the return ranking is not there.
    out = data(await call(_board_api(seen), "eidolum_leaderboard", {"sort": "accuracy"}))
    assert out["ranked_on"] == "accuracy"
    out = data(await call(_board_api(seen, by_return=False), "eidolum_leaderboard", {}))
    assert out["ranked_on"] == "accuracy"

    # A YouTube-only board lists its proven YouTube records.
    body = [r for r in _board_body() if r["platform"] == "youtube"]
    out = data(await call(FakeAPI({"/api/leaderboard": (200, body)}), "eidolum_leaderboard",
                          {"source": "youtube"}))
    assert out["card_top"] and {b["source"] for b in out["card_top"]} == {"YouTube"}


def test_leaderboard_card_lists_proven_records_from_every_source():
    from eidolum_mcp.card import CARD_HTML

    assert "d.card_top" in CARD_HTML and "var BOARD_ROWS = 5;" in CARD_HTML
    assert "else if (Array.isArray(d.rows) && d.filters && d.ranked_on) renderBoard(d);" in CARD_HTML
    assert "This card lists Wall St analysts only." not in CARD_HTML
    # No title says Wall St unless Wall St was asked for, and none names the S&P 500.
    assert 'var title = onReturn ? (down ? cap(who) + " best at calling a fall" : "Top " + who)' in CARD_HTML
    assert "beat the S&P 500 most" not in CARD_HTML.split("function renderBoard")[1].split("function ")[0]


# ── found by the wide live sweep (December 2026) ────────────────────────────


async def test_leaderboard_card_labels_a_youtube_or_x_board_with_that_source():
    """A board asked for YouTube counts YouTube calls only, also for a firm
    whose profile says Wall St (a bank's channel): the card labels it YouTube."""
    for source, word in (("youtube", "YouTube"), ("x", "X")):
        out = data(await call(_board_api([]), "eidolum_leaderboard", {"source": source}))
        assert any(r["source"] == "Wall St" for r in out["rows"])  # the rows still say what they are
        assert out["card_top"] and {b["source"] for b in out["card_top"]} == {word}
    out = data(await call(_board_api([]), "eidolum_leaderboard", {"source": "wallst"}))
    assert [b["source"] for b in out["card_top"]] == ["Wall St"] * 4  # the 4 proven Wall St records
    from eidolum_mcp.card import CARD_HTML

    assert "var listed = Array.isArray(d.card_top) ? d.card_top : [];" in CARD_HTML


def test_leaderboard_card_says_down_calls_whatever_the_ranking():
    from eidolum_mcp.card import CARD_HTML

    # The title says "a fall" on a return board; an accuracy board says it in the subtitle.
    assert "best at calling a fall" in CARD_HTML
    assert 'if (!onReturn && f.direction === "down") title += " on calls to fall";' in CARD_HTML


async def test_check_call_on_a_symbol_nobody_called_is_an_error():
    """The API answers "0 calls" for any symbol, real or not. A symbol with no
    calls from anyone is most likely a typo, so it is an error, not a card."""
    empty = {"forecaster_id": 1106, "ticker": "ZZZZQ", "calls": [],
             "on_ticker": {"scored": 0, "right": 0, "close": 0, "wrong": 0, "accuracy": None, "open": 0}}
    api = FakeAPI({"/api/forecaster/1106/on-ticker/ZZZZQ": (200, empty)})
    res = await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "ZZZZQ"})
    assert res.is_error and "no calls on 'ZZZZQ'" in res.content[0].text
    # A real stock the forecaster never called still gets its answer.
    api = FakeAPI({"/api/forecaster/1106/on-ticker/AAPL": (200, dict(empty, ticker="AAPL"))})
    out = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "AAPL"}))
    assert out["on_this_stock"]["scored_calls"] == 0 and out["stock"]["ticker"] == "AAPL"


async def test_search_puts_real_name_matches_first():
    """The API also matches inside words and handles. Names that start with
    what was typed come first; nothing is dropped."""
    def row(i, name, scored):
        return {"id": i, "name": name, "platform": "institutional", "scored_predictions": scored}
    rows = [row(1, "Pat Newsletter", 900), row(2, "CG Subsidiary Holdings", 400), row(3, "UBS Group AG", 42),
            row(4, "UBS", 9000)]
    api = FakeAPI({"/api/analysts": (200, rows)})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "ubs"}))
    assert [m["name"] for m in out["matches"]] == [
        "UBS", "UBS Group AG", "Pat Newsletter", "CG Subsidiary Holdings"]
    # "did you mean" on a call check lists only the names that start with it
    api.routes["/api/forecaster/4"] = (200, dict(fx("forecaster"), id=4, name="UBS"))
    api.routes["/api/forecaster/4/on-ticker/AAPL"] = (200, fx("on_ticker"))
    out = data(await call(api, "eidolum_check_call", {"forecaster": "ubs", "ticker": "AAPL"}))
    assert out["forecaster"]["name"] == "UBS"
    assert [m["name"] for m in out["other_matches"]] == ["UBS Group AG"]


async def test_one_retry_when_the_api_times_out_on_its_side():
    """A slow query gets HTTP 504 from the API and is usually fast the second
    time. One retry; a second failure is reported as before."""
    seen = []

    def flaky(request):
        seen.append(request.url.path)
        return (504, {"detail": "timeout"}) if len(seen) == 1 else (200, fx("leaderboard"))

    api = FakeAPI({"/api/leaderboard": flaky})
    out = data(await call(api, "eidolum_leaderboard", {"sector": "Energy", "sort": "accuracy"}))
    assert len(seen) == 2 and out["rows"]

    api = FakeAPI({"/api/leaderboard": (504, {"detail": "timeout"})})
    res = await call(api, "eidolum_leaderboard", {})
    assert res.is_error and "HTTP 504" in res.content[0].text
    assert len(api.requests) == 2


def test_cards_do_not_overstate_thin_or_missing_records():
    from eidolum_mcp.card import CARD_HTML

    # No big headline accuracy on fewer than 10 calls.
    assert "if (career.scored_calls >= 10) {" in CARD_HTML
    # A comparison where neither side has calls says so instead of "few calls".
    assert "so there is nothing to compare here." in CARD_HTML and "if (!none) {" in CARD_HTML
    assert '(sampleFlag(acc.scored_calls) ? ", " + sampleFlag(acc.scored_calls) : "")' in CARD_HTML
    # A thin record gets a plain verdict, never a warning to weigh (2026-12-16):
    # no "small sample" or "too few to judge" mark on any card.
    assert "small\\u00A0sample" not in CARD_HTML and "too\\u00A0few\\u00A0to\\u00A0judge" not in CARD_HTML
    assert 'n < STRONG_MIN ? "not\\u00A0proven\\u00A0yet"' in CARD_HTML
    assert "function recordVerdict(scored, accPct, upCalls, abovePct)" in CARD_HTML
    # No card folds its meaning under "How to read this" (Nimrod, 2026-12-16:
    # clear enough that it does not need to exist).
    assert "How to read this" not in CARD_HTML and "function how(" not in CARD_HTML
    # Call counts are written with thousands separators.
    assert 'function calls(n, what) { return fmt(n) + " " +' in CARD_HTML


# ── a card for every kind of question ───────────────────────────────────────


async def test_checked_lately_card_gets_wall_st_numbers_with_their_source():
    """The card draws the Wall St total, the Wall St names and the latest Wall
    St results, so each of those rows must say where it comes from."""
    out = data(await call(FakeAPI(), "eidolum_recently_scored"))
    wall = [r for r in out["by_source"] if r["source"] == "Wall St"]
    assert [(r["calls_checked"], r["right"], r["close"], r["wrong"]) for r in wall] == [(412, 180, 60, 172)]
    assert [(f["name"], f["source"]) for f in out["most_right_in_period"]] == [
        ("Nathan Race", "Wall St"), ("Big Bank", "Wall St"), ("The Swedish Investor", "YouTube"),
    ]
    assert [(c["ticker"], c["source"]) for c in out["latest_checked_calls"]] == [
        ("NVDA", "Wall St"), ("TSLA", "YouTube"), ("AAPL", "Wall St"), ("BTC", "X"),
    ]
    # Asked for Wall St alone, the total sits in `checked` and there is no split.
    one = data(await call(FakeAPI(), "eidolum_recently_scored", {"source": "wallst"}))
    assert one["source"] == "Wall St" and "by_source" not in one
    assert one["checked"]["calls_checked"] == 412


def test_checked_lately_card_lists_wall_st_only():
    from eidolum_mcp.card import CARD_HTML

    # One rule for the total, the names and the latest results.
    assert 'wall = function (x) { return x && x.source === "Wall St"; }' in CARD_HTML
    assert "d.by_source.filter(wall)[0]" in CARD_HTML
    assert "return wall(b) && b.name && isNum(tb.accuracy_pct) && tb.scored_calls >= RECENT_MIN;" in CARD_HTML
    assert "return wall(c) && c.ticker && c.result;" in CARD_HTML
    # Asked for YouTube or X alone, the card says so instead of ranking them.
    assert "This card lists Wall St calls only. The full list is in the answer." in CARD_HTML
    assert "else if (d.period && d.checked && Array.isArray(d.latest_checked_calls)) renderRecent(d);" in CARD_HTML


async def test_search_card_gets_the_query_and_every_match():
    out = data(await call(FakeAPI(), "eidolum_search_forecasters", {"query": "miller"}))
    assert out["query"] == "miller"
    assert [(m["name"], m["source"], m["scored_calls"]) for m in out["matches"]] == [
        ("Miller Tabak", "Wall St", 310), ("Mark Miller", "Wall St", 89),
    ]


def test_search_card_shows_only_when_the_search_is_the_answer():
    from eidolum_mcp.card import CARD_HTML

    # One match, or a match with exactly the asked name, is a step on the way
    # to a profile: no card, so it never sits on top of the profile card.
    # "The asked name" is what was typed or the spelling that found the matches
    # ('J.P. Morgan' found as 'jp morgan' is the same name as 'JP Morgan').
    assert "var asked = [plain(d.query), plain(d.searched_as)].filter(Boolean);" in CARD_HTML
    # A single near name (no exact match) still gets its card (GR7).
    assert ("if ((m.length < 2 && d.no_exact_match !== true) || m.some(function (x) { return asked.indexOf(plain(x.name)) >= 0; })) return;"
            in CARD_HTML)
    assert 'else if (Array.isArray(d.matches) && typeof d.query === "string") renderSearch(d);' in CARD_HTML
    # A record on few calls is flagged on the card too.
    assert 'sampleFlag(n) || null].filter(Boolean)' in CARD_HTML


async def test_overview_card_draws_with_or_without_the_freshness_dates():
    from eidolum_mcp.card import CARD_HTML

    out = data(await call(FakeAPI(), "eidolum_overview"))
    assert (out["forecasters_tracked"], out["calls_tracked"], out["calls_scored"]) == (5867, 577216, 467769)
    assert [f["source"] for f in out["data_freshness"]] == ["Wall St", "YouTube", "X"]
    assert "else if (isNum(d.forecasters_tracked) && isNum(d.calls_tracked)) renderOverview(d);" in CARD_HTML
    assert "(Array.isArray(d.data_freshness) ? d.data_freshness : [])" in CARD_HTML
    # A source that is behind is marked, and a collection gap is spelled out.
    assert 'f.is_current === false ? "⚠ behind" : null' in CARD_HTML
    assert "it does not mean nobody made them." in CARD_HTML


def test_scorecard_page_is_self_contained():
    import re

    from eidolum_mcp.card import CARD_HTML

    # No network: nothing is loaded or sent anywhere. The only addresses in the
    # page are eidolum.com and the plug-in's own request page (Part I3), used to
    # check a link before asking the app to open it. The SVG namespace of the
    # inline logo is a name, not an address that is loaded.
    urls = set(re.findall(r"https?://[^\s\"'<>)]+", CARD_HTML)) - {"http://www.w3.org/2000/svg"}
    assert urls == {"https://www.eidolum.com", "https://mcp.eidolum.com/request#"}
    # The brand font travels inside the page: every url() is a data: font.
    fonts = re.findall(r"url\(([^)]*)\)", CARD_HTML)
    assert len(fonts) == 3 and all(f.startswith("data:font/woff2;base64,") for f in fonts)
    lowered = re.sub(r"url\(data:font/woff2;base64,[^)]*\)", "", CARD_HTML).lower()
    for banned in ("fetch(", "xmlhttprequest", "websocket", "<img", "<link", "src=", "@import",
                   "url(", "innerhtml", "document.write", "eval(", "localstorage", "cookie"):
        assert banned not in lowered, banned
    # Opening a link goes through the host app, and only for eidolum.com.
    assert "ui/open-link" in CARD_HTML and "url.indexOf(SITE + \"/\") === 0" in CARD_HTML
    assert_no_leaks({"page": CARD_HTML.replace("https://www.eidolum.com", "").replace("http://www.w3.org/2000/svg", "").replace("https://mcp.eidolum.com/request#", "")})


async def test_tool_answers_are_the_same_with_or_without_the_scorecard():
    # The card only draws what the tool already returned; the result carries
    # both text (for the assistant) and structured data (for the card).
    r = await call(FakeAPI(), "eidolum_get_forecaster", {"forecaster": "1106"})
    assert r.structured_content["forecaster"]["id"] == 1106
    # Part C: the text is written from the same answer (modeltext.py).
    from eidolum_mcp import modeltext

    assert r.content[0].text == modeltext.render(r.structured_content)


async def test_summary_flags_partial_two_year_count():
    out = shape.forecaster_summary(
        "Goldman Sachs",
        {
            "career": {"scored_calls": 100, "right": 50, "close": 0, "wrong": 50, "accuracy_pct": 50.0},
            "last_2_years": {"scored_calls": 470, "accuracy_pct": 41.8, "coverage_note": "x"},
        },
        None,
        None,
    )
    assert "470 calls (counted from their most recent scored calls only" in out


# ── deep pass: odd spellings, limits and names ──────────────────────────────


async def test_call_check_finds_the_stock_under_its_stored_spelling():
    """'BTC-USD' and 'BRK/B' are stored as 'BTC' and 'BRK.B'. The call check
    looks the stock up the way the stock tool does, not as typed."""
    rec = {"forecaster_id": 1106, "ticker": "BTC", "calls": [],
           "on_ticker": {"scored": 12, "right": 6, "close": 2, "wrong": 4, "accuracy": 58.3, "open": 1}}
    api = FakeAPI({
        "/api/asset/BTC/consensus": (200, dict(fx("consensus"), ticker="BTC")),
        "/api/forecaster/1106/on-ticker/BTC": (200, rec),
    })
    out = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "btc-usd"}))
    assert out["stock"]["ticker"] == "BTC" and out["on_this_stock"]["scored_calls"] == 12
    api = FakeAPI({
        "/api/asset/BRK.B/consensus": (200, dict(fx("consensus"), ticker="BRK.B")),
        "/api/forecaster/1106/on-ticker/BRK.B": (200, dict(rec, ticker="BRK.B")),
    })
    for typed in ("BRK/B", "brk-b", "$BRK.B"):
        out = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": typed}))
        assert out["stock"]["ticker"] == "BRK.B" and out["on_this_stock"]["scored_calls"] == 12, typed


async def test_profile_by_a_name_that_is_not_a_slug():
    """A full name with dots or an ampersand is not a profile slug. It is
    looked up by name, like the call check does, instead of being refused."""
    rows = [{"id": 1106, "name": "N.R. Race & Co.", "platform": "institutional", "scored_predictions": 51},
            {"id": 8188, "name": "N.R. Race Partners", "platform": "institutional", "scored_predictions": 9}]
    api = FakeAPI({"/api/analysts": (200, rows)})
    out = data(await call(api, "eidolum_get_forecaster", {"forecaster": "N.R. Race & Co."}))
    assert out["forecaster"]["id"] == 1106 and "other_matches" not in out
    # Part of a name picks the first name that starts with it and offers the other.
    out = data(await call(api, "eidolum_get_forecaster", {"forecaster": "N.R. Race"}))
    assert out["forecaster"]["id"] == 1106
    assert [m["id"] for m in out["other_matches"]] == [8188]
    # A slug that matches nothing is tried as a name too; no match is still an error.
    res = await call(FakeAPI({"/api/analysts": (200, [])}), "eidolum_get_forecaster", {"forecaster": "no such person"})
    assert res.is_error and "eidolum_search_forecasters" in res.content[0].text


async def test_leaderboard_says_when_a_word_is_narrower_than_the_sector():
    """'chips' or 'oil' is answered with the whole sector, and the answer says so."""
    out = data(await call(FakeAPI(), "eidolum_leaderboard", {"sector": "oil & gas"}))
    assert out["filters"]["sector"] == "Energy" and "'oil & gas' is counted as Energy" in out["sector_note"]
    out = data(await call(FakeAPI(), "eidolum_leaderboard", {"sector": "the tech sector"}))
    assert out["filters"]["sector"] == "Technology" and "sector_note" not in out
    from eidolum_mcp.card import CARD_HTML

    assert "d.sector_note, d.list_note]" in CARD_HTML


async def test_leaderboard_period_before_the_first_year_is_an_error():
    api = FakeAPI()
    res = await call(api, "eidolum_leaderboard", {"date_from": "1990-01-01", "date_to": "1999-12-31"})
    assert res.is_error and "before 2000" in res.content[0].text and api.requests == []


async def test_compare_with_an_id_that_does_not_exist_says_so():
    res = await call(FakeAPI(), "eidolum_compare", {"first": "1106", "second": "99999999"})
    assert res.is_error and "No forecaster with id 99999999" in res.content[0].text


async def test_watchlist_checks_ten_and_names_the_rest():
    """More than 10 names is not an error: the first 10 are checked and the
    rest are listed. Two spellings of one forecaster make one row."""
    names = ["1106", " 1106 ", "8188"] + [f"nobody {i}" for i in range(11)]
    api = FakeAPI({"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_watchlist", {"forecasters": names}))
    assert [f["forecaster"]["id"] for f in out["forecasters"]] == [1106, 8188]
    assert len(out["not_found"]) == 8 and out["not_checked"] == ["nobody 8", "nobody 9", "nobody 10"]
    from eidolum_mcp.card import CARD_HTML

    assert "nobody 10" in out["summary"] and "d.not_checked" in CARD_HTML
    # The same forecaster by id and by name is one row.
    rows = [{"id": 1106, "name": "Nathan Race", "platform": "institutional", "scored_predictions": 51}]
    api = FakeAPI({"/api/analysts": (200, rows)})
    out = data(await call(api, "eidolum_watchlist", {"forecasters": ["1106", "Nathan Race"]}))
    assert len(out["forecasters"]) == 1 and out["summary"].startswith("Across 1 followed forecaster ")


def _name_api(listing: dict[str, list[dict[str, Any]]], seen: list[str] | None = None) -> FakeAPI:
    """A search that answers each spelling with its own rows, like the live one."""

    def route(request):
        q = request.url.params["q"]
        if seen is not None:
            seen.append(q)
        return 200, listing.get(q.lower(), [])

    return FakeAPI({"/api/analysts": route})


_BANK = {"id": 1106, "name": "JP Morgan", "platform": "institutional", "scored_predictions": 9000}
_TRUST = {"id": 8188, "name": "J.P. Morgan Trust Co.", "platform": "insider", "scored_predictions": 1}
_CITI = {"id": 1106, "name": "Citi", "platform": "institutional", "scored_predictions": 7000}
_CITI_INC = {"id": 8188, "name": "CITIGROUP INC", "platform": "insider", "scored_predictions": 0}


async def test_a_bank_is_found_under_the_spelling_people_type():
    """'J.P. Morgan' and 'Citigroup' are listed as 'JP Morgan' and 'Citi'. As
    typed, the search finds only a company known from insider filings. The
    plug-in tries the other spellings before it settles for that."""
    seen: list[str] = []
    api = _name_api({"j.p. morgan": [_TRUST], "jp morgan": [_BANK, _TRUST]}, seen)
    out = data(await call(api, "eidolum_search_forecasters", {"query": "J.P. Morgan"}))
    # The trust known only from insider filings is left out (and counted).
    assert [m["id"] for m in out["matches"]] == [1106] and out["searched_as"] == "jp morgan"
    assert out["insider_filers_left_out"] == 1
    assert seen == ["J.P. Morgan", "jp morgan"]
    api = _name_api({"citigroup": [_CITI_INC], "citi": [_CITI_INC, _CITI]})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "Citigroup"}))
    assert out["matches"][0]["id"] == 1106 and out["searched_as"] == "citi"
    # A firm's legal tail is dropped when the full name finds nothing.
    api = _name_api({"keybanc": [dict(_BANK, name="KeyBanc")]})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "KeyBanc Capital Markets"}))
    assert out["matches"][0]["name"] == "KeyBanc" and out["searched_as"] == "keybanc"
    api = _name_api({"stifel": [dict(_BANK, name="Stifel")]})
    out = data(await call(api, "eidolum_get_forecaster", {"forecaster": "Stifel Nicolaus & Co."}))
    assert out["forecaster"]["id"] == 1106
    # Another spelling that finds only names with the letters inside them is no match.
    inside = {"id": 8188, "name": "Linda Bolton", "platform": "institutional", "scored_predictions": 9}
    out = data(await call(_name_api({"a b": [inside]}), "eidolum_search_forecasters", {"query": "a&b"}))
    assert out["matches"] == [] and "searched_as" not in out
    # A record typed by its exact name is that record, filing entity or not.
    group = {"id": 8188, "name": "UBS Group AG", "platform": "insider", "scored_predictions": 42}
    api = _name_api({"ubs group ag": [group], "ubs": [dict(_BANK, name="UBS")]})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "UBS Group AG"}))
    assert [m["id"] for m in out["matches"]] == [8188] and "searched_as" not in out
    # A name that is found as typed is asked once and says nothing about spelling.
    seen.clear()
    api = _name_api({"jp morgan": [_BANK]}, seen)
    out = data(await call(api, "eidolum_search_forecasters", {"query": "JP Morgan"}))
    assert seen == ["JP Morgan"] and "searched_as" not in out


async def test_a_named_forecaster_is_the_bank_not_a_filing_of_the_same_name():
    """Call check, compare and watchlist pick the bank people mean."""
    listing = {"citigroup": [_CITI_INC], "citi": [_CITI_INC, _CITI]}
    out = data(await call(_name_api(listing), "eidolum_check_call", {"forecaster": "Citigroup", "ticker": "WAL"}))
    assert out["forecaster"]["id"] == 1106
    out = data(await call(_name_api(listing), "eidolum_watchlist", {"forecasters": ["Citigroup"]}))
    assert [f["forecaster"]["id"] for f in out["forecasters"]] == [1106]
    # The filing entity is still reachable by its id, and is the pick when it
    # is the only thing by that name.
    from eidolum_mcp.server import _pick_match

    assert _pick_match("citigroup", [_CITI_INC])["id"] == 8188
    assert _pick_match("citi", [_CITI_INC, _CITI])["id"] == 1106


async def test_a_person_is_never_swapped_for_someone_with_the_same_first_name():
    """The first word alone widens a search list, never the pick of one forecaster."""
    seen: list[str] = []
    other = {"id": 8188, "name": "Daniel Ives", "platform": "institutional", "scored_predictions": 300}
    api = _name_api({"daniel": [other]}, seen)
    res = await call(api, "eidolum_check_call", {"forecaster": "Daniel Smithson", "ticker": "WAL"})
    # Never the answer (G3): the first word may widen the look only to name
    # near names, and they are named as other people.
    assert res.is_error
    text = res.content[0].text
    # GR6: a shared first word is not near, so no near names either.
    assert "No one by that name in Eidolum." in text and "Daniel Ives" not in text
    out = data(await call(api, "eidolum_search_forecasters", {"query": "Daniel Smithson"}))
    assert out["matches"] == [] and "searched_as" not in out


def test_checked_lately_lists_who_was_right_most_first():
    """'Most right' is most right calls, whatever order the API sends."""
    rows = [
        {"forecaster_id": 1, "name": "A", "source": "wallst", "scored": 6, "right": 2, "close": 4, "wrong": 0, "accuracy": 66.7},
        {"forecaster_id": 2, "name": "B", "source": "wallst", "scored": 5, "right": 5, "close": 0, "wrong": 0, "accuracy": 100.0},
        {"forecaster_id": 3, "name": "C", "source": "wallst", "scored": 9, "right": 5, "close": 0, "wrong": 4, "accuracy": 55.6},
    ]
    out = shape.recently_checked({"scored": {"forecasters": rows}}, None, 10, None)
    assert [f["name"] for f in out["most_right_in_period"]] == ["B", "C", "A"]


def test_a_lag_behind_the_market_is_not_a_bad_percentage():
    """How far a stock lagged the S&P 500 is negative by design."""
    from quality.invariants import problems

    assert problems({"avg_13_week_lag_of_stock_vs_sp500_pct": -4.2}) == []
    assert problems({"accuracy_pct": -4.2}) != []


def test_stock_card_says_hold_when_every_call_was_a_hold():
    from eidolum_mcp.card import CARD_HTML

    assert 'isNum(cc.up_pct) && !cc.up && !cc.down && cc.neutral ? "all hold"' in CARD_HTML


# --- Round 3: the same fact reads the same in every tool -------------------


async def test_period_board_does_not_claim_nobody_has_open_calls():
    """In a period the API counts only calls checked inside it, so its
    open-call count is always 0. The 2-year board keeps the real count."""
    seen: list = []
    in_year = data(await call(_board_api(seen), "eidolum_leaderboard", {"year": 2025, "limit": 3}))
    assert in_year["rows"] and all("open_calls" not in r for r in in_year["rows"])
    plain = data(await call(_board_api(seen), "eidolum_leaderboard", {"limit": 3}))
    assert [r["open_calls"] for r in plain["rows"]] == [3, 3, 3]


async def test_a_sector_is_spelled_one_way_in_every_tool():
    """The stock page says "Cryptocurrency" where the rest of the API says
    "Crypto": the stock tool and the call check must name one sector."""
    coin = {**fx("consensus"), "ticker": "BTC", "company_name": "Bitcoin", "sector": "Cryptocurrency"}
    api = FakeAPI({
        "/api/asset/BTC/consensus": (200, coin),
        "/api/forecaster/1106/on-ticker/BTC": (200, {**fx("on_ticker"), "ticker": "BTC", "sector": None}),
    })
    stock = data(await call(api, "eidolum_ticker_calls", {"ticker": "BTC"}))
    check = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "BTC"}))
    assert stock["sector"] == "Crypto" and check["stock"]["sector"] == "Crypto"
    assert shape.sector_label("technology") == "Technology"
    # A name that is not one of Eidolum's sectors is passed through, not guessed.
    assert shape.sector_label("AIRCRAFT ENGINES & ENGINE PARTS") == "AIRCRAFT ENGINES & ENGINE PARTS"
    assert shape.sector_label(None) is None and shape.sector_label("  ") is None


async def test_leaderboard_link_opens_the_same_board_on_the_site():
    out = data(await call(FakeAPI(), "eidolum_leaderboard", {
        "source": "wallst", "sector": "chips", "timeframe": "long", "direction": "down", "sort": "accuracy"}))
    assert out["eidolum_url"] == (
        "https://www.eidolum.com/leaderboard"
        "?metric=hit_rate&source=wallst&sector=Technology&direction=bearish&timeframe=long")
    shape.assert_safe(out)
    plain = data(await call(FakeAPI(), "eidolum_leaderboard", {}))
    assert plain["eidolum_url"] == "https://www.eidolum.com/leaderboard"
    assert shape.board_url(sector="Real Estate") == "https://www.eidolum.com/leaderboard?sector=Real+Estate"


def test_card_never_prints_a_missing_value():
    """Found by drawing 4,154 damaged copies of real answers: a missing
    field leaves its line out instead of printing "undefined" or "null"."""
    from eidolum_mcp.card import CARD_HTML

    assert 'typeof same.direction === "string" && same.direction' in CARD_HTML
    assert 'typeof sec.sector === "string" && sec.sector' in CARD_HTML
    assert 'var T = s.ticker || "this stock";' in CARD_HTML
    assert "per.label || (per.from && per.to)" in CARD_HTML
    assert "Array.isArray(f.thin_coverage_months)" in CARD_HTML
    # A long name with no spaces wraps inside the card instead of widening it.
    assert "max-width: 560px; overflow-wrap: anywhere; }" in CARD_HTML


# ── 30 checked calls on filtered accuracy lists (December 2026) ─────────────


async def test_accuracy_list_says_which_minimum_it_used():
    """A filtered accuracy list counts forecasters with 30+ checked calls; when
    fewer than 10 reach that, the API goes to 20 or 10 and says so. The answer
    carries the minimum and the API's sentence, and the card shows it."""
    seen: list = []
    rows = [{**r, "min_calls": 20, "min_calls_note": "Few forecasters have 30+ checked "
             "calls here, so this list includes records with 20+."} for r in fx("leaderboard")]
    api = FakeAPI({"/api/leaderboard": lambda req: (seen.append(dict(req.url.params)) or 200, rows)})
    out = data(await call(api, "eidolum_leaderboard", {"sector": "energy", "sort": "accuracy"}))
    assert_no_leaks(out)
    assert out["min_checked_calls"] == 20 and "20+" in out["list_note"]
    assert "min_predictions" not in seen[0]

    # A full list at 30 has no note; an older API without the field adds neither.
    full = [{**r, "min_calls": 30, "min_calls_note": None} for r in fx("leaderboard")]
    out = data(await call(FakeAPI({"/api/leaderboard": (200, full)}), "eidolum_leaderboard",
                          {"sector": "tech", "sort": "accuracy"}))
    assert out["min_checked_calls"] == 30 and "list_note" not in out
    out = data(await call(FakeAPI({"/api/leaderboard": (200, fx("leaderboard"))}),
                          "eidolum_leaderboard", {"sector": "tech", "sort": "accuracy"}))
    assert "min_checked_calls" not in out and "list_note" not in out

    from eidolum_mcp.card import CARD_HTML

    assert "d.sector_note, d.list_note]" in CARD_HTML  # the list note is shown on the card, not folded


async def test_accuracy_list_can_ask_for_short_records():
    seen: list = []
    api = FakeAPI({"/api/leaderboard": lambda req: (seen.append(dict(req.url.params)) or 200,
                                                    fx("leaderboard"))})
    await call(api, "eidolum_leaderboard", {"sector": "tech", "sort": "accuracy", "min_calls": 10})
    assert seen[-1]["min_predictions"] == "10"
    # The market-beating ranking has its own minimum: 30 up calls, whatever was asked.
    await call(api, "eidolum_leaderboard", {"sector": "tech", "min_calls": 10})
    assert seen[-1]["min_predictions"] == "30"
    res = await call(api, "eidolum_leaderboard", {"min_calls": 5})
    assert res.is_error


async def test_period_accuracy_note_names_the_minimum_used():
    body = [{**r, "min_calls": 30, "min_calls_note": None} for r in _board_body(("2025-01-01", "2025-12-31"))]
    out = data(await call(FakeAPI({"/api/leaderboard": (200, body)}), "eidolum_leaderboard",
                          {"year": 2025, "sort": "accuracy"}))
    assert "at least 30 checked calls in the period" in out["filter_note"]


# ── one stock: 10 calls, 5 on a thinly covered stock (December 2026) ────────


async def test_ticker_list_follows_the_api_step_down_to_five():
    body = fx("consensus")
    body["top_min_used"] = 5
    body["top_min_note"] = ("Few forecasters have 10+ checked calls on NVDA, "
                            "so this list includes records with 5+.")
    body["top_accurate_forecasters"] = [
        {"id": 1, "name": "Tiny Bank", "ticker_accuracy": 100, "ticker_predictions": 4},
        {"id": 2, "name": "Short Record", "ticker_accuracy": 71.4, "ticker_predictions": 7,
         "ticker_right": 5, "ticker_close": 0, "ticker_wrong": 2, "ranking": "shrunk_three_tier"},
    ]
    out = data(await call(FakeAPI({"/api/asset/NVDA/consensus": (200, body)}),
                          "eidolum_ticker_calls", {"ticker": "NVDA"}))
    assert_no_leaks(out)
    assert [b["name"] for b in out["most_accurate_on_this_ticker"]] == ["Short Record"]
    assert out["most_accurate_min_calls"] == 5
    assert "5+" in out["most_accurate_list_note"] and "5+" in out["most_accurate_note"]
    assert "not proven yet" in out["most_accurate_on_this_ticker"][0]["sample_warning"]
    # Never below 5, whatever an API says.
    body["top_min_used"] = 2
    out = data(await call(FakeAPI({"/api/asset/NVDA/consensus": (200, body)}),
                          "eidolum_ticker_calls", {"ticker": "NVDA"}))
    assert out["most_accurate_min_calls"] == 5
    from eidolum_mcp.card import CARD_HTML

    assert "(d.most_accurate_list_note ? \" \" + d.most_accurate_list_note : \"\")" in CARD_HTML


def test_one_stock_uses_the_stock_thresholds():
    from eidolum_mcp import evidence as ev

    assert ev.stock_sample_warning(12) is None
    assert "not proven yet" in ev.stock_sample_warning(7)
    assert "not proven yet" in ev.stock_sample_warning(3)
    assert shape._evidence_level(4) == "anecdote"
    assert shape._evidence_level(7) == "thin"
    assert shape._evidence_level(10) == "solid"


async def test_check_call_under_five_calls_on_the_stock_shows_counts_not_a_percent():
    on_ticker = fx("on_ticker")
    on_ticker["on_ticker"].update({"right": 2, "close": 0, "wrong": 1,
                                   "up": {"right": 2, "close": 0, "wrong": 1},
                                   "down": {"right": 0, "close": 0, "wrong": 0}})
    api = FakeAPI({"/api/forecaster/1106/on-ticker/WAL": (200, on_ticker)})
    out = data(await call(api, "eidolum_check_call",
                          {"forecaster": "1106", "ticker": "WAL", "direction": "up"}))
    here = out["on_this_stock"]
    assert (here["scored_calls"], here["right"]) == (3, 2)
    assert "accuracy_pct" not in here and "accuracy_pct" not in here["same_direction_calls"]
    assert "not proven yet" in here["sample_warning"]
    first = out["summary"].split("wrong")[0]
    assert "2 right, 0 close, 1 wrong." in out["summary"] and "%" not in first
    from eidolum_mcp.card import CARD_HTML

    # The card says "2 of 3 right". The stock the user asked about comes first
    # (critique 2026-12-15), then the sector and all stocks.
    assert '" of " + fmt(n) + " "' in CARD_HTML
    check = CARD_HTML[CARD_HTML.index("function renderCheck"):CARD_HTML.index("function openBtn")]
    assert check.index('hero.appendChild(el("b"') < check.index('row("All their calls on "') < check.index('row("All their calls, every stock"')


async def test_did_you_mean_leaves_out_insider_filers():
    """A call check on 'Goldman' offers other forecasters, not private people
    known only from insider filings ('GOLDMAN NEAL I')."""
    rows = [{"id": 1, "name": "Goldman Sachs", "platform": "institutional", "scored_predictions": 900},
            {"id": 2, "name": "GOLDMAN NEAL I", "platform": "insider", "scored_predictions": 2},
            {"id": 3, "name": "Ken Goldman", "platform": "institutional", "scored_predictions": 40}]
    api = FakeAPI({"/api/analysts": (200, rows)})
    api.routes["/api/forecaster/1"] = (200, dict(fx("forecaster"), id=1, name="Goldman Sachs"))
    api.routes["/api/forecaster/1/on-ticker/AAPL"] = (200, fx("on_ticker"))
    out = data(await call(api, "eidolum_check_call", {"forecaster": "goldman", "ticker": "AAPL"}))
    assert out["forecaster"]["name"] == "Goldman Sachs"
    assert all(m["id"] != 2 for m in out.get("other_matches", []))


async def test_leaderboard_card_lists_only_strong_records():
    """Nimrod, 2026-12-16: "people just want to know who to listen to". The
    card lists only strong records, with no verdict per row and no legend;
    the subtitle says it once, and "All sectors" is gone."""
    from eidolum_mcp.card import CARD_HTML

    out = data(await call(_board_api([]), "eidolum_leaderboard", {"source": "wallst"}))
    rows = {r["name"]: r for r in out["rows"]}
    assert rows["Dana Whitfield"]["record"] == "proven"
    assert rows["Priya Nair"]["record"] == "not_proven"
    assert "record" in out["how_to_read"] and "only proven records" in out["how_to_read"]["record"]
    assert "listenTo(b)" in CARD_HTML and "Proven records only: 30+ checked calls" in CARD_HTML
    assert '"All sectors"' not in CARD_HTML
    assert "Strong record = 30+" not in CARD_HTML
    assert 'var vl = el("div", "split")' not in CARD_HTML


def test_record_verdict_rule():
    from eidolum_mcp.shape import record_verdict

    assert record_verdict(41, 62.2, 43, 18.9) == "proven"
    assert record_verdict(18, 47.2, 34, 26.1) == "not_proven"  # Asiya Merchant, 2025 board
    assert record_verdict(266, 48.3, 92, 22.7) == "weak"
    assert record_verdict(80, 60, 17, 5.0) == "not_proven"
    assert record_verdict(80, 60, 40, -1.0) == "weak"
    assert record_verdict(80, 60, None, None) is None  # down board: no calls to rise to judge


def test_no_card_says_strong_record_or_lists_a_badge_per_name():
    """Nimrod, 2026-12-16: "what is strong record ... check it is gone
    everywhere". Lists that show only proven records say it once under the
    title; no card says "strong record"; top calls drops "say rise" and the
    "Also:" list."""
    import re

    from eidolum_mcp import shape
    from eidolum_mcp.card import CARD_HTML
    from eidolum_mcp.server import INSTRUCTIONS

    for text in (CARD_HTML, INSTRUCTIONS, shape.TOP_NOW_HOW_TO_READ, shape.PROVEN_RECORD,
                 shape.HOW_TO_READ["record"]):
        assert not re.search(r"strong(\\u00A0|\s)record", text, re.I)
    now = CARD_HTML.split("function renderNow(d)")[1].split("function render(d)")[0]
    assert '"badge"' not in now
    assert '"Also: "' not in now and '" say"' not in now
    # The bar is said once, in the small print (Nimrod, 2026-12-17).
    assert "expects a " in CARD_HTML and "Only forecasters with a proven record." not in CARD_HTML


def test_cards_drop_data_through_ask_and_period_subtitle():
    """Nimrod, 2026-12-16: "Data through ... really needed?", "and the Ask",
    "and In 2025". The date line shows only for a feed that is behind, the
    Ask chips are off, and an asked period sits in the board's title."""
    from eidolum_mcp.card import CARD_HTML

    assert "Data through" not in CARD_HTML
    assert "f.is_current === false" in CARD_HTML and "are not in yet." in CARD_HTML
    assert "var SHOW_ASKS = false;" in CARD_HTML
    assert '" in ") + per.label' in CARD_HTML and '"In " + per.label' not in CARD_HTML
    assert ': onReturn ? "Last 2 years" : "All years"' not in CARD_HTML


# ── one verdict on the whole record (Nimrod, 2026-12-16) ─────────────────────


def _whole(n, acc, up, above):
    from eidolum_mcp.shape import record_verdict

    return {"checked_calls": n, "accuracy_pct": acc, "up_calls_measured": up,
            "avg_13_week_return_above_sp500_pct": above,
            "record": record_verdict(n, acc, up, above)}


async def test_year_board_judges_the_whole_record_and_ranks_on_the_year():
    """Asiya Merchant had 18 checked calls inside 2025 but 74 over two years:
    the year decides the order, her whole record decides "proven". A row
    still needs 10+ checked calls in the year, and a whole record that is
    not proven stays off however good its year was."""
    def route(request):
        q = request.url.params
        body = _board_body((q["date_from"], q["date_to"]))
        for r in body:
            r["whole_record"] = _whole(150, 65.0, 80, 6.0)
        body[1].update(evaluated_predictions=18, scored_count=18, hits=12, nears=2, misses=4, accuracy_rate=72.2)  # Dana: short year
        body[4].update(evaluated_predictions=8, scored_count=8, hits=6, nears=0, misses=2)  # Omar: under 10 in the year
        body[5]["whole_record"] = _whole(25, 70.0, 20, 9.0)  # Lena: not proven over her whole history
        body[7]["whole_record"] = _whole(300, 47.0, 90, 3.0)  # Priya: weak whole record
        body[9]["whole_record"] = _whole(90, 60.0, 61, 4.0)  # Mia: 29 up calls in the year, proven overall
        return 200, body

    out = data(await call(FakeAPI({"/api/leaderboard": route}), "eidolum_leaderboard", {"year": 2025}))
    assert_no_leaks(out)
    by_id = {r["id"]: r for r in out["rows"]}
    top = [by_id.get(b["id"], b) if "same_as_row" in b else b for b in out["card_top"]]
    # Every source; Omar (under 10 in the year), Lena (not proven overall)
    # and Priya (weak overall) stay off however good their year was.
    assert [b["name"] for b in top] == [
        "Chip Channel", "Dana Whitfield", "Channel Two", "Semis Trader", "Channel Three",
    ]
    assert {r["name"]: r["record"] for r in out["rows"]}["Lena Fischer"] == "not_proven"
    assert {r["name"]: r["record"] for r in out["rows"]}["Priya Nair"] == "weak"
    # "Right overall" is the whole history's share, not the year's.
    dana = by_id[2]
    assert (dana["accuracy_pct"], dana["accuracy_whole_history_pct"]) == (72.2, 65.0)
    # Live 2026-12-16: "proven" next to "Only 18 scored calls: not proven yet".
    # The whole-history verdict is the only verdict on a row.
    assert "sample_warnings" not in dana and "not proven yet" not in json.dumps(dana)
    from eidolum_mcp.card import CARD_HTML

    assert 'Math.round(whole) + "% right overall"' in CARD_HTML
    # Without the whole history, a year's or a sector's own share is left out
    # rather than shown as "overall".
    assert '(typeof b.record === "string" || (!BOARD_SECTOR && !BOARD_PERIOD)) ? b.accuracy_pct : null' in CARD_HTML
    # The numbers behind the verdict stay inside the server.
    assert not any("_whole" in r for r in out["rows"]) and '"_whole"' not in json.dumps(out)


async def test_accuracy_board_verdict_is_the_whole_record():
    """Live 2026-12-16: Richard Davis (121 checked calls, 77% right) read
    "not proven" on the accuracy board because he made one call to rise in
    the last two years. The whole record decides it now."""
    body = _board_body(by_return=False)
    for r in body:
        r["whole_record"] = _whole(121, 77.3, 64, 3.1)
    out = data(await call(FakeAPI({"/api/leaderboard": (200, body)}), "eidolum_leaderboard",
                          {"sort": "accuracy"}))
    assert {r["record"] for r in out["rows"]} == {"proven"}


def test_profile_and_compare_carry_the_same_verdict():
    from eidolum_mcp import shape

    p = {"id": 7, "name": "X", "whole_record": _whole(31, 51.0, 12, 4.0),
         "prediction_counts": {"hits": 15, "nears": 2, "misses": 14}}
    got = shape.profile_record(p, {"career": {"scored_calls": 31, "accuracy_pct": 51.6}}, {})
    assert got == {"record": "not_proven", "record_why": "only 12 calls to rise with a 3-month result"}
    p["whole_record"] = _whole(31, 45.0, 40, 4.0)
    assert shape.profile_record(p, {}, {})["record_why"] == "right under half the time"
    # An older API without whole_record: the career numbers, same rule.
    del p["whole_record"]
    got = shape.profile_record(
        p, {"career": {"scored_calls": 40, "accuracy_pct": 60.0}},
        {"career": {"up_calls_measured": 35, "avg_13_week_return_above_sp500_pct": 2.0}})
    assert got == {"record": "proven"}


def test_one_question_one_board_call():
    """Live 2026-12-16 "which investor is most right" drew two leaderboard
    cards: the instructions now say once, default ranking."""
    from eidolum_mcp.card import CARD_HTML
    from eidolum_mcp.server import INSTRUCTIONS

    flat = " ".join(INSTRUCTIONS.split())
    assert "call eidolum_leaderboard ONCE" in flat and "one question, one board, one card" in flat
    assert '"who is most right / most accurate"' in flat
    # Cards show the server's verdict, and no second "not proven yet" under a
    # period row once the whole record has its verdict line.
    assert "function verdictOf(d, fallback)" in CARD_HTML
    assert CARD_HTML.count("NO_FLAG = true;") >= 4
    assert "right more than half" not in CARD_HTML and "right more than half" not in flat


def test_long_hunt_card_fixes():
    """Live sweep 2026-12-16 (238 cards drawn): "Technology stocks stocks"
    on every sector board, an Ask chip left on the compare card, the close
    rule said twice, and "not proven yet" lines that weigh one slice."""
    from eidolum_mcp.card import CARD_HTML

    assert 'where.push(sectorLabel(f.sector) + " stocks")' not in CARD_HTML
    assert "if (SHOW_ASKS && fa.name && fb.name && !none)" in CARD_HTML
    assert 'else if (HALF_SAID) txt = txt.replace("Accuracy counts a close call as half. ", "")' in CARD_HTML
    assert "each record here has fewer than 30 checked calls" not in CARD_HTML
    watch = CARD_HTML.split("function renderWatch(d) {", 1)[1][:600]
    assert "NO_FLAG = true;" in watch


def test_board_card_is_short_and_its_title_mirrors_the_question():
    """Nimrod, 2026-12-17: "still too much" (the title's "how much their
    stocks rose", the "Only forecasters..." and "Average for..." lines); the
    title should reflect the question briefly, a year only when asked. The
    meaning of the number moves to one line of small print."""
    from eidolum_mcp.card import CARD_HTML

    board = CARD_HTML.split("function renderBoard")[1].split("\n  function ")[0]
    for gone in ("how much their stocks rose", "Only forecasters with a proven record",
                 "Average for the stocks they said would rise", 'el("div", "lede"'):
        assert gone not in board, gone
    assert "card.appendChild(header(title));" in board  # no subtitle
    assert 'if (f.sector) title += " in " + f.sector;' in board
    assert "Average rise of the stocks they said would go up, 3 months after each call. " in board
    assert '"Longer records rank higher. "' in board
    assert "beat the S&P 500 most" not in board