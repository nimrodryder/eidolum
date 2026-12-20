"""The hosted connector as an always-on service: public address, the API's
site key, the per-address limit, the usage ping after the answer, and the
`python app.py` start command."""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import socket
import subprocess
import sys
import time

import httpx
import pytest

from eidolum_mcp import hosting, usage
from eidolum_mcp.client import EidolumClient
from eidolum_mcp.http_app import BUSY, TOO_MANY, create_app

from .test_tools import FakeAPI

ROOT = pathlib.Path(__file__).resolve().parents[1]
HEADERS = {
    "content-type": "application/json",
    "accept": "application/json, text/event-stream",
    "mcp-protocol-version": "2025-06-18",
}


def _body(method: str, rid: int = 1, params: dict | None = None) -> dict:
    body = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        body["params"] = params
    return body


# ── address ─────────────────────────────────────────────────────────────────


def test_public_address_default_and_override(monkeypatch):
    monkeypatch.delenv("EIDOLUM_MCP_PUBLIC_URL", raising=False)
    assert hosting.public_mcp_url() == "https://mcp.eidolum.com/mcp"
    monkeypatch.setenv("EIDOLUM_MCP_PUBLIC_URL", "https://api.eidolum.com/mcp/")
    assert hosting.public_mcp_url() == "https://api.eidolum.com/mcp"


# ── the API's site key ──────────────────────────────────────────────────────


async def test_site_key_is_sent_only_when_the_host_sets_it(monkeypatch):
    api = FakeAPI()
    monkeypatch.delenv("EIDOLUM_SITE_KEY", raising=False)
    plain = EidolumClient(
        base_url="https://api.test",
        transport=httpx.MockTransport(api.handler),
        api_headers=hosting.site_key_headers(),
    )
    await plain.get("/api/homepage-stats")
    assert "x-eidolum-site-key" not in api.requests[-1].headers
    await plain.aclose()

    monkeypatch.setenv("EIDOLUM_SITE_KEY", "  s3cret ")
    keyed = EidolumClient(
        base_url="https://api.test",
        transport=httpx.MockTransport(api.handler),
        api_headers=hosting.site_key_headers(),
    )
    await keyed.get("/api/homepage-stats")
    sent = api.requests[-1].headers
    assert sent["x-eidolum-site-key"] == "s3cret"
    # Never a caller's address: the API would trust it as the visitor.
    assert "x-eidolum-visitor-ip" not in sent
    await keyed.aclose()


async def test_hosted_shared_client_carries_the_key(monkeypatch):
    from eidolum_mcp import http_app

    monkeypatch.setenv("EIDOLUM_SITE_KEY", "k")
    http_app._clients.clear()
    client = http_app._shared_client()
    assert client._api_headers == {"X-Eidolum-Site-Key": "k"}
    assert client._api_host == "api.eidolum.com"
    await client.aclose()
    http_app._clients.clear()


async def test_site_key_never_follows_a_redirect_to_another_host():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.test":
            return httpx.Response(302, headers={"location": "https://elsewhere.test/x"})
        return httpx.Response(200, json={"ok": True})

    client = EidolumClient(
        base_url="https://api.test",
        transport=httpx.MockTransport(handler),
        api_headers={"X-Eidolum-Site-Key": "s3cret"},
    )
    assert await client.get("/api/homepage-stats") == {"ok": True}
    assert [r.url.host for r in seen] == ["api.test", "elsewhere.test"]
    assert seen[0].headers["x-eidolum-site-key"] == "s3cret"
    assert "x-eidolum-site-key" not in seen[1].headers
    await client.aclose()


def test_local_server_never_reads_the_key():
    """The copy people run on their own computer builds its own client and
    must not pick up a site key from their environment."""
    src = (ROOT / "src" / "eidolum_mcp" / "server.py").read_text()
    assert "site_key" not in src


# ── per-address limit ───────────────────────────────────────────────────────


