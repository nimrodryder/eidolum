"""eidolum_watchlist and eidolum_compare, end to end against the fake API."""

from __future__ import annotations

import copy
from typing import Any

from eidolum_mcp import shape

from tests.test_tools import FakeAPI, assert_no_leaks, call, data, fx


def profile(fid: int, name: str, hits: int, nears: int, misses: int) -> dict[str, Any]:
    p = copy.deepcopy(fx("forecaster"))
    p.update(id=fid, name=name, predictions=[])
    p["prediction_counts"].update(hits=hits, nears=nears, misses=misses, pending=4)
    return p


def act_call(pid: int, ticker: str, direction: str, outcome: str, made: str, checked: str) -> dict[str, Any]:
    return {
        "id": pid, "ticker": ticker, "company_name": f"{ticker} Inc", "direction": direction,
        "outcome": outcome, "prediction_date": made + "T00:00:00",
        "evaluation_date": checked + "T00:00:00", "window_days": 90,
        # must never come out
        "target_price": 111.0, "source_url": "https://vendor.example/x",
    }


ACTIVITY_1142 = {
    "forecaster_id": 1142,
    "window": {"from": "2026-12-02", "to": "2026-12-09", "days": 7},
    "scored": {
        "scored": 3, "right": 2, "close": 0, "wrong": 1, "accuracy": 66.7,
        "calls": [
            act_call(1, "NVDA", "bullish", "hit", "2026-09-01", "2026-12-08"),
            act_call(2, "AMD", "bullish", "miss", "2026-09-02", "2026-12-05"),
            act_call(3, "NVDA", "bullish", "correct", "2026-06-01", "2026-12-04"),
        ],
    },
    "new_calls": {
        "count": 1, "up": 0, "down": 1,
        "calls": [act_call(4, "TSLA", "bearish", "pending", "2026-12-07", "2027-03-07")],
    },
    "last_call_date": "2026-12-07",
}

QUIET_9270 = {
    "forecaster_id": 9270,
    "window": {"from": "2026-12-02", "to": "2026-12-09", "days": 7},
    "scored": {"scored": 0, "right": 0, "close": 0, "wrong": 0, "accuracy": None, "calls": []},
    "new_calls": {"count": 0, "up": 0, "down": 0, "calls": []},
    "last_call_date": "2020-11-25",
}


def side(fid: int, right: int, close: int, wrong: int, n_up: int, alpha: float | None) -> dict[str, Any]:
    n = right + close + wrong
    return {
        "forecaster_id": fid,
        "record": {"scored": n, "right": right, "close": close, "wrong": wrong, "accuracy": None},
        "open": 5, "stocks_called": 40,
        "up_vs_sp500": {"calls": n_up, "avg_alpha": alpha},
        "direction_calls": 50, "direction_right_pct": 60.0, "always_up_pct": 55.0,
        "avg_return": 9.9,  # must never come out
    }


COMPARE = {
    "sector": "Technology",
    "a": side(1142, 40, 10, 30, 60, 2.5),
    "b": side(9270, 30, 5, 40, 50, -1.0),
    "shared": {
        "tickers": 12,
        "a": {"scored": 30, "right": 18, "close": 2, "wrong": 10, "accuracy": 63.3},
        "b": {"scored": 25, "right": 10, "close": 3, "wrong": 12, "accuracy": 46.0},
        "top": [
            {"ticker": "NVDA", "a": {"scored": 8, "right": 6, "close": 0, "wrong": 2},
             "b": {"scored": 6, "right": 2, "close": 1, "wrong": 3}},
        ],
    },
}


def api(**extra: Any) -> FakeAPI:
    routes = {
        "/api/forecaster/1142": (200, profile(1142, "Mark Miller", 41, 6, 42)),
        "/api/forecaster/9270": (200, profile(9270, "Miller Tabak", 170, 20, 120)),
        "/api/forecaster/1142/activity": (200, ACTIVITY_1142),
        "/api/forecaster/9270/activity": (200, QUIET_9270),
        "/api/forecasters/compare": (200, COMPARE),
    }
    routes.update(extra)
    return FakeAPI(routes)


# ── watchlist ───────────────────────────────────────────────────────────────


