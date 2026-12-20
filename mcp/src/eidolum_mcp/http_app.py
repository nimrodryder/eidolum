"""Hosted version: the same tools over MCP's Streamable HTTP transport.

People add one URL (hosting.PUBLIC_MCP_URL) as a connector in Claude,
ChatGPT, Cursor and other apps; nothing is installed on their machine.
Stateless and JSON-only, so it needs no session storage and runs the same on
an always-on service (Railway, see HOSTING.md) or a serverless host.

Run locally:  uvicorn eidolum_mcp.http_app:app --port 8000
On the host:  python app.py   (reads $PORT)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import weakref
from collections.abc import Callable

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__, hosting, privacy, usage
from .client import EidolumClient
from .entra_auth import (
    EntraConfig,
    EntraTokenVerifier,
    KeyResolver,
    auth_settings,
    config_from_env,
)
from .server import build_server

# Successful API reads are reused for this long across all users, which keeps
# the shared connector well inside api.eidolum.com's per-IP rate limits.
CACHE_SECONDS = 300

# One tool call makes at most a handful of API reads of 20 s each, so a
# request still running after this is stuck, not slow: answer it with an
# error instead of holding the connection (and, on a serverless host, the
# function) open.
REQUEST_DEADLINE_SECONDS = 60

# Eidolum's own connector tests use this address instead of /mcp, so their
# calls are counted apart from people's (usage.TEST_SCOPE_KEY). Same tools,
# same answers. Set EIDOLUM_MCP_TEST_PATH on the host to use another path.
DEFAULT_TEST_PATH = "/mcp-test"


def test_path() -> str:
    raw = (os.environ.get("EIDOLUM_MCP_TEST_PATH") or DEFAULT_TEST_PATH).strip()
    return "/" + raw.strip("/") if raw.strip("/") else DEFAULT_TEST_PATH


# Keyed by the loop object itself, not id(loop): a closed loop's id can be
# reused by a new loop, which would hand that loop a client whose connections
# belong to the dead one.
_clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, EidolumClient] = (
    weakref.WeakKeyDictionary()
)


def _shared_client() -> EidolumClient:
    """One HTTP client (and cache) per event loop, reused across requests."""
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None:
        client = EidolumClient(
            cache_seconds=CACHE_SECONDS, api_headers=hosting.site_key_headers()
        )
        _clients[loop] = client
    return client


def quiet_logs() -> None:
    """The hosted server keeps nothing about who asked what (README). By
    default httpx logs every API URL at INFO, which puts people's search text,
    tickers and video ids in the host's logs, and the MCP SDK logs each failed
    tool's error text, which quotes what was asked. Warnings and errors still
    show."""
    for name in ("httpx", "httpcore", "mcp", "mcp.server"):
        logging.getLogger(name).setLevel(logging.WARNING)


TOO_MANY = "Too many requests from your address. Wait a minute, then try again."
BUSY = "Eidolum's connector is busy. Wait a minute, then try again."


class HostedGuard:
    """Three limits around the MCP app.

    - GET /mcp gets 405. In stateless mode there is no server-to-client
      stream, but the SDK would hold a GET open as an empty event stream
      until the host cut it (Vercel logged these as 300 s timeouts). The
      spec lets a server answer 405 instead.
    - POST /mcp is counted per address and for the whole service
      (hosting.RateLimit): past the limit it gets 429 with a plain sentence.
      An abuse stop, set high: one AI app's users share its addresses.
    - Any other /mcp request that runs past REQUEST_DEADLINE_SECONDS is cut
      with a JSON-RPC error, so a stuck request cannot hold the connection.
    """

    def __init__(
        self,
        app: ASGIApp,
        deadline: float = REQUEST_DEADLINE_SECONDS,
        limit: hosting.RateLimit | None = None,
    ):
        self.app = app
        self.deadline = deadline
        self.limit = limit if limit is not None else hosting.RateLimit.from_env()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "").rstrip("/") == test_path():
            # The internal test address: served as /mcp, counted as a test.
            scope = {**scope, "path": "/mcp", "raw_path": b"/mcp", usage.TEST_SCOPE_KEY: True}
        # Only the MCP endpoint itself: /.well-known/oauth-protected-resource/mcp
        # (Entra mode) also ends in /mcp and must stay a plain GET.
        if scope["type"] != "http" or scope.get("path", "").rstrip("/") != "/mcp":
            await self.app(scope, receive, send)
            return
        if scope.get("method") == "GET":
            await Response(
                "This server has no event stream: send requests with POST.",
                status_code=405,
                headers={"Allow": "POST, DELETE"},
            )(scope, receive, send)
            return
        if scope.get("method") == "POST":
            address = hosting.caller_address(scope.get("headers") or [])
            refused = self.limit.refuse(address)
            if refused:
                body = json.dumps({
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32000, "message": TOO_MANY if refused == "address" else BUSY},
                })
                await Response(
                    body,
                    status_code=429,
                    media_type="application/json",
                    headers={"Retry-After": str(self.limit.seconds_left())},
                )(scope, receive, send)
                return
        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await asyncio.wait_for(self.app(scope, receive, tracking_send), self.deadline)
        except asyncio.TimeoutError:
            logging.getLogger(__name__).warning(
                "Request to %s passed %s s and was cut", scope.get("path"), self.deadline
            )
            if not started:
                body = json.dumps({
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {
                        "code": -32603,
                        "message": "Eidolum took too long to answer. Try again in a minute.",
                    },
                })
                await Response(body, status_code=504, media_type="application/json")(
                    scope, receive, send
                )


LANDING = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Eidolum MCP connector</title>
<link rel="icon" type="image/svg+xml" href="https://www.eidolum.com/plugin-icon.svg">
<link rel="icon" type="image/png" sizes="512x512" href="https://www.eidolum.com/plugin-icon-512.png">
<link rel="apple-touch-icon" href="https://www.eidolum.com/plugin-icon-512.png">
<style>body{font-family:system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 16px;
line-height:1.55;color:#e8e6e1;background:#0d0f13}a{color:#D4A843}code{background:#1c1f26;
padding:2px 6px;border-radius:4px}</style></head><body>
<h1>Eidolum for AI assistants</h1>
<p>Ask your AI assistant whether a stock forecaster is usually right. This is an
<a href="https://modelcontextprotocol.io">MCP</a> server with read-only tools over
<a href="https://www.eidolum.com">Eidolum</a>'s checked track records.</p>
<p><b>Connector URL:</b> <code>https://{host}/mcp</code></p>
<p><b>Claude</b> (web, desktop, mobile): Settings &rarr; Connectors &rarr; Add custom connector
&rarr; paste the URL. No account, key or install needed.</p>
<p>Setup for other apps and what the tools return:
<a href="https://github.com/nimrodryder/eidolum/tree/main/mcp">github.com/nimrodryder/eidolum/tree/main/mcp</a></p>
<p><a href="/privacy">Privacy: exactly what the connector sends to Eidolum</a>{terms}</p>
<p style="color:#888;font-size:13px">Version {version}. Not investment advice.</p>
</body></html>"""


