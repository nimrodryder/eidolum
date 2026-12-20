"""Settings for the hosted connector that do not depend on one host.

The hosted app runs as an always-on service (Railway, root directory mcp/,
see HOSTING.md). It used to run on Vercel; nothing here assumes either.

Everything is read from the environment so the same code runs locally, in
tests and on the host:

  EIDOLUM_MCP_PUBLIC_URL      the address people add as a connector
                              (default PUBLIC_MCP_URL below)
  EIDOLUM_SITE_KEY            the API's SITE_SERVER_KEY. When set, every API
                              read carries it, so the API spreads the hosted
                              service over its "site render" buckets instead
                              of one per-IP bucket for all users. Unset (the
                              default, and always on people's own computers)
                              = no header.
  EIDOLUM_MCP_RATE_PER_MINUTE requests one address may send to /mcp per minute
                              (default 300; 0 turns the limit off)
  EIDOLUM_MCP_RATE_CEILING    requests the whole service takes per minute
                              (default 3000; 0 = no ceiling)
  EIDOLUM_MCP_IP_HEADER       header the host puts the caller's address in
                              (default x-real-ip, which Railway sets)
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field

# The one public address of the hosted connector. server.json, the README,
# the site's /claude page and the landing page should all show this value.
PUBLIC_MCP_URL = "https://mcp.eidolum.com/mcp"
# Where the connector was first published (Vercel). Kept so a forwarder there
# can send old connectors to PUBLIC_MCP_URL.
OLD_PUBLIC_MCP_URL = "https://eidolum-mcp.vercel.app/mcp"

DEFAULT_RATE_PER_MINUTE = 300
DEFAULT_RATE_CEILING = 3000
DEFAULT_IP_HEADER = "x-real-ip"

SITE_KEY_HEADER = "X-Eidolum-Site-Key"


def public_mcp_url() -> str:
    raw = (os.environ.get("EIDOLUM_MCP_PUBLIC_URL") or "").strip()
    return raw.rstrip("/") if raw else PUBLIC_MCP_URL


# "Ask Eidolum to add it" (Part I3): a page on the plug-in's own host. What
# to add rides after "#", which a browser never sends to any server; the page
# sends it only when the person presses the button, in the request body.
REQUEST_PATH = "/request"
REQUEST_KINDS = ("name", "video", "c")


def request_base() -> str:
    """https://<plug-in host>/request, from the public address."""
    url = public_mcp_url()
    scheme, _, rest = url.partition("://")
    host = rest.split("/", 1)[0]
    return f"{scheme}://{host}{REQUEST_PATH}" if scheme and host else PUBLIC_MCP_URL.rsplit("/", 1)[0] + REQUEST_PATH


def request_url(kind: str, value: str) -> str | None:
    """The request page with what to add after '#'; None for anything else."""
    from urllib.parse import quote

    if kind not in REQUEST_KINDS or not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or len(text) > 120:
        return None
    return f"{request_base()}#{kind}={quote(text, safe='')}"


def site_key_headers() -> dict[str, str]:
    """The API's site key, when the host has one. Never a caller's address:
    connector traffic from an AI app comes from that app's shared addresses,
    and an address a caller can set is not worth vouching for."""
    key = (os.environ.get("EIDOLUM_SITE_KEY") or "").strip()
    return {SITE_KEY_HEADER: key} if key else {}


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def ip_header() -> str:
    raw = (os.environ.get("EIDOLUM_MCP_IP_HEADER") or "").strip().lower()
    return raw or DEFAULT_IP_HEADER


@dataclass
class RateLimit:
    """An abuse stop, not a fairness rule: per address per minute, plus a
    ceiling for the whole service. Fixed one-minute windows, in memory (one
    process). Addresses come only from the host's header; a request without
    it shares the bucket "unknown"."""

    per_minute: int = DEFAULT_RATE_PER_MINUTE
    ceiling: int = DEFAULT_RATE_CEILING
    clock: object = time.monotonic
    max_addresses: int = 20_000
    _window: float = field(default=-1.0, init=False)
    _counts: dict[str, int] = field(default_factory=dict, init=False)
    _total: int = field(default=0, init=False)

    @classmethod
    def from_env(cls) -> RateLimit:
        return cls(
            per_minute=_int_env("EIDOLUM_MCP_RATE_PER_MINUTE", DEFAULT_RATE_PER_MINUTE),
            ceiling=_int_env("EIDOLUM_MCP_RATE_CEILING", DEFAULT_RATE_CEILING),
        )

    def seconds_left(self) -> int:
        return max(1, math.ceil(60 - (self.clock() - self._window)))

    def refuse(self, address: str | None) -> str | None:
        """Count one request. None = let it through; "address" = this address
        is over its limit; "service" = the whole service is over its ceiling."""
        if not self.per_minute and not self.ceiling:
            return None
        now = self.clock()
        window = now - (now % 60)
        if window != self._window:
            self._window, self._counts, self._total = window, {}, 0
        key = address or "unknown"
        if key not in self._counts and len(self._counts) >= self.max_addresses:
            key = "overflow"
        count = self._counts.get(key, 0)
        if self.per_minute and count >= self.per_minute:
            return "address"
        if self.ceiling and self._total >= self.ceiling:
            return "service"
        self._counts[key] = count + 1
        self._total += 1
        return None


def caller_address(headers: list[tuple[bytes, bytes]], header: str | None = None) -> str | None:
    """The caller's address from the host's header only (first value)."""
    name = (header or ip_header()).encode()
    for k, v in headers:
        if k.lower() == name:
            value = v.decode("latin-1").split(",")[0].strip()
            return value[:64] or None
    return None


def serverless() -> bool:
    """True on a host that may freeze the process once the answer is sent
    (Vercel sets VERCEL=1). There, work after the answer is not reliable."""
    return bool((os.environ.get("VERCEL") or "").strip())


def site_links_on() -> bool:
    """Links to www.eidolum.com on the plug-in's own pages (EIDOLUM_SITE_LINKS).

    Off by default while the site answers 402 (Vercel paused, 2026-12-20): no
    link on these pages may lead to an error page. Turn on with
    EIDOLUM_SITE_LINKS=on once the site is back.
    """
    return os.environ.get("EIDOLUM_SITE_LINKS", "off").strip().lower() in {"on", "1", "true", "yes"}