async def test_watchlist_lists_checked_and_new_calls():
    fake = api()
    out = data(await call(fake, "eidolum_watchlist", {"forecasters": ["Mark Miller", "Miller Tabak"]}))
    assert_no_leaks(out)
    assert out["period"] == {"from": "2026-12-02", "to": "2026-12-09", "days": 7}
    mm, mt = out["forecasters"]
    assert mm["forecaster"]["name"] == "Mark Miller" and mm["asked_for"] == "Mark Miller"
    assert (mm["checked"]["scored_calls"], mm["checked"]["right"], mm["checked"]["wrong"]) == (3, 2, 1)
    assert mm["checked"]["calls"][0] == {
        "ticker": "NVDA", "company": "NVDA Inc", "direction": "up", "result": "right",
        "call_date": "2026-09-01", "check_date": "2026-12-08", "window_days": 90,
        "eidolum_url": "https://www.eidolum.com/prediction/1",
        "seal": "sealed", "sealed_on": "2026-12-09", "sealed_before_check_day": False,
    }
    assert mm["new_calls"]["count"] == 1
    assert mm["new_calls"]["calls"][0]["direction"] == "down"
    assert "check_date" not in mm["new_calls"]["calls"][0]
    assert "Nothing checked" in mt["note"] and "2020-11-25" in mt["note"]
    s = out["summary"]
    assert "3 calls got a result (2 right, 0 close, 1 wrong)" in s
    assert "1 new call came in" in s
    assert "NVDA, AMD" in s and "TSLA" in s
    assert out["data_freshness"]  # from the scored-summary fixture
    # one activity request per forecaster, with the window
    acts = [r for r in fake.requests if r.url.path.endswith("/activity")]
    assert len(acts) == 2 and all(r.url.params["days"] == "7" for r in acts)


async def test_watchlist_ids_unknown_names_and_duplicates():
    fake = api()
    fake.routes["/api/analysts"] = lambda r: (200, fx("search") if "Miller" in r.url.params["q"] else [])
    out = data(await call(fake, "eidolum_watchlist", {"forecasters": ["1142", "Nobody Here", "1142 "], "days": 14}))
    assert [f["forecaster"]["id"] for f in out["forecasters"]] == [1142]
    assert out["not_found"] == ["Nobody Here"]
    assert "Not found in Eidolum: Nobody Here." in out["summary"]
    # an id is fetched for its name
    assert any(r.url.path == "/api/forecaster/1142" for r in fake.requests)


async def test_watchlist_activity_missing_is_not_fatal():
    fake = api(**{"/api/forecaster/9270/activity": (404, {"detail": "Not Found"})})
    out = data(await call(fake, "eidolum_watchlist", {"forecasters": ["Mark Miller", "Miller Tabak"]}))
    assert out["forecasters"][1]["note"] == "Their latest activity is not available right now."
    assert out["forecasters"][0]["checked"]["scored_calls"] == 3


async def test_watchlist_card_gets_counts_for_every_name_asked():
    """The watchlist card shows the forecasters the user named, whatever their
    source: per name the checked split, the new calls, or why there is nothing."""
    from eidolum_mcp.card import CARD_HTML

    fake = api()
    fake.routes["/api/analysts"] = lambda r: (200, fx("search") if "Miller" in r.url.params["q"] else [])
    out = data(await call(fake, "eidolum_watchlist", {"forecasters": ["Mark Miller", "Miller Tabak", "Nobody Here"]}))
    mm, mt = out["forecasters"]
    assert mm["forecaster"]["source"] == "Wall St"
    assert {k: mm["checked"][k] for k in ("scored_calls", "right", "close", "wrong")} == {
        "scored_calls": 3, "right": 2, "close": 0, "wrong": 1}
    assert {k: mm["new_calls"][k] for k in ("count", "up", "down")} == {"count": 1, "up": 0, "down": 1}
    assert mt["checked"]["scored_calls"] == 0 and mt["new_calls"]["count"] == 0 and mt["note"]
    assert out["not_found"] == ["Nobody Here"]
    assert "else if (d.period && Array.isArray(d.forecasters)) renderWatch(d);" in CARD_HTML
    assert '"Not found on Eidolum: " + missing.join(", ") + ". Try the full name or the firm."' in CARD_HTML
    assert "var WATCH_ROWS = 6;" in CARD_HTML


async def test_watchlist_nothing_found_is_an_error():
    fake = api(**{"/api/analysts": (200, [])})
    res = await call(fake, "eidolum_watchlist", {"forecasters": ["Nobody"]})
    assert res.is_error


async def test_watchlist_caps_list_length():
    res = await call(api(), "eidolum_watchlist", {"forecasters": [str(i) for i in range(11)]})
    assert res.is_error


# ── compare ─────────────────────────────────────────────────────────────────