def create_app(
    client_factory: Callable[[], EidolumClient] | None = None,
    report_usage: bool | None = None,
    entra: EntraConfig | None = None,
    resolve_key: KeyResolver | None = None,
    rate_limit: hosting.RateLimit | None = None,
) -> Starlette:
    """Build the ASGI app. Tests pass a fake API client.

    ``entra`` (default: read from the environment, normally None) requires an
    Entra ID bearer token on /mcp; see entra_auth.py. ``rate_limit`` defaults
    to hosting.RateLimit.from_env().
    """
    entra = entra if entra is not None else config_from_env()
    server = build_server(
        token_verifier=EntraTokenVerifier(entra, resolve_key) if entra else None,
        auth=auth_settings(entra) if entra else None,
        client_factory=client_factory or _shared_client,
        mode="hosted",
        report_usage=report_usage,
        close_client=False,
    )

    @server.custom_route("/", methods=["GET"], include_in_schema=False)
    async def landing(request: Request) -> Response:
        host = request.headers.get("host", "mcp.eidolum.com")
        terms = (' &middot; <a href="https://www.eidolum.com/terms">Terms</a>'
                 if hosting.site_links_on() else "")
        return HTMLResponse(
            LANDING.replace("{host}", host).replace("{version}", __version__).replace("{terms}", terms)
        )

    @server.custom_route("/privacy", methods=["GET"], include_in_schema=False)
    async def privacy_page(request: Request) -> Response:
        host = request.headers.get("host") or "mcp.eidolum.com"
        return HTMLResponse(privacy.privacy_html(f"https://{host}/mcp", __version__))

    @server.custom_route(
        "/.well-known/openai-apps-challenge", methods=["GET"], include_in_schema=False
    )
    async def openai_challenge(_request: Request) -> Response:
        """ChatGPT's app submission checks domain ownership by fetching this
        path at the root of the connector's host. The token comes from the
        host's OPENAI_APPS_CHALLENGE variable; none set = 404."""
        token = (os.environ.get("OPENAI_APPS_CHALLENGE") or "").strip()
        if not token:
            return Response("Not found", status_code=404)
        return PlainTextResponse(token)

    @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(_request: Request) -> Response:
        return JSONResponse({
            "ok": True,
            "version": __version__,
            "address": hosting.public_mcp_url(),
            # Whether the API's site key is set on this host (never its value).
            "site_key": bool(hosting.site_key_headers()),
        })

    quiet_logs()
    inner = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        # A public server reached through several host names (the host's own
        # domain, mcp.eidolum.com, an old address that forwards here).
        # DNS-rebinding protection is for localhost servers.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )
    # Starlette's lifespan (which starts the MCP session manager) must still
    # reach the inner app, so the guard wraps the ASGI callable and passes
    # every non-HTTP scope through untouched.
    inner.add_middleware(HostedGuard, limit=rate_limit)
    return inner


app = create_app()
