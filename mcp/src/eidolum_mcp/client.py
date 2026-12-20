"""Thin async client for Eidolum's public, read-only JSON API.

Data is only read with GET requests. The only other requests are the
anonymous usage ping and gap note (see usage.py). No account or cookie is
used. The hosted service alone may send the API's site key (hosting.py), so
the API does not count all its users as one address; a copy on someone's own
computer never does.
"""

from __future__ import annotations

import asyncio
import copy
import os
import time
from typing import Any

import httpx

from . import __version__

DEFAULT_API_BASE = "https://api.eidolum.com"
SITE_BASE = "https://www.eidolum.com"
TIMEOUT_SECONDS = 20.0
# The API gives up on a slow query after a few seconds (HTTP 504) but the same
# query is usually fast the second time, so one retry after a short pause.
RETRY_STATUS = (502, 503, 504)
RETRY_PAUSE_SECONDS = 1.5
USAGE_PATH = "/api/mcp/usage"
GAP_PATH = "/api/mcp/demand"


class EidolumAPIError(Exception):
    """Raised with a message an AI agent can act on."""


class NotFound(EidolumAPIError):
    pass


def api_base() -> str:
    return os.environ.get("EIDOLUM_API_BASE", DEFAULT_API_BASE).rstrip("/")


class EidolumClient:
    def __init__(
        self,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        cache_seconds: float = 0.0,
        cache_size: int = 512,
        retry_pause: float = RETRY_PAUSE_SECONDS,
        api_headers: dict[str, str] | None = None,
    ):
        self._retry_pause = retry_pause
        # Optional short-lived cache of successful GETs. The hosted server
        # turns it on so many users asking about the same forecaster cost the
        # API one request, not one each.
        self._cache_seconds = cache_seconds
        self._cache_size = cache_size
        self._cache: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[float, Any]] = {}
        self._client = httpx.AsyncClient(
            base_url=(base_url or api_base()),
            timeout=TIMEOUT_SECONDS,
            transport=transport,
            headers={
                "Accept": "application/json",
                "User-Agent": f"eidolum-mcp/{__version__}",
            },
            follow_redirects=True,
            event_hooks={"request": [self._api_only_headers]},
        )
        # Headers only the API itself may see (the hosted service's site key,
        # hosting.py). Added per request when the request goes to the API's
        # own host, so a redirect to another host never carries them.
        self._api_headers = dict(api_headers or {})
        self._api_host = self._client.base_url.host

    async def _api_only_headers(self, request: httpx.Request) -> None:
        for name, value in self._api_headers.items():
            if request.url.host == self._api_host:
                request.headers[name] = value
            else:
                request.headers.pop(name, None)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def report_usage(
        self, tool: str, mode: str, client: str | None, **extra: Any
    ) -> None:
        """Anonymous usage ping (see usage.py): the tool, hosted/local, the app,
        and how the call went (outcome, input kind, cards, version, and for a
        failed or empty call its public arguments). Errors are the caller's to
        ignore."""
        body = {"tool": tool, "mode": mode, "client": client}
        body.update({k: v for k, v in extra.items() if v is not None})
        await self._client.post(USAGE_PATH, json=body, timeout=5.0)

    async def report_gap(self, note: dict[str, Any]) -> None:
        """Anonymous gap note (see usage.py): what an answer lacked, nothing
        about who asked. Errors are the caller's to ignore."""
        await self._client.post(
            GAP_PATH,
            json={k: v for k, v in note.items() if v is not None},
            timeout=5.0,
        )

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        key = (path, tuple(sorted((str(k), str(v)) for k, v in clean.items())))
        if self._cache_seconds > 0:
            hit = self._cache.get(key)
            if hit is not None and hit[0] > time.monotonic():
                return copy.deepcopy(hit[1])
        body = await self._fetch(path, clean)
        if self._cache_seconds > 0:
            if len(self._cache) >= self._cache_size:
                now = time.monotonic()
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
                if len(self._cache) >= self._cache_size:
                    self._cache.clear()
            self._cache[key] = (time.monotonic() + self._cache_seconds, copy.deepcopy(body))
        return body

    async def _fetch(self, path: str, clean: dict[str, Any]) -> Any:
        try:
            resp = await self._client.get(path, params=clean)
            if resp.status_code in RETRY_STATUS:
                await asyncio.sleep(self._retry_pause)
                resp = await self._client.get(path, params=clean)
        except httpx.TimeoutException as e:
            raise EidolumAPIError(
                "Eidolum did not answer in time. Try again in a minute."
            ) from e
        except httpx.HTTPError as e:
            raise EidolumAPIError(
                f"Could not reach Eidolum ({type(e).__name__}). Check the internet connection."
            ) from e

        if resp.status_code == 404:
            detail = _detail(resp) or "Not found"
            raise NotFound(detail)
        if resp.status_code == 429:
            raise EidolumAPIError(
                "Eidolum's rate limit was hit. Wait a minute, then retry with fewer calls."
            )
        if resp.status_code == 503 and _detail(resp):
            # e.g. "This summary is still being built. Try again in a minute."
            raise EidolumAPIError(_detail(resp))
        if resp.status_code >= 400:
            raise EidolumAPIError(
                f"Eidolum returned HTTP {resp.status_code}. Try again later."
            )
        try:
            return resp.json()
        except ValueError as e:
            raise EidolumAPIError(
                "Eidolum returned a response that was not JSON."
            ) from e


def _detail(resp: httpx.Response) -> str | None:
    try:
        body = resp.json()
    except ValueError:
        return None
    if isinstance(body, dict) and isinstance(body.get("detail"), str):
        return body["detail"]
    return None
