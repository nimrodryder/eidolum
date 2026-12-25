"""Per-visitor hourly read budget for the public API.

The per-route limits (rate_limit.py, e.g. 60/minute) stop bursts, but one
address can still read every page of every list by staying just under them
all day. This adds one shared budget per visitor across all public GET
routes: past API_HOURLY_BUDGET requests in the current hour the visitor gets
429 with a Retry-After header until the hour turns.

Settings (environment):
  API_HOURLY_BUDGET   requests one visitor may make per hour across /api/*
                      GETs. 0 or unset = off (the default).
  API_BUDGET_MAX_KEYS visitors tracked per hour before new ones share one
                      "overflow" bucket (default 50000), so memory stays small.

The visitor is the same key the per-route limits use (rate_limit.client_ip_key):
the caller's address, or for the site's own server with a valid site key the
visitor's address it passes on. Cached-page refreshes from the site's server
(site-render buckets) are not counted. Admin, auth and health routes are not
counted. Counts live in this process's memory, like the per-route limits, so
with several workers each worker keeps its own count.
"""
from __future__ import annotations

import json
import logging
import math
import os
import time

from starlette.requests import Request

from rate_limit import client_ip_key

log = logging.getLogger(__name__)

SKIP_PREFIXES = ("/api/admin", "/api/auth", "/api/health", "/api/public/flags")


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


class HourlyBudget:
    """Fixed one-hour windows, in memory."""

    def __init__(self, per_hour: int, max_keys: int = 50_000, clock=time.time):
        self.per_hour = per_hour
        self.max_keys = max_keys
        self.clock = clock
        self._window = -1.0
        self._counts: dict[str, int] = {}
        self._warned: set[str] = set()

    def seconds_left(self) -> int:
        return max(1, math.ceil(3600 - (self.clock() - self._window)))

    def take(self, key: str) -> bool:
        """Count one request. False = this visitor is over budget."""
        now = self.clock()
        window = now - (now % 3600)
        if window != self._window:
            self._window, self._counts, self._warned = window, {}, set()
        if key not in self._counts and len(self._counts) >= self.max_keys:
            key = "overflow"
        count = self._counts.get(key, 0)
        if count >= self.per_hour:
            if key not in self._warned:
                self._warned.add(key)
                log.warning("[read-budget] visitor over %d requests this hour", self.per_hour)
            return False
        self._counts[key] = count + 1
        return True


def counted(method: str, path: str) -> bool:
    if method != "GET" or not path.startswith("/api/"):
        return False
    return not path.startswith(SKIP_PREFIXES)


class ReadBudgetMiddleware:
    def __init__(self, app, budget: HourlyBudget | None = None):
        self.app = app
        if budget is None:
            per_hour = _int_env("API_HOURLY_BUDGET", 0)
            budget = HourlyBudget(per_hour, _int_env("API_BUDGET_MAX_KEYS", 50_000)) if per_hour else None
        self.budget = budget

    async def __call__(self, scope, receive, send):
        if (
            self.budget is None
            or scope.get("type") != "http"
            or not counted(scope.get("method", ""), scope.get("path", ""))
        ):
            await self.app(scope, receive, send)
            return
        try:
            key = client_ip_key(Request(scope))
        except Exception:
            key = None
        if not key or str(key).startswith("site-render:") or self.budget.take(str(key)):
            await self.app(scope, receive, send)
            return
        body = json.dumps({
            "detail": "Too many requests from this address this hour. Please try again later.",
        }).encode()
        await send({
            "type": "http.response.start",
            "status": 429,
            "headers": [
                (b"content-type", b"application/json"),
                (b"retry-after", str(self.budget.seconds_left()).encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        })
        await send({"type": "http.response.body", "body": body})
