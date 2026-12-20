"""The plug-in's own first page: "try it here" (try_page.py, Part H).

The page runs the plug-in's own portfolio check and draws it with the same
card. These tests hold the guards: symbols only, a rate limit of its own,
answers cached, no CORS, noindex, nothing from other hosts, nothing about the
visitor counted or sent."""

from __future__ import annotations

import json
import re

import httpx
import pytest

from eidolum_mcp import hosting, privacy, try_page
from eidolum_mcp.card import CARD_HTML
from eidolum_mcp.client import EidolumClient
from eidolum_mcp.http_app import create_app
from eidolum_mcp.starters import STARTERS
from quality.invariants import problems
from tests.test_portfolio import _api
from tests.test_tools import assert_no_leaks, call


def test_symbols_only_through_the_tools_own_check():
    assert try_page.parse_symbols("nvda, $tsla  aapl;nvda") == ["NVDA", "TSLA", "AAPL"]
    assert try_page.parse_symbols("brk/b") == ["BRK.B"]
    for bad in ("https://x.com/a", "אפל", "NVDA <script>", "A" * 16, "nvda?x=1"):
        with pytest.raises(try_page.TryInputError) as e:
            try_page.parse_symbols(bad)
        assert str(e.value) == try_page.BAD_INPUT
    with pytest.raises(try_page.TryInputError, match="one or more"):
        try_page.parse_symbols("  , ")
    with pytest.raises(try_page.TryInputError, match="Up to 10"):
        try_page.parse_symbols(" ".join(f"T{i}" for i in range(11)))


def _app(api, *, per_minute=50, ceiling=0):
    shared = EidolumClient(base_url="https://api.test", transport=httpx.MockTransport(api.handler),
                           retry_pause=0)
    app = create_app(client_factory=lambda: shared, report_usage=True,
                     try_limit=hosting.RateLimit(per_minute=per_minute, ceiling=ceiling),
                     try_warm=False)
    return app, shared


async def _settle():
    import asyncio

    from eidolum_mcp import usage
    for _ in range(50):
        if not usage._BACKGROUND:
            return
        await asyncio.sleep(0.02)


def _pings(api):
    return [json.loads(r.content) for r in api.requests if r.method == "POST"]


async def test_own_check_is_the_tools_answer_cached_and_counted_without_the_symbols():
    api = _api()
    app, shared = _app(api)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        r = await http.post("/try", json={"tickers": "NVDA,SOFI"})
        assert r.status_code == 200, r.text
        # BR9: never in the web address (the host keeps every address line).
        assert (await http.get("/try", params={"tickers": "NVDA"})).status_code == 405
        assert r.headers["x-robots-tag"] == "noindex"
        assert r.headers["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in r.headers
        body = r.json()
        assert body["symbols"] == ["NVDA", "SOFI"]
        assert body["result"]["isError"] is False
        sc = body["result"]["structuredContent"]
        # One code path: exactly what the tool itself answers.
        direct = await call(_api(), "eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI"]})
        # (the test call runs on the fixtures' fixed date; only the freshness
        # lines and the time the answer was built differ)
        drop = ("data_freshness", "as_of", "data_through")
        assert {k: v for k, v in sc.items() if k not in drop} == {
            k: v for k, v in direct.structured_content.items() if k not in drop}
        assert problems(sc) == []
        assert_no_leaks(sc)
        reads = len([q for q in api.requests if q.method == "GET"])
        # API reads one check costs (two stocks): one stock page each, the
        # 7-day summary, and one seal-labels read for the calls it lists (PR 157).
        assert reads == 4
        # Same set in another order: from the cache, no new API read.
        again = await http.post("/try", json={"tickers": ["sofi", "nvda"]})
        assert again.status_code == 200
        assert len([q for q in api.requests if q.method == "GET"]) == reads
        assert app.state.try_service.api_checks == 1
    await _settle()
    pings = _pings(api)
    assert [p["outcome"] for p in pings] == ["try_own", "try_own"]
    assert all(p["tool"] == "page" and p["mode"] == "hosted" for p in pings)
    # No symbol, no gap note, nothing the visitor typed.
    assert not [q for q in api.requests if q.url.path != "/api/mcp/usage" and q.method == "POST"]
    assert "NVDA" not in json.dumps(pings) and "SOFI" not in json.dumps(pings)
    await shared.aclose()


async def test_bad_input_limit_and_fund_note():
    api = _api()
    app, shared = _app(api, per_minute=5)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        bad = await http.post("/try", json={"tickers": "https://evil.example"})
        assert bad.status_code == 422
        assert bad.json()["error"] == try_page.BAD_INPUT
        assert not [q for q in api.requests if q.method == "GET"]  # nothing sent on
        fund = await http.post("/try", json={"tickers": "SPY"})
        assert fund.json()["note"] == try_page.FUND_NOTE
        # A browser without script posts the form: it gets a page, not JSON (HR7).
        plain = await http.post("/try", data={"tickers": "NVDA"}, headers={"accept": "text/html"})
        assert plain.status_code == 200 and "JavaScript" in plain.text
        assert plain.headers["content-type"].startswith("text/html")
        unknown = await http.post("/try", json={"tickers": "ZZZQ"})
        holding = unknown.json()["result"]["structuredContent"]["holdings"][0]
        assert holding["coverage"] == "not_in_eidolum" and holding["coverage_note"]
        assert (await http.post("/try/event", params={"e": "add_claude"})).status_code == 204
        over = await http.post("/try", json={"tickers": "NVDA"})
        assert over.status_code == 429
        assert over.json()["retry_after"] >= 1
        assert "Try again in" in over.json()["error"]
        assert over.headers["retry-after"]
    await shared.aclose()