class Clock:
    def __init__(self, t: float = 120.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def test_rate_limit_per_address_ceiling_and_new_minute():
    clock = Clock()
    lim = hosting.RateLimit(per_minute=3, ceiling=5, clock=clock)
    assert [lim.refuse("1.1.1.1") for _ in range(4)] == [None, None, None, "address"]
    assert lim.refuse("2.2.2.2") is None
    assert lim.refuse("3.3.3.3") is None
    assert lim.refuse("4.4.4.4") == "service"  # 5 counted: the ceiling
    clock.t += 60  # next minute: all counts start again
    assert lim.refuse("1.1.1.1") is None
    assert 1 <= lim.seconds_left() <= 60


def test_rate_limit_off_and_unknown_address():
    assert hosting.RateLimit(per_minute=0, ceiling=0).refuse(None) is None
    lim = hosting.RateLimit(per_minute=1, ceiling=0, clock=Clock())
    assert lim.refuse(None) is None
    assert lim.refuse(None) == "address"  # no header: one shared bucket


def test_rate_limit_memory_is_bounded():
    lim = hosting.RateLimit(per_minute=1, ceiling=0, clock=Clock(), max_addresses=2)
    assert lim.refuse("a") is None and lim.refuse("b") is None
    assert lim.refuse("c") is None  # counted under "overflow"
    assert lim.refuse("d") == "address"
    assert len(lim._counts) == 3


def test_rate_limit_from_env(monkeypatch):
    monkeypatch.setenv("EIDOLUM_MCP_RATE_PER_MINUTE", "7")
    monkeypatch.setenv("EIDOLUM_MCP_RATE_CEILING", "junk")
    lim = hosting.RateLimit.from_env()
    assert (lim.per_minute, lim.ceiling) == (7, hosting.DEFAULT_RATE_CEILING)


def test_caller_address_reads_only_the_hosts_header(monkeypatch):
    monkeypatch.delenv("EIDOLUM_MCP_IP_HEADER", raising=False)
    h = [(b"x-forwarded-for", b"6.6.6.6"), (b"X-Real-IP", b"9.9.9.9, 1.2.3.4")]
    assert hosting.caller_address(h) == "9.9.9.9"
    assert hosting.caller_address([(b"x-forwarded-for", b"6.6.6.6")]) is None
    monkeypatch.setenv("EIDOLUM_MCP_IP_HEADER", "fly-client-ip")
    assert hosting.caller_address([(b"fly-client-ip", b"5.5.5.5")]) == "5.5.5.5"


async def _app(limit: hosting.RateLimit | None = None, api: FakeAPI | None = None, **kw):
    api = api or FakeAPI({"/api/mcp/usage": (204, None)})
    shared = EidolumClient(base_url="https://api.test", transport=httpx.MockTransport(api.handler))
    app = create_app(client_factory=lambda: shared, report_usage=kw.get("report_usage", False),
                     rate_limit=limit)
    return app, shared


async def test_hosted_app_answers_429_past_the_limit():
    app, shared = await _app(hosting.RateLimit(per_minute=2, ceiling=0, clock=Clock()))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        me = {**HEADERS, "x-real-ip": "203.0.113.7"}
        codes = [(await http.post("/mcp", json=_body("tools/list", i), headers=me)).status_code for i in range(3)]
        assert codes == [200, 200, 429]
        r = await http.post("/mcp", json=_body("tools/list", 9), headers=me)
        assert r.status_code == 429
        assert r.json()["error"]["message"] == TOO_MANY
        assert 1 <= int(r.headers["retry-after"]) <= 60
        # Another address is not affected; the landing page and health check
        # are never counted.
        other = {**HEADERS, "x-real-ip": "198.51.100.2"}
        assert (await http.post("/mcp", json=_body("tools/list"), headers=other)).status_code == 200
        for _ in range(3):
            assert (await http.get("/healthz")).status_code == 200
    await shared.aclose()


async def test_hosted_app_service_ceiling_says_busy():
    app, shared = await _app(hosting.RateLimit(per_minute=0, ceiling=1, clock=Clock()))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        assert (await http.post("/mcp", json=_body("tools/list"), headers=HEADERS)).status_code == 200
        r = await http.post("/mcp", json=_body("tools/list", 2), headers=HEADERS)
        assert r.status_code == 429 and r.json()["error"]["message"] == BUSY
    await shared.aclose()


async def test_healthz_names_version_and_public_address(monkeypatch):
    monkeypatch.delenv("EIDOLUM_MCP_PUBLIC_URL", raising=False)
    monkeypatch.delenv("EIDOLUM_SITE_KEY", raising=False)
    app, shared = await _app()
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        body = (await http.get("/healthz")).json()
    from eidolum_mcp import __version__

    assert body == {"ok": True, "version": __version__, "address": "https://mcp.eidolum.com/mcp",
                    "site_key": False}
    await shared.aclose()


# ── usage ping after the answer ─────────────────────────────────────────────


class SlowPingTransport(httpx.AsyncBaseTransport):
    """Answers GETs from the fixtures; holds the usage ping for `delay` s."""

    def __init__(self, delay: float):
        self.api = FakeAPI()
        self.delay = delay
        self.pings = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            await asyncio.sleep(self.delay)
            self.pings += 1
            return httpx.Response(204)
        return self.api.handler(request)


async def _timed_overview(monkeypatch, vercel: bool) -> tuple[float, SlowPingTransport]:
    if vercel:
        monkeypatch.setenv("VERCEL", "1")
    else:
        monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(usage, "PING_WAIT_SECONDS", 0.6)
    transport = SlowPingTransport(delay=1.0)
    shared = EidolumClient(base_url="https://api.test", transport=transport)
    app = create_app(client_factory=lambda: shared, report_usage=True)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        started = time.monotonic()
        r = await http.post(
            "/mcp",
            json=_body("tools/call", 1, {"name": "eidolum_overview", "arguments": {}}),
            headers=HEADERS,
        )
        took = time.monotonic() - started
        assert r.status_code == 200 and not r.json()["result"].get("isError")
        if not vercel:
            # The ping still goes out, after the answer.
            for _ in range(40):
                if transport.pings:
                    break
                await asyncio.sleep(0.05)
            assert transport.pings == 1
    await shared.aclose()
    return took, transport


async def test_always_on_host_does_not_hold_the_answer_for_the_ping(monkeypatch):
    took, _ = await _timed_overview(monkeypatch, vercel=False)
    assert took < 0.5, took


async def test_serverless_host_still_waits_briefly_for_the_ping(monkeypatch):
    took, _ = await _timed_overview(monkeypatch, vercel=True)
    assert 0.5 <= took < 1.0, took


async def test_always_on_host_does_not_hold_a_person_answer_for_its_gap_note(monkeypatch):
    """D1 (found while measuring, 2026-12-20): every eidolum_get_forecaster
    answer also sends a gap note ("interest in this forecaster"), and it was
    awaited (up to PING_WAIT_SECONDS) on every host. On an always-on host it
    now goes out after the answer, like the usage ping."""
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(usage, "PING_WAIT_SECONDS", 0.6)
    transport = SlowPingTransport(delay=1.0)
    shared = EidolumClient(base_url="https://api.test", transport=transport)
    app = create_app(client_factory=lambda: shared, report_usage=True)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://mcp.test"
    ) as http:
        started = time.monotonic()
        r = await http.post(
            "/mcp",
            json=_body("tools/call", 1, {"name": "eidolum_get_forecaster", "arguments": {"forecaster": "1106"}}),
            headers=HEADERS,
        )
        took = time.monotonic() - started
        assert r.status_code == 200 and not r.json()["result"].get("isError")
        assert took < 0.5, took
        for _ in range(40):
            if transport.pings >= 2:
                break
            await asyncio.sleep(0.05)
        assert transport.pings == 2  # the gap note and the usage ping, both after
    await shared.aclose()