async def test_compare_side_by_side_in_a_sector():
    fake = api()
    out = data(await call(fake, "eidolum_compare", {"first": "Mark Miller", "second": "Miller Tabak", "sector": "chips"}))
    assert_no_leaks(out)
    assert "avg_return" not in str(out)
    assert out["sector"] == "Technology"
    assert "'chips' is counted as Technology" in out["sector_note"]
    a, b = out["compared"]
    assert a["forecaster"]["name"] == "Mark Miller" and b["forecaster"]["name"] == "Miller Tabak"
    assert (a["accuracy"]["scored_calls"], a["accuracy"]["accuracy_pct"]) == (80, 56.3)
    assert b["accuracy"]["accuracy_pct"] == 43.3
    assert a["return_vs_sp500"] == {"up_calls_measured": 60, "avg_13_week_return_above_sp500_pct": 2.5, "period": "last_2_years"}
    assert a["vs_always_saying_up"]["edge_pts"] == 5.0
    assert a["all_sectors_accuracy"]["scored_calls"] == 89
    assert out["leads"] == {
        "accuracy": "Mark Miller", "return_vs_sp500": "Mark Miller", "head_to_head_accuracy": "Mark Miller",
    }
    h = out["head_to_head"]
    assert h["stocks_both_called"] == 12 and h["first"]["accuracy_pct"] == 63.3
    assert h["stocks"][0]["eidolum_url"] == "https://www.eidolum.com/asset/NVDA"
    assert "On the 12 stocks both called" in out["summary"]
    req = next(r for r in fake.requests if r.url.path == "/api/forecasters/compare")
    assert dict(req.url.params) == {"a": "1142", "b": "9270", "sector": "Technology"}


async def test_compare_about_even_and_too_few():
    body = copy.deepcopy(COMPARE)
    body["b"] = side(9270, 41, 10, 29, 5, None)  # 57.5% vs 56.3%; 5 up calls
    out = data(await call(api(**{"/api/forecasters/compare": (200, body)}), "eidolum_compare",
                          {"first": "1142", "second": "9270"}))
    assert out["leads"]["accuracy"] == "about even"
    assert out["leads"]["return_vs_sp500"] == "not available for both"
    assert "Fewer than 10" in out["compared"][1]["return_vs_sp500"]["note"]
    assert "sector" not in out and "all_sectors_accuracy" not in out["compared"][0]


async def test_compare_falls_back_without_the_endpoint():
    fake = api(**{
        "/api/forecasters/compare": (404, {"detail": "Not Found"}),
        "/api/forecaster/1142/sectors": (200, fx("sectors")),
        "/api/forecaster/9270/sectors": (200, fx("sectors")),
        "/api/forecaster/1142/track-record": (200, fx("track_record")),
    })
    out = data(await call(fake, "eidolum_compare", {"first": "1142", "second": "9270"}))
    assert_no_leaks(out)
    assert "head_to_head" not in out
    assert out["head_to_head_note"].startswith("The stocks-both-called")
    a, b = out["compared"]
    assert a["accuracy"]["scored_calls"] == 89
    assert a["return_vs_sp500"]["period"] == "last_2_years"
    assert "return_vs_sp500" not in b  # no track record for 9270


async def test_compare_same_forecaster_or_bad_sector():
    assert (await call(api(), "eidolum_compare", {"first": "1142", "second": "1142"})).is_error
    assert (await call(api(), "eidolum_compare", {"first": "1142", "second": "9270", "sector": "spaceships"})).is_error


async def test_compare_card_is_attached():
    from eidolum_mcp.server import build_server

    from mcp import Client

    server = build_server(client_factory=api().client)
    async with Client(server) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    from eidolum_mcp.card import CARD_URI

    assert tools["eidolum_compare"].meta["ui"]["resourceUri"] == CARD_URI
    assert "eidolum_watchlist" in tools


def test_pick_match_prefers_exact_then_prefix():
    from eidolum_mcp.server import _pick_match

    rows = [{"id": 1, "name": "Ken Goldman"}, {"id": 2, "name": "Goldman Sachs"}, {"id": 3, "name": "Goldman"}]
    assert _pick_match("goldman", rows)["id"] == 3
    assert _pick_match("Goldman", rows[:2])["id"] == 2
    assert _pick_match("Sachs", rows[:2])["id"] == 1


def test_sector_aliases():
    assert shape.normalize_sector("chip stocks") == "Technology"
    assert shape.normalize_sector("semis") == "Technology"
    assert shape.sector_scope_note("tech", "Technology") is None