async def test_examples_from_the_cache_and_page_events():
    api = _api(**{f"/api/asset/{t}/consensus": (200, _api().routes["/api/asset/NVDA/consensus"][1])
                  for t in ("AAPL", "MSFT", "TSLA", "AMZN", "META", "JPM", "LLY", "XOM")})
    app, shared = _app(api)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        # Cache empty: the box alone, never an error.
        page = await http.get("/")
        assert page.status_code == 200
        assert 'id="example"' not in page.text and 'class="chip"' not in page.text
        assert (await http.get("/try/example", params={"n": 0})).status_code == 204
        await app.state.try_service.refresh_examples()
        page = await http.get("/")
        assert 'id="example"' in page.text and page.text.count('class="chip"') == 3
        assert "Example: NVDA AAPL MSFT" in page.text
        m = re.search(r'<script type="application/json" id="example">(.*?)</script>', page.text, re.S)
        embedded = json.loads(m.group(1).replace("<\\/", "</"))
        assert embedded["result"]["structuredContent"]["holdings"]
        ex = await http.get("/try/example", params={"n": 2})
        assert ex.status_code == 200 and ex.json()["symbols"] == ["JPM", "LLY", "XOM"]
        assert (await http.get("/try/example", params={"n": "x"})).status_code == 204
        assert (await http.post("/try/event", params={"e": "copy_question"})).status_code == 204
        assert (await http.post("/try/event", params={"e": "NVDA"})).status_code == 422
        assert (await http.get("/try/event")).status_code == 405
        assert 'action="/try" method="post"' in page.text
    await _settle()
    outcomes = sorted(p["outcome"] for p in _pings(api))
    assert outcomes == ["copy_question", "page", "page", "try_example"]
    await shared.aclose()


async def test_page_loads_nothing_from_other_hosts_and_card_is_the_apps_card(monkeypatch):
    monkeypatch.delenv("EIDOLUM_SITE_LINKS", raising=False)
    monkeypatch.delenv("EIDOLUM_CHATGPT_ON", raising=False)
    api = _api()
    app, shared = _app(api)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        page = await http.get("/")
        text = page.text
        csp = page.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
        # Every resource the page loads is its own (src= and stylesheet links).
        for url in re.findall(r'(?:src|href)="([^"]+)"', text):
            if url.startswith(("/", "data:", "#")):
                continue
            assert url in ("https://github.com/nimrodryder/eidolum/tree/main/mcp",) or url.startswith(
                "claude://claude.ai/new?q="), url
        assert "www.eidolum.com" not in text  # site paused: links off by default
        assert "ChatGPT" not in text  # off until accepted
        # No inline script that runs (the JSON data block never runs).
        for tag in re.findall(r"<script[^>]*>", text):
            assert 'src="/try.js"' in tag or 'type="application/json"' in tag, tag
        # The public address to copy, not the host name the visitor came in by (HR3).
        assert "https://mcp.eidolum.com/mcp" in text and "mcp.test" not in text
        # Link rule of the card: the site itself or a page under it (HR4).
        js = (await http.get("/try.js")).text
        assert 'u === SITE || u.indexOf(SITE + "/") === 0' in js
        for q in STARTERS:
            assert q.replace("'", "&#x27;") in text or q in text
        low = text.lower()
        for word in ("receipts", "picks", "experts", " buy ", " sell ", "prefer eidolum", "tipranks"):
            assert word not in low, word
        for path, kind in (("/try.js", "javascript"), ("/try.css", "css"), ("/try-fonts.css", "css")):
            r = await http.get(path)
            assert r.status_code == 200 and kind in r.headers["content-type"]
        weight = len(text.encode())
        for p in ("/try.js", "/try.css", "/try-fonts.css"):
            weight += len((await http.get(p)).content)
        assert weight <= 150_000, weight
        card = await http.get("/card")
        assert card.text == CARD_HTML
        assert card.headers["content-security-policy"] == try_page.CARD_CSP
        monkeypatch.setenv("EIDOLUM_SITE_LINKS", "on")
        monkeypatch.setenv("EIDOLUM_CHATGPT_ON", "on")
        on = (await http.get("/")).text
        assert 'href="https://www.eidolum.com/terms"' in on and 'data-links="on"' in on
        assert "ChatGPT" in on
    await shared.aclose()


def test_privacy_names_the_first_page_and_its_six_events():
    text = privacy.privacy_html("https://mcp.test/mcp", "0")
    assert "The first page" in text
    assert "not logged" in text
    for e in try_page.EVENTS:
        assert e in text, e
    assert set(try_page.BROWSER_EVENTS) < set(try_page.EVENTS)


def test_page_ceiling_is_half_the_site_key_budget():
    # 20 site-key buckets x 60 stock pages a minute = 1,200; at most half of it.
    assert try_page.DEFAULT_TRY_CEILING * try_page.MAX_SYMBOLS <= 1200 // 2


def test_examples_are_from_the_solid_set():
    flat = [s for ex in try_page.EXAMPLES for s in ex]
    assert len(flat) == len(set(flat)) == 9
    assert not {"PLTR", "BRK.B"} & set(flat)
    assert all(s not in try_page.shape.INDEX_FUNDS for s in flat)
