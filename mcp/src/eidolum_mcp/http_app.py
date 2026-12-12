"""Hosted version: the same tools over MCP's Streamable HTTP transport.

People add one URL (https://<host>/mcp) as a connector in Claude, ChatGPT,
Cursor and other apps; nothing is installed on their machine. Stateless and
JSON-only, so it runs on serverless hosts (Vercel) with no session storage.

Run locally:  uvicorn eidolum_mcp.http_app:app --port 8000
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from . import __version__
from .client import EidolumClient
from .entra_auth import EntraConfig, EntraTokenVerifier, KeyResolver, auth_settings, config_from_env
from .server import build_server

# Successful API reads are reused for this long across all users, which keeps
# the shared connector well inside api.eidolum.com's per-IP rate limits.
CACHE_SECONDS = 300

_clients: dict[int, EidolumClient] = {}


def _shared_client() -> EidolumClient:
    """One HTTP client (and cache) per event loop, reused across requests."""
    loop_id = id(asyncio.get_running_loop())
    client = _clients.get(loop_id)
    if client is None:
        client = EidolumClient(cache_seconds=CACHE_SECONDS)
        _clients[loop_id] = client
    return client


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
<p style="color:#888;font-size:13px">Version {version}. Not investment advice.</p>
</body></html>"""


def create_app(
    client_factory: Callable[[], EidolumClient] | None = None,
    report_usage: bool | None = None,
    entra: EntraConfig | None = None,
    resolve_key: KeyResolver | None = None,
) -> Starlette:
    """Build the ASGI app. Tests pass a fake API client.

    ``entra`` (default: read from the environment, normally None) requires an
    Entra ID bearer token on /mcp; see entra_auth.py.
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
        return HTMLResponse(LANDING.replace("{host}", host).replace("{version}", __version__))

    @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(_request: Request) -> Response:
        return JSONResponse({"ok": True, "version": __version__})

    return server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        # A public server reached through many host names (vercel.app, a
        # custom domain). DNS-rebinding protection is for localhost servers.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )


app = create_app()