# ── start command ───────────────────────────────────────────────────────────


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_python_app_py_serves_on_port():
    """Railway runs `python app.py` (Procfile); it must listen on $PORT."""
    port = _free_port()
    env = {**os.environ, "PORT": str(port), "HOST": "127.0.0.1", "EIDOLUM_MCP_USAGE": "off"}
    proc = subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        body = None
        for _ in range(60):
            try:
                body = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1).json()
                break
            except httpx.HTTPError:
                time.sleep(0.2)
        assert body and body["ok"] is True, proc.stdout.read1() if proc.stdout else ""
        r = httpx.post(f"http://127.0.0.1:{port}/mcp", json=_body("tools/list"), headers=HEADERS, timeout=5)
        assert r.status_code == 200 and len(r.json()["result"]["tools"]) >= 14
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_start_files_for_an_always_on_host():
    assert (ROOT / "Procfile").read_text().strip() == "web: python app.py"
    assert (ROOT / ".python-version").read_text().strip().startswith("3.")
    assert '"uvicorn' in (ROOT / "pyproject.toml").read_text()


def test_no_vercel_only_wording_left_in_the_hosted_app():
    src = (ROOT / "src" / "eidolum_mcp" / "http_app.py").read_text()
    assert "300 s" not in src.replace("300 s timeouts", "")
    assert "Vercel ends" not in src
    from eidolum_mcp.http_app import REQUEST_DEADLINE_SECONDS

    assert REQUEST_DEADLINE_SECONDS == 60


@pytest.mark.parametrize("path", ["server.json", "README.md"])
def test_old_address_is_still_published_until_the_flip(path):
    """PR 1 of 2 changes no published address (the flip PR does)."""
    assert hosting.OLD_PUBLIC_MCP_URL in (ROOT / path).read_text()
    data = json.loads((ROOT / "server.json").read_text())
    assert data["remotes"][0]["url"] == hosting.OLD_PUBLIC_MCP_URL


async def test_sweep_can_ask_a_hosted_address():
    """The hosted-check workflow sweeps through a real /mcp address; the same
    questions reach the same tools as the in-process sweep."""
    import uvicorn

    sys.path.insert(0, str(ROOT / "scripts"))
    import live_sweep

    api = FakeAPI({"/api/mcp/usage": (204, None)})
    app = create_app(client_factory=api.client, report_usage=False,
                     rate_limit=hosting.RateLimit(per_minute=0, ceiling=0))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(100):
            if server.started:
                break
            await asyncio.sleep(0.05)
        hosted = await live_sweep.run(url=f"http://127.0.0.1:{port}/mcp-test", pause=0)
    finally:
        server.should_exit = True
        await task
    local = await live_sweep.run(FakeAPI().client, pause=0)
    assert [(r["tool"], r["asked"]) for r in hosted] == [(r["tool"], r["asked"]) for r in local]
    assert sum(1 for r in hosted if r.get("answer")) == sum(1 for r in local if r.get("answer")) > 5
