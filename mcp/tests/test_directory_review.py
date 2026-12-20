"""What directory reviews read from the server: annotations (title inside
them, all three hints explicit), a fixed tool order, server/discover, the
2026-07-28 freshness hints, and ChatGPT's domain challenge."""

from __future__ import annotations

import httpx
from mcp import Client

from eidolum_mcp.client import EidolumClient
from eidolum_mcp.http_app import create_app
from eidolum_mcp.card import CARD_URI, LEGACY_CARD_URI
from eidolum_mcp.server import LIST_TTL_MS, READ_TTL_MS, build_server

from .test_tools import FakeAPI

TOOL_ORDER = [
    "eidolum_search_forecasters",
    "eidolum_get_forecaster",
    "eidolum_leaderboard",
    "eidolum_top_calls_now",
    "eidolum_ticker_calls",
    "eidolum_portfolio_check",
    "eidolum_recently_scored",
    "eidolum_decided_soon",
    "eidolum_check_call",
    "eidolum_video_check",
    "eidolum_watchlist",
    "eidolum_compare",
    "eidolum_source_showdown",
    "eidolum_verify_call",
    "eidolum_overview",
]


async def _client():
    return Client(build_server(client_factory=FakeAPI().client, report_usage=False))


async def test_every_tool_has_title_inside_annotations_and_explicit_hints():
    async with await _client() as c:
        tools = (await c.list_tools()).tools
    for t in tools:
        assert len(t.name) <= 64, t.name
        assert t.title and t.annotations, t.name
        assert t.annotations.title == t.title, t.name
        dumped = t.annotations.model_dump(by_alias=True, exclude_none=True)
        # OpenAI asks for all three set explicitly to true or false.
        assert dumped["readOnlyHint"] is True, t.name
        assert dumped["destructiveHint"] is False, t.name
        assert dumped["openWorldHint"] is False, t.name
        assert dumped["idempotentHint"] is True, t.name


async def test_tool_list_order_is_fixed():
    async with await _client() as c:
        first = [t.name for t in (await c.list_tools()).tools]
        second = [t.name for t in (await c.list_tools()).tools]
    assert first == second == TOOL_ORDER


async def test_discover_and_list_results_carry_freshness_hints():
    async with await _client() as c:
        assert c.protocol_version >= "2026-07-28"
        discover = await c.session.discover()
        assert discover.meta["io.modelcontextprotocol/serverInfo"]["name"] == "eidolum"
        for result in (discover, await c.list_tools(), await c.list_prompts(), await c.list_resources()):
            assert (result.ttl_ms, result.cache_scope) == (LIST_TTL_MS, "public"), type(result).__name__
        for uri in (CARD_URI, LEGACY_CARD_URI):
            read = await c.read_resource(uri)
            assert (read.ttl_ms, read.cache_scope) == (READ_TTL_MS, "public"), uri


async def _hosted():
    api = FakeAPI({"/api/mcp/usage": (204, None)})
    shared = EidolumClient(base_url="https://api.test", transport=httpx.MockTransport(api.handler))
    return create_app(client_factory=lambda: shared, report_usage=False), shared


async def test_openai_domain_challenge_comes_from_the_environment(monkeypatch):
    app, shared = await _hosted()
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        monkeypatch.delenv("OPENAI_APPS_CHALLENGE", raising=False)
        assert (await http.get("/.well-known/openai-apps-challenge")).status_code == 404
        monkeypatch.setenv("OPENAI_APPS_CHALLENGE", " tok-123 \n")
        r = await http.get("/.well-known/openai-apps-challenge")
        assert r.status_code == 200 and r.text == "tok-123"
        assert r.headers["content-type"].startswith("text/plain")
    await shared.aclose()


def test_landing_links_own_privacy_page_and_terms_only_when_site_is_on(monkeypatch):
    """Directory review: a working privacy link (Anthropic 3.A, OpenAI). The
    privacy text is served by the plug-in itself; the terms link sits behind
    the site-links switch because www.eidolum.com may answer 402."""
    from starlette.testclient import TestClient

    from eidolum_mcp.http_app import create_app

    monkeypatch.delenv("EIDOLUM_SITE_LINKS", raising=False)
    with TestClient(create_app(report_usage=False)) as client:
        body = client.get("/").text
        assert 'href="/privacy"' in body
        assert "eidolum.com/terms" not in body
        page = client.get("/privacy")
        assert page.status_code == 200
        text = page.text
    assert "https://testserver/mcp" in text
    for must in ("tool's name", "never sent", "Requested videos", "Gaps in an answer",
                 "EIDOLUM_MCP_USAGE=off", "in memory only"):
        assert must in text, must
    assert "<script" not in text and "http://" not in text.replace("http://www.w3.org", "")
    monkeypatch.setenv("EIDOLUM_SITE_LINKS", "on")
    with TestClient(create_app(report_usage=False)) as client:
        assert "https://www.eidolum.com/terms" in client.get("/").text
