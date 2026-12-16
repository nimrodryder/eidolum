"""How each call went, in its usage ping (2026-12-16): an outcome from a
closed list, the kind of input a tool could not use as typed, whether the
app draws cards, the plug-in's version, and, for a call that did not go
fine, its public arguments only. Plus the input those kinds name being read
the way it was meant (company names, Hebrew, loose dates)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from mcp.server.apps import EXTENSION_ID
from mcp.types import ClientCapabilities

from eidolum_mcp import __version__, shape, usage
from eidolum_mcp.client import EidolumClient
from eidolum_mcp.http_app import create_app
from tests.test_tools import FakeAPI, call, data

USAGE = "/api/mcp/usage"


def _api(**overrides: Any) -> FakeAPI:
    return FakeAPI({USAGE: (204, None), "/api/mcp/demand": (204, None), **overrides})


def _pings(api: FakeAPI) -> list[dict[str, Any]]:
    return [json.loads(r.content) for r in api.requests if r.method == "POST" and r.url.path == USAGE]


async def _one(api: FakeAPI, tool: str, args: dict[str, Any] | None = None) -> tuple[Any, dict[str, Any]]:
    res = await call(api, tool, args or {}, report_usage=True)
    pings = _pings(api)
    assert len(pings) == 1, pings
    return res, pings[0]


# ── outcome ─────────────────────────────────────────────────────────────────


async def test_a_good_call_is_ok_with_version_and_cards_and_no_case():
    res, p = await _one(_api(), "eidolum_get_forecaster", {"forecaster": "1106"})
    assert not res.is_error
    assert p["outcome"] == "ok"
    assert p["version"] == __version__
    assert p["cards"] in ("yes", "no", "unknown")
    assert "case" not in p and "input_kind" not in p and "test" not in p


async def test_no_matches_is_empty_and_keeps_no_typed_name():
    res, p = await _one(_api(**{"/api/analysts": (200, [])}), "eidolum_search_forecasters",
                        {"query": "Someone New"})
    assert not res.is_error
    assert p["outcome"] == "empty"
    assert p["case"] == {}
    assert "Someone" not in json.dumps(p)


async def test_unknown_stock_is_not_found_and_keeps_the_symbol():
    res, p = await _one(_api(), "eidolum_ticker_calls", {"ticker": "ZZZZQ"})
    assert res.is_error
    assert p["outcome"] == "not_found"
    assert p["case"]["ticker"] == "ZZZZQ"


async def test_forecaster_name_not_found_keeps_no_name():
    res, p = await _one(_api(**{"/api/analysts": (200, [])}), "eidolum_get_forecaster",
                        {"forecaster": "Someone New"})
    assert res.is_error
    assert p["outcome"] == "not_found"
    assert "forecaster" not in p.get("case", {})
    assert "Someone" not in json.dumps(p)


async def test_forecaster_id_not_found_keeps_the_id():
    res, p = await _one(_api(), "eidolum_get_forecaster", {"forecaster": "999999"})
    assert res.is_error and p["outcome"] == "not_found"
    assert p["case"]["forecaster"] == 999999


async def test_bad_arguments_are_bad_input():
    res, p = await _one(_api(), "eidolum_leaderboard", {"sector": "Underwater Basket Weaving"})
    assert res.is_error and p["outcome"] == "bad_input"
    assert "sector" not in p["case"]  # not a sector from the fixed list: free text, dropped


async def test_schema_violation_is_bad_input():
    res, p = await _one(_api(), "eidolum_leaderboard", {"limit": 999})
    assert res.is_error and p["outcome"] == "bad_input"


async def test_api_down_is_failed():
    res, p = await _one(_api(**{"/api/homepage-stats": (500, {}), "/api/activity/scored-summary": (500, {})}),
                        "eidolum_overview")
    assert res.is_error and p["outcome"] == "failed"


def test_outcome_order():
    n = usage.CallNote
    assert usage.outcome(n(), False, 0.2) == "ok"
    assert usage.outcome(n(), False, 6.0) == "slow"
    assert usage.outcome(n(empty=True), False, 6.0) == "empty"
    assert usage.outcome(n(not_found=True, empty=True), False, 0.1) == "not_found"
    assert usage.outcome(n(error="bad_input"), True, 0.1) == "bad_input"
    assert usage.outcome(n(error="unknown_tool"), True, 0.1) == "failed"
    assert usage.outcome(n(), True, 0.1) == "failed"
    assert set(usage.OUTCOMES) == {"ok", "empty", "not_found", "bad_input", "slow", "failed"}


async def test_slow_call_is_slow(monkeypatch):
    monkeypatch.setattr(usage, "SLOW_SECONDS", -1.0)
    _, p = await _one(_api(), "eidolum_overview")
    assert p["outcome"] == "slow"
    assert p["case"] == {}


async def test_unknown_tool_is_counted_without_its_name():
    api = _api()
    res = await call(api, "__verifymcp_auth_probe_123", {"x": "secret text"}, report_usage=True)
    assert res.is_error
    (p,) = _pings(api)
    assert p["tool"] == usage.UNKNOWN_TOOL
    assert "verifymcp" not in json.dumps(p) and "secret" not in json.dumps(p)
    assert "case" not in p


def test_public_case_keeps_only_closed_shape_values():
    case = usage.public_case({
        "ticker": "$nvda", "tickers": ["aapl", "Apple Inc", "אפל", "BRK.B"],
        "forecaster": "Goldman Sachs", "first": "1106", "second": 42,
        "forecasters": ["Meet Kevin", "77"], "sector": "tech", "year": 2025,
        "date_from": "2025-01-01", "date_to": "last week", "source": "youtube",
        "direction": "down", "days": 7, "limit": 10, "include_open": True,
        "query": "my question", "url": "https://youtu.be/abc", "min_calls": True,
    })
    assert case == {
        "ticker": "NVDA", "tickers": ["AAPL", "BRK.B"], "first": 1106, "second": 42,
        "forecasters": [77], "sector": "Technology", "year": 2025,
        "date_from": "2025-01-01", "source": "youtube", "direction": "down",
        "days": 7, "limit": 10, "include_open": True,
    }


def test_cards_reads_the_apps_capability():
    def ctx(caps):
        return SimpleNamespace(session=SimpleNamespace(client_capabilities=caps))

    assert usage.cards(ctx(None)) == "unknown"
    assert usage.cards(ctx(ClientCapabilities())) == "no"
    yes = ClientCapabilities(extensions={EXTENSION_ID: {"mimeTypes": ["text/html;profile=mcp-app"]}})
    assert usage.cards(ctx(yes)) == "yes"
    assert usage.cards(object()) == "unknown"


# ── input kinds, and reading them the way they were meant ───────────────────


async def test_company_name_is_read_as_its_symbol():
    api = _api(**{"/api/tickers/search": (200, [
        {"ticker": "AAPL", "name": "Apple Inc.", "match_type": "name"},
        {"ticker": "APLE", "name": "Apple Hospitality REIT", "match_type": "database"},
    ])})
    res, p = await _one(api, "eidolum_ticker_calls", {"ticker": "Apple"})
    out = data(res)
    assert out["read_as"] == "'Apple' was read as AAPL."
    assert p["outcome"] == "ok" and p["input_kind"] == "company_name"


async def test_hebrew_company_name_is_read_as_its_symbol():
    res, p = await _one(_api(), "eidolum_ticker_calls", {"ticker": "אפל"})
    out = data(res)
    assert "AAPL" in out["read_as"]
    assert p["input_kind"] == "hebrew"
    assert "אפל" not in json.dumps(p, ensure_ascii=False)  # Hebrew text is never sent


async def test_unknown_hebrew_is_bad_input_and_asks_for_english_letters():
    res, p = await _one(_api(), "eidolum_ticker_calls", {"ticker": "חברה לא ידועה"})
    assert res.is_error and "English letters" in res.content[0].text
    assert p["outcome"] == "bad_input" and p["input_kind"] == "hebrew"


async def test_theme_word_points_to_the_sector_tools():
    res, p = await _one(_api(), "eidolum_ticker_calls", {"ticker": "semiconductors"})
    assert res.is_error
    text = res.content[0].text
    assert "eidolum_top_calls_now" in text and "sector='Technology'" in text
    assert p["outcome"] == "bad_input" and p["input_kind"] == "theme_word"


async def test_index_fund_says_so():
    res, p = await _one(_api(), "eidolum_ticker_calls", {"ticker": "VOO"})
    assert res.is_error and "index fund" in res.content[0].text
    assert p["outcome"] == "not_found" and p["input_kind"] == "etf"
    assert p["case"] == {"ticker": "VOO"}  # only what was passed


async def test_portfolio_reads_names_and_counts_funds():
    api = _api(**{"/api/tickers/search": (200, [{"ticker": "AAPL", "name": "Apple Inc.", "match_type": "name"}])})
    res, p = await _one(api, "eidolum_portfolio_check", {"tickers": ["Apple", "VOO"]})
    out = data(res)
    assert [h["ticker"] for h in out["holdings"]] == ["AAPL", "VOO"]
    assert p["input_kind"] in ("company_name", "etf")


async def test_hebrew_forecaster_name_finds_the_firm():
    api = _api()
    res, p = await _one(api, "eidolum_search_forecasters", {"query": "גולדמן זאקס"})
    asked = [r.url.params.get("q") for r in api.requests if r.url.path == "/api/analysts"]
    assert asked[0] == "Goldman Sachs"
    assert p["input_kind"] == "hebrew"


def test_hebrew_sector_names():
    assert shape.normalize_sector("מניות טכנולוגיה") == "Technology"
    assert shape.normalize_sector("בנקים") == "Financial Services"
    assert shape.normalize_sector('נדל"ן') == "Real Estate"


async def test_loose_dates_are_read_and_counted():
    api = _api()
    res, p = await _one(api, "eidolum_leaderboard", {"date_from": "2025-03", "date_to": "2025/6"})
    assert not res.is_error, res.content
    q = next(r.url.params for r in api.requests if r.url.path == "/api/leaderboard")
    assert (q["date_from"], q["date_to"]) == ("2025-03-01", "2025-06-30")
    assert p["input_kind"] == "bad_date" and p["outcome"] == "ok"


async def test_a_date_that_cannot_be_read_is_bad_input():
    res, p = await _one(_api(), "eidolum_leaderboard", {"date_from": "2025-13-45"})
    assert res.is_error and p["outcome"] == "bad_input" and p["input_kind"] == "bad_date"


def test_pick_company_needs_a_clear_fit():
    rows = [{"ticker": "BAC", "name": "Bank of America Corporation", "match_type": "database"}]
    assert shape.pick_company("bank", rows) is None  # inside a name is not enough
    assert shape.pick_company("Bank of America", rows) == "BAC"
    assert shape.pick_company("nvidia corp", [{"ticker": "NVDA", "name": "NVIDIA Corporation"}]) == "NVDA"


# ── the hosted app's internal test address ──────────────────────────────────

HEADERS = {
    "content-type": "application/json",
    "accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-06-18",
    "user-agent": "Claude-User (claude.ai)",
}


@pytest.mark.parametrize("path,test", [("/mcp", None), ("/mcp-test", True)])
async def test_internal_test_address_is_counted_apart(path, test):
    api = _api()
    shared = EidolumClient(base_url="https://api.test", transport=httpx.MockTransport(api.handler))
    app = create_app(client_factory=lambda: shared, report_usage=True)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        r = await http.post(path, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": "eidolum_overview", "arguments": {}}},
                            headers=HEADERS)
        assert r.status_code == 200, r.text
        assert not r.json()["result"].get("isError")
    (p,) = _pings(api)
    assert p.get("test") is test
    assert p["mode"] == "hosted"
    await shared.aclose()
