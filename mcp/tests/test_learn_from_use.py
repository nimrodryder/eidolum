"""Part I: learn the most from use while keeping nothing a person typed.

I1 one item of Eidolum's own per answered call (never from a portfolio or a
watchlist), I2 our own list of well-known names not tracked yet (matched in
the plug-in, only the id leaves), I3 the "ask Eidolum to add it" page (sends
only on the person's own press, in the body), I4 portfolio numbers from
closed lists, I5 add_after_try on the first page."""

from __future__ import annotations

import json
import pathlib
from typing import Any

import httpx
import pytest

from eidolum_mcp import candidates, hosting, request_page, shape, try_page, usage
from eidolum_mcp.card import CARD_HTML
from eidolum_mcp.client import EidolumClient
from eidolum_mcp.http_app import create_app
from tests.test_portfolio import _api as portfolio_api
from tests.test_tools import FakeAPI, call, data

USAGE, DEMAND = "/api/mcp/usage", "/api/mcp/demand"


def _api(**overrides: Any) -> FakeAPI:
    return FakeAPI({USAGE: (204, None), DEMAND: (204, None), **overrides})


def _pings(api: FakeAPI) -> list[dict[str, Any]]:
    return [json.loads(r.content) for r in api.requests if r.method == "POST" and r.url.path == USAGE]


def _posts(api: FakeAPI) -> list[httpx.Request]:
    return [r for r in api.requests if r.method == "POST"]


# ── I1: one item of ours per answered call ──────────────────────────────────


async def test_answered_calls_name_one_item_of_ours():
    api = _api()
    data(await call(api, "eidolum_ticker_calls", {"ticker": "aapl"}, report_usage=True))
    data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"}, report_usage=True))
    data(await call(api, "eidolum_leaderboard", {}, report_usage=True))
    data(await call(api, "eidolum_leaderboard", {"source": "wallst", "sector": "tech", "year": 2025},
                    report_usage=True))
    data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"},
                    report_usage=True))
    items = [(p.get("item_kind"), p.get("item")) for p in _pings(api)]
    assert items == [
        ("stock", "AAPL"),
        ("forecaster", "1106"),
        ("board", "all/all/all"),
        ("board", "wallst/Technology/2025"),
        ("forecaster", "1106"),
    ]


async def test_no_item_for_custom_periods_errors_or_tools_about_the_person():
    api = _api()
    data(await call(api, "eidolum_leaderboard", {"date_from": "2025-01-01", "date_to": "2025-06-30"},
                    report_usage=True))
    await call(api, "eidolum_ticker_calls", {"ticker": "zzzzq"}, report_usage=True)  # not found
    data(await call(api, "eidolum_overview", report_usage=True))
    data(await call(api, "eidolum_source_showdown", {"sector": "tech"}, report_usage=True))
    for p in _pings(api):
        assert "item" not in p and "item_kind" not in p, p


async def test_portfolio_and_watchlist_send_no_item_and_portfolio_only_numbers():
    api = portfolio_api(**{USAGE: (204, None), DEMAND: (204, None)})
    data(await call(api, "eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI", "SPY"]},
                    report_usage=True))
    data(await call(api, "eidolum_watchlist", {"forecasters": ["1106"]}, report_usage=True))
    pings = _pings(api)
    assert [p["tool"] for p in pings] == ["eidolum_portfolio_check", "eidolum_watchlist"]
    for p in pings:
        assert "item" not in p and "item_kind" not in p
    pf = pings[0]
    # 3 holdings; NVDA solid, SOFI thin, SPY an index fund: 1 of 3 solid = some.
    assert (pf["pf_size"], pf["pf_answered"]) == ("2-5", "some")
    text = json.dumps(pings)
    for sym in ("NVDA", "SOFI", "SPY"):
        assert sym not in text
    assert "pf_size" not in pings[1]


