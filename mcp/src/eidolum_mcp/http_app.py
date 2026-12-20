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
import contextlib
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

from . import __version__, hosting, privacy, request_page, try_page, usage
from .card import CARD_HTML
from .card_fonts import FONT_CSS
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




def create_app(
    client_factory: Callable[[], EidolumClient] | None = None,
    report_usage: bool | None = None,
    entra: EntraConfig | None = None,
    resolve_key: KeyResolver | None = None,
    rate_limit: hosting.RateLimit | None = None,
    try_limit: hosting.RateLimit | None = None,
    try_warm: bool | None = None,
) -> Starlette:
    """Build the ASGI app. Tests pass a fake API client.

    ``entra`` (default: read from the environment, normally None) requires an
    Entra ID bearer token on /mcp; see entra_auth.py. ``rate_limit`` defaults
    to hosting.RateLimit.from_env(); ``try_limit`` (the first page's own
    checks) to try_page.try_limit(). ``try_warm`` refreshes the page's
    examples in the background (default: EIDOLUM_TRY_WARM, on).
    """
    entra = entra if entra is not None else config_from_env()
    factory = client_factory or _shared_client
    counting = usage.enabled() if report_usage is None else report_usage
    server = build_server(
        token_verifier=EntraTokenVerifier(entra, resolve_key) if entra else None,
        auth=auth_settings(entra) if entra else None,
        client_factory=factory,
        mode="hosted",
        report_usage=report_usage,
        close_client=False,
    )

    # ── the first page: "try it here" (try_page.py, Part H) ──────────────────
    tries = try_page.TryService(factory)
    checks = try_limit if try_limit is not None else try_page.try_limit()
    page_counts = try_page.page_count_limit()
    static = {"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"}
    no_index = {"X-Robots-Tag": "noindex", "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff"}

    def _address(request: Request) -> str | None:
        return hosting.caller_address(request.scope.get("headers") or [])

    def _refused(request: Request) -> Response | None:
        refused = checks.refuse(_address(request))
        if not refused:
            return None
        wait = checks.seconds_left()
        text = (try_page.TOO_MANY_CHECKS if refused == "address" else try_page.BUSY).format(s=wait)
        return JSONResponse({"error": text, "retry_after": wait}, status_code=429,
                            headers={**no_index, "Retry-After": str(wait)})

    @server.custom_route("/", methods=["GET"], include_in_schema=False)
    async def landing(request: Request) -> Response:
        if not page_counts.refuse(_address(request)):
            await try_page.count_event(factory, "page", counting)
        # The one public address (HR3), so a visitor who came in through the
        # host's own name still copies mcp.eidolum.com.
        body = try_page.page_html(
            hosting.public_mcp_url(), tries.example(0), links_on=hosting.site_links_on(), chatgpt=try_page.chatgpt_on()
        )
        return HTMLResponse(body, headers={
            "Content-Security-Policy": try_page.PAGE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-cache",
        })

    @server.custom_route("/try.js", methods=["GET"], include_in_schema=False)
    async def try_js(_request: Request) -> Response:
        return Response(try_page.TRY_JS, media_type="text/javascript", headers=static)

    @server.custom_route("/try.css", methods=["GET"], include_in_schema=False)
    async def try_css(_request: Request) -> Response:
        return Response(try_page.TRY_CSS, media_type="text/css", headers=static)

    @server.custom_route("/try-fonts.css", methods=["GET"], include_in_schema=False)
    async def try_fonts(_request: Request) -> Response:
        return Response(FONT_CSS, media_type="text/css", headers=static)

    @server.custom_route("/card", methods=["GET"], include_in_schema=False)
    async def card_page(_request: Request) -> Response:
        """The same card the AI apps draw, for the first page's frame."""
        return HTMLResponse(CARD_HTML, headers={
            **static, "Content-Security-Policy": try_page.CARD_CSP, "X-Robots-Tag": "noindex",
        })

    @server.custom_route("/try", methods=["POST"], include_in_schema=False)
    async def try_check(request: Request) -> Response:
        """The visitor's own symbols, through the plug-in's portfolio check.

        POST with the symbols in the body, never in the web address: the
        host's request log keeps every address line with the caller's network
        address for 90 days (BR9). Takes JSON {"tickers": "NVDA AAPL"} (the
        page) or a plain form post (no script). The symbols are not logged
        and not counted; only "try_own" is."""
        stop = _refused(request)
        if stop:
            return stop
        raw = None
        form_post = not request.headers.get("content-type", "").startswith("application/json")
        with contextlib.suppress(Exception):
            body = await request.body()
            if len(body) <= 2000:
                if request.headers.get("content-type", "").startswith("application/json"):
                    value = json.loads(body).get("tickers")
                else:
                    from urllib.parse import parse_qs
                    value = (parse_qs(body.decode("utf-8")).get("tickers") or [None])[0]
                if isinstance(value, list):
                    value = " ".join(str(v) for v in value)
                raw = value if isinstance(value, str) else None
        try:
            symbols = try_page.parse_symbols(raw)
        except try_page.TryInputError as e:
            return JSONResponse({"error": str(e)}, status_code=422, headers=no_index)
        try:
            payload = await tries.check(symbols)
        except Exception:
            logging.getLogger(__name__).warning("First-page check failed")
            return JSONResponse({"error": try_page.FAILED}, status_code=502, headers=no_index)
        await try_page.count_event(factory, "try_own", counting)
        if form_post and "application/json" not in request.headers.get("accept", ""):
            # A browser without script posted the form: a page, not JSON (HR7).
            return HTMLResponse(try_page.NO_SCRIPT_HTML, headers=no_index)
        return JSONResponse(payload, headers=no_index)

    @server.custom_route("/try/example", methods=["GET"], include_in_schema=False)
    async def try_example(request: Request) -> Response:
        stop = _refused(request)
        if stop:
            return stop
        try:
            n = int(request.query_params.get("n", "0"))
        except ValueError:
            n = -1
        payload = tries.example(n)
        if payload is None:
            return Response(status_code=204, headers=no_index)
        await try_page.count_event(factory, "try_example", counting)
        return JSONResponse(payload, headers=no_index)

    @server.custom_route("/try/event", methods=["POST"], include_in_schema=False)
    async def try_event(request: Request) -> Response:
        """A button on the page was used (closed list). Sent on by this host,
        so the browser never talks to the API."""
        stop = _refused(request)
        if stop:
            return stop
        event = request.query_params.get("e", "")
        if event not in try_page.BROWSER_EVENTS:
            return JSONResponse({"error": "Unknown event."}, status_code=422, headers=no_index)
        await try_page.count_event(factory, event, counting)
        return Response(status_code=204, headers=no_index)

    # ── "ask Eidolum to add it" (request_page.py, Part I3) ──────────────────
    asks = request_page.request_limit()

    @server.custom_route("/request", methods=["GET"], include_in_schema=False)
    async def request_form(_request: Request) -> Response:
        """The page. What to add rides after '#', so this GET carries nothing."""
        return HTMLResponse(request_page.page_html(), headers={
            "Content-Security-Policy": try_page.PAGE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex",
            "Cache-Control": "no-cache",
        })

    @server.custom_route("/request.js", methods=["GET"], include_in_schema=False)
    async def request_js(_request: Request) -> Response:
        return Response(request_page.REQUEST_JS, media_type="text/javascript", headers=static)

    @server.custom_route("/request", methods=["POST"], include_in_schema=False)
    async def request_send(request: Request) -> Response:
        """One request the person sent by pressing the button: in the body,
        never in the web address. Not logged here; passed to Eidolum's lists."""
        is_json = request.headers.get("content-type", "").startswith("application/json")
        wants_page = not is_json and "application/json" not in request.headers.get("accept", "")

        def answer(text: str, status: int = 200, extra: dict[str, str] | None = None) -> Response:
            if wants_page:
                return HTMLResponse(request_page.result_html(text), status_code=status,
                                    headers={**no_index, **(extra or {})})
            key = "message" if status == 200 else "error"
            return JSONResponse({key: text}, status_code=status, headers={**no_index, **(extra or {})})

        refused = asks.refuse(_address(request))
        if refused:
            wait = asks.seconds_left()
            return answer(request_page.TOO_MANY.format(s=wait), 429, {"Retry-After": str(wait)})
        kind = value = None
        with contextlib.suppress(Exception):
            body = await request.body()
            if len(body) <= 2000:
                if is_json:
                    got = json.loads(body)
                else:
                    from urllib.parse import parse_qs

                    got = {k: (v or [None])[0] for k, v in parse_qs(body.decode("utf-8")).items()}
                if isinstance(got, dict):
                    kind, value = got.get("kind"), got.get("value")
        try:
            kind, value = request_page.clean(kind, value)
            text = await request_page.forward(factory(), kind, value)
        except request_page.RequestInputError as e:
            return answer(str(e), 422)
        except Exception:
            logging.getLogger(__name__).warning("Request page: could not reach Eidolum")
            return answer(request_page.FAILED, 502)
        return answer(text)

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

    # The first page's in-process client and example refresh live as long as
    # the app does, inside the MCP session manager's lifespan.
    outer_lifespan = inner.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        async with outer_lifespan(app) as state, tries.running(warm=try_warm):
            yield state

    inner.router.lifespan_context = lifespan
    inner.state.try_service = tries
    return inner


app = create_app()
