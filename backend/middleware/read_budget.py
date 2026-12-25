"""Per-visitor hourly read budget for the public API.

The per-route limits (rate_limit.py, e.g. 60/minute) stop bursts, but one
address can still read every page of every list by staying just under them
all day. This adds one shared budget per visitor across all public GET
routes: past API_HOURLY_BUDGET requests in the current hour the visitor gets
429 with a Retry-After header until the hour turns.

Settings (environment):
  API_HOURLY_BUDGET   requests one visitor may make per hour across /api/*
                      GETs. Default 1200. 0 = off (no counting at all).
  API_HOURLY_BUDGET_MODE
                      "watch" (the default) only counts and logs: nobody is
                      refused, and
                      the admin check page (/api/admin/client-address) shows
                      the busiest visitors this hour, so the budget can be
                      tried for a day before it refuses anyone.
                      "enforce" answers 429 past the budget.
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

import collections
import ipaddress
import json
import logging
import math
import os
import time

from starlette.requests import Request

from rate_limit import client_ip_key

log = logging.getLogger(__name__)

SKIP_PREFIXES = ("/api/admin", "/api/auth", "/api/health", "/api/public/flags")
MODES = ("enforce", "watch")
DEFAULT_PER_HOUR = 1200

# The budget the running app uses, for the admin check page. None = off.
current_budget: "HourlyBudget | None" = None
current_mode: str = "off"


def budget_mode() -> str:
    raw = (os.environ.get("API_HOURLY_BUDGET_MODE") or "").strip().lower()
    return raw if raw in MODES else "watch"


def mask_address(key: str) -> str:
    """Enough of an address to tell visitors apart on a screenshot, no more."""
    try:
        ip = ipaddress.ip_address(key)
    except ValueError:
        return key if key == "overflow" else "other"
    if ip.version == 4:
        return ".".join(str(ip).split(".")[:3]) + ".x"
    return ":".join(ip.exploded.split(":")[:3]) + ":…"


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
        self.started = clock()
        # One line per finished hour, newest last, so a single look at the
        # admin page covers the last day (memory only: a restart clears it).
        self._history: collections.deque = collections.deque(maxlen=24)

    def seconds_left(self) -> int:
        return max(1, math.ceil(3600 - (self.clock() - self._window)))

    def take(self, key: str) -> bool:
        """Count one request. False = this visitor is over budget."""
        now = self.clock()
        window = now - (now % 3600)
        if window != self._window:
            if self._window >= 0:
                self._history.append(self._summary())
            self._window, self._counts, self._warned = window, {}, set()
        if key not in self._counts and len(self._counts) >= self.max_keys:
            key = "overflow"
        # Every request is counted, also past the budget, so watch mode and
        # the admin page see the real peak.
        count = self._counts.get(key, 0) + 1
        self._counts[key] = count
        if count > self.per_hour:
            if key not in self._warned:
                self._warned.add(key)
                log.warning("[read-budget] visitor over %d requests this hour", self.per_hour)
            return False
        return True

    def _summary(self) -> dict:
        top_key, top = max(self._counts.items(), key=lambda kv: kv[1], default=(None, 0))
        return {
            "hour_start": int(self._window),
            "visitors": len(self._counts),
            "busiest": top,
            "busiest_who": mask_address(top_key) if top_key else None,
            "over": sum(1 for c in self._counts.values() if c > self.per_hour),
        }

    def history(self) -> list[dict]:
        """Finished hours (up to 24) plus the current one, newest first."""
        rows = list(self._history)
        now = self.clock()
        if self._window >= 0 and now - (now % 3600) == self._window:
            rows.append({**self._summary(), "current": True})
        return list(reversed(rows))

    def busiest(self, n: int = 5) -> list[dict]:
        """Top visitors in the current hour, addresses masked."""
        now = self.clock()
        if now - (now % 3600) != self._window:
            return []
        top = sorted(self._counts.items(), key=lambda kv: kv[1], reverse=True)[:n]
        return [{"who": mask_address(k), "requests": c} for k, c in top]

    def over_budget(self) -> int:
        now = self.clock()
        if now - (now % 3600) != self._window:
            return 0
        return sum(1 for c in self._counts.values() if c > self.per_hour)


def counted(method: str, path: str) -> bool:
    if method != "GET" or not path.startswith("/api/"):
        return False
    return not path.startswith(SKIP_PREFIXES)


class ReadBudgetMiddleware:
    def __init__(self, app, budget: HourlyBudget | None = None, mode: str | None = None):
        global current_budget, current_mode
        self.app = app
        if budget is None:
            per_hour = _int_env("API_HOURLY_BUDGET", DEFAULT_PER_HOUR)
            budget = HourlyBudget(per_hour, _int_env("API_BUDGET_MAX_KEYS", 50_000)) if per_hour else None
        self.budget = budget
        self.mode = (mode or budget_mode()) if budget is not None else "off"
        current_budget, current_mode = self.budget, self.mode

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
        if (
            not key
            or str(key).startswith("site-render:")
            or self.budget.take(str(key))
            or self.mode == "watch"
        ):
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