def test_portfolio_number_words():
    assert [usage.pf_size(n) for n in (0, 1, 2, 5, 6, 10, 11, 60)] == [
        None, "1", "2-5", "2-5", "6-10", "6-10", "11+", "11+"]
    assert usage.pf_answered(3, 3) == "all"
    assert usage.pf_answered(2, 3) == "most"
    assert usage.pf_answered(1, 2) == "most"
    assert usage.pf_answered(1, 3) == "some"
    assert usage.pf_answered(0, 3) == "none"
    assert usage.pf_answered(0, 0) is None


def test_mark_item_keeps_only_our_values():
    note, token = usage.start_note()
    try:
        usage.mark_item("question", "who is best")  # not a kind
        usage.mark_item("stock", True)  # not a value
        usage.mark_item("stock", "X" * 65)  # too long
        assert note.item is None
        usage.mark_item("stock", "NVDA")
        usage.mark_item("stock", "AAPL")  # first wins
        assert (note.item_kind, note.item) == ("stock", "NVDA")
        assert usage.item_fields(note, "eidolum_ticker_calls", "ok") == {"item_kind": "stock", "item": "NVDA"}
        assert usage.item_fields(note, "eidolum_ticker_calls", "failed") == {}
        assert usage.item_fields(note, "eidolum_portfolio_check", "ok") == {}
        assert usage.item_fields(note, "eidolum_watchlist", "ok") == {}
    finally:
        usage.end_note(token)


# ── I2 + I6: made-up names never leave, candidates only as our id ──────────

MADE_UP = [
    "Zorblat Finance", "Quintessa Moneyhawk", "Pelloran Capital", "Dr Vexley Stocks",
    "Marnie Oakshott", "Trevigan Invests", "Ulmo Bright", "Kestrel Yardley", "Ondine Parrow",
    "Fenwick Brask", "Halcyra Trades", "Jessamy Quill", "Borwick Markets", "Saffron Ledger",
    "Ivo Tamberlane", "Wrenna Coldfield", "Grisham Paley", "Thessaly Fund", "Corvin Ashdown",
    "Lumen Pickett", "Odessa Varne", "Pip Calloway", "Ruthven Stocks", "Seraphine Dade",
    "Tobiah Marsh", "Vesper Holloway", "Wystan Greer", "Ysolde Faraday", "Zebedee Crane",
    "Anselm Rook",
]


@pytest.mark.parametrize("tool", ["eidolum_search_forecasters", "eidolum_get_forecaster",
                                  "eidolum_check_call"])
async def test_thirty_made_up_names_leave_only_in_the_lookup_itself(tool):
    assert len(MADE_UP) == 30
    api = _api(**{"/api/analysts": (200, [])})
    for name in MADE_UP:
        args = {"query": name} if tool == "eidolum_search_forecasters" else {"forecaster": name}
        if tool == "eidolum_check_call":
            args["ticker"] = "AAPL"
        await call(api, tool, args, report_usage=True)
    lookups = ("/api/analysts", "/api/forecaster/by-slug/")
    for r in api.requests:
        text = (str(r.url) + r.content.decode("utf-8", "replace")).lower()
        for name in MADE_UP:
            words = [w for w in name.lower().split() if len(w) > 3 and w not in ("stocks", "finance", "capital", "invests", "trades", "markets", "fund")]
            if any(w in text for w in words):
                assert r.method == "GET" and r.url.path.startswith(lookups), (r.method, r.url)
    # No gap note at all; one ping per call, none with an item.
    assert not [r for r in api.requests if r.url.path == DEMAND]
    assert len(_pings(api)) == 30
    assert all("item" not in p for p in _pings(api))


