"""The hosted (Streamable HTTP) app: same tools, stateless JSON, usage ping
labelled "hosted", one shared cached client across requests."""

from __future__ import annotations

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
        card = await _rpc(http, "resources/read", {"uri": "ui://eidolum/scorecard.html"}, rid=5)
        assert card["result"]["contents"][0]["mimeType"] == "text/html;profile=mcp-app"

        landing = await http.get("/")
        assert "https://mcp.test/mcp" in landing.text
        assert (await http.get("/healthz")).json()["ok"] is True

    reads = [r for r in api.requests if r.method == "GET"]
    # one request per endpoint the overview reads: the second answer is cached
    assert sorted(r.url.path for r in reads) == [
        "/api/activity/scored-summary",
        "/api/homepage-stats",
    ]
    pings = [json.loads(r.content) for r in api.requests if r.method == "POST"]
    assert [p["mode"] for p in pings] == ["hosted", "hosted"]
    assert all(p["tool"] == "eidolum_overview" for p in pings)
    # Stateless requests carry no clientInfo; the app's User-Agent is used.
    assert all("claude" in (p["client"] or "").lower() for p in pings)
    await shared.aclose()
