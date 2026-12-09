"""Thin async client for Eidolum's public, read-only JSON API.

Only GET requests are ever made. No API key, account or cookie is used.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from . import __version__

DEFAULT_API_BASE = "https://api.eidolum.com"
SITE_BASE = "https://www.eidolum.com"
TIMEOUT_SECONDS = 20.0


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
    ):
        self._client = httpx.AsyncClient(
            base_url=(base_url or api_base()),
            timeout=TIMEOUT_SECONDS,
            transport=transport,
            headers={
                "Accept": "application/json",
                "User-Agent": f"eidolum-mcp/{__version__}",
            },
            follow_redirects=True,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        try:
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