async def test_a_well_known_untracked_name_is_said_plainly_and_counted_by_id_only():
    api = _api(**{"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "@lyn alden"}, report_usage=True))
    assert out["matches"] == []
    # Red team IR4: the platform is named, and nothing is promised.
    assert out["not_tracked_yet"] == (
        "Lyn Alden (X) is not in Eidolum yet. Eidolum counts how often well-known names "
        "are asked for, to decide what to add."
    )
    assert "list of" not in out["not_tracked_yet"]
    assert out["request_url"] == hosting.request_base() + "#c=c36"
    shape.assert_safe(out)
    (ping,) = _pings(api)
    assert (ping["item_kind"], ping["item"]) == ("candidate", "c36")
    assert "lyn" not in json.dumps(ping).lower()

    # The same through a profile lookup, as an error answer.
    api = _api(**{"/api/analysts": (200, [])})
    res = await call(api, "eidolum_get_forecaster", {"forecaster": "Investing Simplified"},
                     report_usage=True)
    assert res.is_error
    text = res.content[0].text
    assert "Investing Simplified - Professor G (YouTube) is not in Eidolum yet" in text
    assert hosting.request_base() + "#c=c7" in text
    (ping,) = _pings(api)
    assert (ping["item_kind"], ping["item"]) == ("candidate", "c7")


async def test_an_unknown_name_gets_only_the_request_link():
    api = _api(**{"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "Zorblat Finance"},
                          report_usage=True))
    assert "not_tracked_yet" not in out
    assert out["request_url"] == hosting.request_base() + "#name=Zorblat%20Finance"
    assert out["request_note"] == shape.REQUEST_NOTE
    # Noise gets no link: the request page would not take it as a name.
    for noise in ("%%", "-5", "\U0001F680\U0001F680", "x" * 80, "see www.x.com"):
        out = data(await call(_api(**{"/api/analysts": (200, [])}), "eidolum_search_forecasters",
                              {"query": noise}))
        assert "request_url" not in out, noise
    # A name that finds tracked people carries no link.
    out = data(await call(_api(), "eidolum_search_forecasters", {"query": "miller"}))
    assert "request_url" not in out


def test_candidate_matching_is_exact_after_normalising():
    assert candidates.match("Nate O'Brien").id == "c5"
    assert candidates.match("@NATEOBRIEN").id == "c5"
    assert candidates.match("  warrior   trading ").id == "c14"
    for no in ("Nate", "OBrien", "Lyn", "Nate O'Brien Jr", "", "@", "ab"):
        assert candidates.match(no) is None, no
    # Red team IR4: names whose first meaning is not the channel are off.
    for no in ("Professor G", "Steve Miller", "Stock Pro", "Trade Risk", "Stock Market Mentor"):
        assert candidates.match(no) is None, no


def test_candidate_list_is_ours_and_matches_the_api_copy():
    seen: dict[str, str] = {}
    for c in candidates.CANDIDATES:
        assert c.id.startswith("c") and c.platform in ("youtube", "x")
        assert c.source and c.source_read == "2026-12-20"
        for a in (c.name, *c.aliases):
            key = candidates.normalise(a)
            assert seen.get(key, c.id) == c.id, f"alias {a!r} in two entries"
            seen[key] = c.id
    assert len(candidates.CANDIDATES) == 57
    # A retired id is never reused: no entry carries one, and every id is
    # numbered, so a new entry takes the next number after the highest.
    assert not candidates.ids() & candidates.RETIRED_IDS
    numbers = sorted(int(i[1:]) for i in candidates.ids() | candidates.RETIRED_IDS)
    assert numbers == list(range(1, len(numbers) + 1))
    api_copy = pathlib.Path(__file__).parents[2] / "backend" / "data" / "mcp_candidate_ids.json"
    if not api_copy.exists():
        pytest.skip("the API's copy lands with the backend draft PR")
    assert set(json.loads(api_copy.read_text())["ids"]) == candidates.ids()


# ── I3: the request page ────────────────────────────────────────────────────


def _app(api: FakeAPI):
    shared = EidolumClient(base_url="https://api.test", transport=httpx.MockTransport(api.handler),
                           retry_pause=0)
    return create_app(client_factory=lambda: shared, report_usage=False,
                      try_limit=hosting.RateLimit(per_minute=50, ceiling=0), try_warm=False)


async def test_request_page_sends_nothing_on_load_and_only_the_body_on_press(monkeypatch):
    monkeypatch.setenv("EIDOLUM_REQUEST_RATE_PER_MINUTE", "100")
    api = _api(**{"/api/simple/video-check": (200, {"status": "not_tracked", "requested": True})})
    app = _app(api)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        page = await http.get("/request")
        assert page.status_code == 200
        assert page.headers["content-security-policy"] == try_page.PAGE_CSP
        assert page.headers["x-robots-tag"] == "noindex"
        assert (await http.get("/request.js")).status_code == 200
        assert api.requests == []  # opening the page sends nothing
        assert 'action="/request" method="post"' in page.text
        assert "Nothing is sent until you press Send" in page.text
        assert '"c36":"Lyn Alden"' in page.text  # candidate ids in the page, read after "#"

        r = await http.post("/request", json={"kind": "name", "value": "  Zorblat   Finance "})
        assert r.status_code == 200 and r.json()["message"] == request_page.SENT_NAME
        (note,) = [json.loads(q.content) for q in api.requests if q.url.path == DEMAND]
        assert note == {"kind": "name", "value": "Zorblat Finance", "via": "request"}

        r = await http.post("/request", json={"kind": "video", "value": "https://youtu.be/dQw4w9WgXcQ"})
        assert r.status_code == 200 and r.json()["message"] == request_page.SENT_VIDEO
        (look,) = [q for q in api.requests if q.url.path == "/api/simple/video-check"]
        assert look.url.params.get("url") == "dQw4w9WgXcQ" and "save" not in look.url.params

        for bad in ({"kind": "name", "value": "me@x.com"}, {"kind": "name", "value": "see www.x.com"},
                    {"kind": "name", "value": "call 054 123 4567"},
                    {"kind": "name", "value": "one two three four five six seven"},
                    {"kind": "video", "value": "not a video"}, {"kind": "other", "value": "x"}):
            r = await http.post("/request", json=bad)
            assert r.status_code == 422, bad
        # A browser without script: a page back, not JSON.
        r = await http.post("/request", data={"kind": "name", "value": "Pelloran Capital"})
        assert r.status_code == 200 and "<html" in r.text and request_page.SENT_NAME in r.text
        # Never in the web address.
        assert (await http.get("/request", params={"value": "x"})).status_code == 200
        assert len([q for q in api.requests if q.url.path == DEMAND]) == 2


async def test_request_page_has_its_own_rate_limit():
    api = _api()
    app = _app(api)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        codes = [(await http.post("/request", json={"kind": "name", "value": f"Name {i}"},
                                  headers={"x-real-ip": "203.0.113.9"})).status_code for i in range(7)]
    assert codes == [200] * 5 + [429, 429]


async def test_video_miss_carries_the_request_link_and_the_card_allows_only_that_page():
    out = data(await call(_api(), "eidolum_video_check", {"url": "https://youtu.be/dQw4w9WgXcQ"}))
    assert out["found"] is False
    assert out["request_url"] == hosting.request_base() + "#video=dQw4w9WgXcQ"
    shape.assert_safe(out)
    assert 'var REQUEST = "https://mcp.eidolum.com/request#";' in CARD_HTML
    # Its own row: rows of class "asks" are removed when ask chips are off.
    assert 'var rw = el("div", "req");' in CARD_HTML
    assert hosting.request_base() == "https://mcp.eidolum.com/request"
    with pytest.raises(shape.UnsafeOutput):
        shape.assert_safe({"x": "https://mcp.eidolum.com/mcp"})
    with pytest.raises(shape.UnsafeOutput):
        shape.assert_safe({"x": "https://mcp.eidolum.com/request#name=a b"})


def test_request_link_kinds():
    assert hosting.request_url("name", "Ab & Co") == hosting.request_base() + "#name=Ab%20%26%20Co"
    assert hosting.request_url("question", "x") is None
    assert hosting.request_url("name", "") is None


# ── I5: add_after_try ───────────────────────────────────────────────────────


def test_add_after_try_is_a_page_word_kept_in_page_memory_only():
    assert "add_after_try" in try_page.EVENTS and "add_after_try" in try_page.BROWSER_EVENTS
    js = try_page.TRY_JS
    assert 'tried ? "add_after_try" : "add_claude"' in js
    for banned in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
        assert banned not in js
