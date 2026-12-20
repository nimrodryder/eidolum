"""The hosted (Streamable HTTP) app: same tools, stateless JSON, usage ping
labelled "hosted", one shared cached client across requests."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from eidolum_mcp.client import EidolumClient
from eidolum_mcp.http_app import create_app

from .test_tools import FakeAPI

HEADERS = {
    "content-type": "application/json",
    "accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-06-18",
    "user-agent": "Claude-User (claude.ai)",
}


async def _rpc(http: httpx.AsyncClient, method: str, params: dict[str, Any] | None = None, rid: int = 1):
    body = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        body["params"] = params
    r = await http.post("/mcp", json=body, headers=HEADERS)
    assert r.status_code == 200, r.text
    return r.json()


async def test_hosted_app_end_to_end():
    api = FakeAPI({"/api/mcp/usage": (204, None)})
    shared = EidolumClient(
        base_url="https://api.test",
        transport=httpx.MockTransport(api.handler),
        cache_seconds=300,
    )
    app = create_app(client_factory=lambda: shared, report_usage=True)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        init = await _rpc(http, "initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "claude-ai", "version": "1"},
        })
        assert init["result"]["serverInfo"]["name"] == "eidolum"
        icons = init["result"]["serverInfo"]["icons"]
        assert [i["src"] for i in icons] == [
            "https://www.eidolum.com/plugin-icon-512.png",
            "https://www.eidolum.com/plugin-icon.svg",
        ]

        tools = await _rpc(http, "tools/list", rid=2)
        names = {t["name"] for t in tools["result"]["tools"]}
        assert "eidolum_get_forecaster" in names

        for rid in (3, 4):  # same question twice: second answer from cache
            out = await _rpc(http, "tools/call", {
                "name": "eidolum_overview", "arguments": {},
            }, rid=rid)
            assert not out["result"].get("isError"), out
            assert out["result"]["structuredContent"]

        # The visual scorecard page is served by the hosted connector too.
        # Both the versioned address and the old fixed one answer.
        from eidolum_mcp.card import CARD_URI

        for rid, uri in ((5, CARD_URI), (6, "ui://eidolum/scorecard.html")):
            card = await _rpc(http, "resources/read", {"uri": uri}, rid=rid)
            assert card["result"]["contents"][0]["mimeType"] == "text/html;profile=mcp-app"

        landing = await http.get("/")
        assert "https://mcp.eidolum.com/mcp" in landing.text  # the public address (HR3)
        assert (await http.get("/healthz")).json()["ok"] is True

    # On an always-on host the usage ping goes out after the answer.
    from eidolum_mcp import usage

    for _ in range(50):
        if not usage._BACKGROUND:
            break
        await asyncio.sleep(0.02)
    reads = [r for r in api.requests if r.method == "GET"]
    # one request per endpoint the overview reads: the second answer is cached
    assert sorted(r.url.path for r in reads) == [
        "/api/activity/scored-summary",
        "/api/homepage-stats",
        "/api/record/status",
    ]
    pings = [json.loads(r.content) for r in api.requests if r.method == "POST"]
    tool_pings = [p for p in pings if p["tool"] != "page"]
    assert [p["mode"] for p in tool_pings] == ["hosted", "hosted"]
    assert all(p["tool"] == "eidolum_overview" for p in tool_pings)
    # The first page counts one "page" view, nothing else about the visitor.
    assert [p for p in pings if p["tool"] == "page"] == [
        {"tool": "page", "mode": "hosted", "client": None, "outcome": "page", "version": pings[-1]["version"]}
    ]
    # Stateless requests carry no clientInfo; the app's User-Agent is used.
    assert all("claude" in (p["client"] or "").lower() for p in tool_pings)
    await shared.aclose()


async def _app_and_client():
    api = FakeAPI({"/api/mcp/usage": (204, None)})
    shared = EidolumClient(
        base_url="https://api.test", transport=httpx.MockTransport(api.handler)
    )
    return create_app(client_factory=lambda: shared, report_usage=False)


async def test_get_on_mcp_is_405_not_an_open_stream():
    # Vercel 2026-12-15: a GET /mcp held an empty event stream open until the
    # function was killed after 300 s.
    app = await _app_and_client()
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        r = await http.get("/mcp", headers={"accept": "text/event-stream"})
        assert r.status_code == 405
        assert "POST" in r.headers["allow"]
        # POST still works and the landing page is untouched.
        assert (await _rpc(http, "ping"))["result"] == {}
        assert (await http.get("/healthz")).json()["ok"] is True


async def test_a_stuck_request_is_cut_with_a_jsonrpc_error():
    import asyncio

    from eidolum_mcp.http_app import HostedGuard

    async def stuck(scope, receive, send):
        await asyncio.sleep(30)

    guard = HostedGuard(stuck, deadline=0.05)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=guard), base_url="https://mcp.test"
    ) as http:
        r = await http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 504
    assert r.json()["error"]["code"] == -32603


def test_hosted_logs_leave_out_what_people_asked():
    import logging

    create_app(client_factory=lambda: None, report_usage=False)
    for name in ("httpx", "httpcore", "mcp"):
        assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING


async def test_shared_client_is_per_loop_object():
    from eidolum_mcp import http_app

    a = http_app._shared_client()
    assert http_app._shared_client() is a
    await a.aclose()
