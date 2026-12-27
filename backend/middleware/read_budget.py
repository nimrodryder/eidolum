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

Hour lines that survive a restart: every 10 minutes, and when the hour turns,
the process saves its line for the hour (masked address only) to the config
table (services/read_budget_store.py). The admin page joins the saved lines,
so its "last 24 hours" table keeps the hours from before a deploy. An hour
with a restart in it shows the two parts added up (visitors may count twice)
and is marked. A process that saw no requests (the worker) saves nothing.

Calls that come through the old site's Vercel edge proxy (frontend/api/edge.js)
reach us from Vercel's shared addresses, not the visitor's, and those paths
are cached boards and capped lists. They are not counted (EDGE_PATHS, kept
equal to the proxy's allowlist by a test), so enforcing can never block the
site's own Vercel addresses.

Call data meter: on the routes that hand out call rows by depth (an expert's
list, a firm's list, one call by id, disclosures) the bytes sent to each
visitor are added up per hour. Requests are a poor measure there: one answer
can hold 50 calls. Past API_HOURLY_DATA_MB megabytes in the hour the visitor
gets 429 on those routes only (API_DATA_BUDGET_MODE=enforce; "watch", the
default, only counts). Everything else on the site keeps working for them.
  API_HOURLY_DATA_MB  default 30 (about 600 expert pages an hour; a person
                      reads far fewer). 0 = off.

Each hour line also counts:
  deep   requests for an expert's list past its first page, or a site-wide
         list past page 1. People rarely go there; a copier must.
  bots   requests whose browser name says it is a search or AI crawler
         (Googlebot, bingbot, GPTBot ...). The name is not checked, so it is
         only a hint, but it tells which busy visitor is a search engine
         before the budget is enforced.
"""
from __future__ import annotations

import collections
import asyncio
import ipaddress
import re
import json
import logging
import math
import os
import time

from starlette.requests import Request

from rate_limit import client_ip_key
from urllib.parse import parse_qs

log = logging.getLogger(__name__)

SKIP_PREFIXES = ("/api/admin", "/api/auth", "/api/health", "/api/public/flags")
MODES = ("enforce", "watch")
DEFAULT_PER_HOUR = 1200
DEFAULT_DATA_MB = 30
MB = 1_000_000

# The old site's edge proxy allowlist (frontend/api/edge.js ALLOWLIST), as
# /api/ paths. tests/test_read_budget.py checks the two lists match.
EDGE_PATHS = (
    r"homepage-data", r"stats/global", r"leaderboard", r"leaderboard/available-timeframes",
    r"sectors", r"themes", r"themes/[a-z0-9-]{1,60}", r"consensus", r"predictions/recent",
    r"predictions/today", r"platforms/[a-z]{1,20}", r"asset/[A-Za-z0-9.^-]{1,12}/consensus",
    r"public/flags", r"features", r"smart-money", r"activity/recent-predictions",
    r"activity/recently-scored", r"activity/expiring", r"activity/disclosures",
    r"trending-tickers", r"predictions/expiring", r"firms", r"firm/[a-z0-9-]{1,100}",
    r"earnings/upcoming", r"analysts",
)
_EDGE_RE = re.compile(r"^/api/(?:" + "|".join(EDGE_PATHS) + r")$")

# Routes that hand out call rows by depth: the call data meter counts the
# bytes they send.
_DATA_RE = re.compile(
    r"^/api/(?:forecaster/(?:by-slug/)?[^/]+"
    r"|analysts/[^/]+/predictions"
    r"|analysts/[^/]+"
    r"|predictions/detail/[^/]+"
    r"|predictions/[^/]+/evidence"
    r"|forecasters/[^/]+/disclosures"
    r"|forecaster/[^/]+/on-ticker/[^/]+"
    r"|ticker/[^/]+/detail"
    r"|user-predictions/[^/]+)$"
)
# Edge paths that hand out call rows. Metered only once edge paths are counted
# (API_COUNT_EDGE_PATHS=on), i.e. after the site's edge proxy sends the site
# key and the visitor's address, so its shared addresses are never metered.
_EDGE_DATA_RE = re.compile(r"^/api/asset/[^/]+/consensus$")
SAVE_EVERY_S = 600

BOT_RE = re.compile(
    r"(googlebot|google-inspectiontool|bingbot|applebot|duckduckbot|yandex|baiduspider|"
    r"gptbot|oai-searchbot|chatgpt-user|claudebot|claude-user|perplexitybot|ccbot|"
    r"bytespider|amazonbot|facebookexternalhit|petalbot|semrushbot|ahrefsbot)",
    re.I,
)
# Paths whose later pages are "deep" reads: (path pattern, paging parameter,
# value that is still the first page).
_DEEP = (
    (re.compile(r"^/api/forecaster/(by-slug/)?[^/]+$"), "page", 1),
    (re.compile(r"^/api/analysts/[^/]+/predictions$"), "offset", 0),
    (re.compile(r"^/api/predictions/recent$"), "page", 1),
    (re.compile(r"^/api/forecasters/[^/]+/disclosures$"), "offset", 0),
)


def bot_name(user_agent: str) -> str | None:
    m = BOT_RE.search(user_agent or "")
    return m.group(1).lower() if m else None


def is_deep(path: str, query_string: bytes) -> bool:
    for pattern, param, first in _DEEP:
        if pattern.match(path):
            try:
                raw = parse_qs(query_string.decode("latin-1")).get(param, [str(first)])[0]
                return int(raw) > first
            except (ValueError, UnicodeDecodeError):
                return False
    return False

def is_edge_path(path: str) -> bool:
    return bool(_EDGE_RE.match(path))


def is_data_path(path: str, count_edge: bool = False) -> bool:
    return bool(_DATA_RE.match(path)) or (count_edge and bool(_EDGE_DATA_RE.match(path)))


def count_edge_paths() -> bool:
    """API_COUNT_EDGE_PATHS=on: edge paths count like any other route.

    Leave off until the site's edge proxy sends the site key (then its calls
    carry the visitor's address); before that they come from shared addresses."""
    return (os.environ.get("API_COUNT_EDGE_PATHS") or "").strip().lower() in ("1", "on", "true", "yes")


def data_mode() -> str:
    raw = (os.environ.get("API_DATA_BUDGET_MODE") or "").strip().lower()
    return raw if raw in MODES else "watch"


# The budget the running app uses, for the admin check page. None = off.
current_budget: "HourlyBudget | None" = None
current_mode: str = "off"
current_data_mode: str = "off"
current_calls_mode: str = "off"


def budget_mode() -> str:
    raw = (os.environ.get("API_HOURLY_BUDGET_MODE") or "").strip().lower()
    return raw if raw in MODES else "watch"


# One line for everything sent with the site key and no visitor address (the
# hosted plug-in, site renders): counted so it shows on the check page, never
# refused, since it stands for many people behind shared addresses.
from middleware.calls_meter import SHARED_KEY as SITE_SERVER  # noqa: E402


def mask_address(key: str) -> str:
    """Enough of an address to tell visitors apart on a screenshot, no more."""
    try:
        ip = ipaddress.ip_address(key)
    except ValueError:
        return key if key in ("overflow", SITE_SERVER) else "other"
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

    def __init__(self, per_hour: int, max_keys: int = 50_000, clock=time.time,
                 data_per_hour: int = 0):
        self.per_hour = per_hour
        self.data_per_hour = data_per_hour  # bytes; 0 = call data meter off
        self.calls = None  # CallsMeter (middleware/calls_meter.py), attached by the middleware
        self._bytes: dict[str, int] = {}
        self._data_total = 0
        self.max_keys = max_keys
        self.clock = clock
        self._window = -1.0
        self._counts: dict[str, int] = {}
        self._warned: set[str] = set()
        self._bots: dict[str, str] = {}
        self._requests = self._deep = self._bot_requests = 0
        self._last_saved = -1.0
        self._due: list[dict] = []
        self.started = clock()
        # One line per finished hour, newest last, so a single look at the
        # admin page covers the last day (memory only: a restart clears it).
        self._history: collections.deque = collections.deque(maxlen=24)

    def _roll(self, now: float, window: float) -> None:
        self._window, self._counts, self._warned, self._bots = window, {}, set(), {}
        self._bytes, self._data_total = {}, 0
        self._requests = self._deep = self._bot_requests = 0
        self._last_saved = now

    def _turn(self) -> None:
        """Start a new hour if the clock moved past the current one."""
        now = self.clock()
        window = now - (now % 3600)
        if window != self._window:
            if self._window >= 0:
                finished = self._summary()
                self._history.append(finished)
                self._due.append(self.piece(finished))
            self._roll(now, window)

    def data_over(self, key: str) -> bool:
        """True = this visitor already took more call data this hour than allowed."""
        if not self.data_per_hour:
            return False
        self._turn()
        return self._bytes.get(key, 0) > self.data_per_hour

    def add_data(self, key: str, nbytes: int) -> None:
        """Count call-data bytes sent to a visitor (after the answer went out)."""
        if not self.data_per_hour or nbytes <= 0:
            return
        self._turn()
        if key not in self._bytes and len(self._bytes) >= self.max_keys:
            key = "overflow"
        before = self._bytes.get(key, 0)
        self._bytes[key] = before + nbytes
        self._data_total += nbytes
        if before <= self.data_per_hour < before + nbytes:
            log.warning("[read-budget] visitor over %d MB of call data this hour",
                        self.data_per_hour // MB)

    def seconds_left(self) -> int:
        return max(1, math.ceil(3600 - (self.clock() - self._window)))

    def take(self, key: str, deep: bool = False, bot: str | None = None) -> bool:
        """Count one request. False = this visitor is over budget."""
        self._turn()
        now = self.clock()
        if key not in self._counts and len(self._counts) >= self.max_keys:
            key = "overflow"
        # Every request is counted, also past the budget, so watch mode and
        # the admin page see the real peak.
        count = self._counts.get(key, 0) + 1
        self._counts[key] = count
        self._requests += 1
        self._deep += 1 if deep else 0
        if bot:
            self._bot_requests += 1
            if len(self._bots) < 1000:
                self._bots[key] = bot
        if now - self._last_saved >= SAVE_EVERY_S:
            self._last_saved = now
            self._due.append(self.piece(self._summary()))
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
            "requests": self._requests,
            "busiest": top,
            "busiest_who": mask_address(top_key) if top_key else None,
            "busiest_bot": self._bots.get(top_key) if top_key else None,
            "over": sum(1 for c in self._counts.values() if c > self.per_hour),
            "deep": self._deep,
            "bots": self._bot_requests,
            **self._data_summary(),
            **(self.calls.hour_summary(int(self._window)) if self.calls is not None else {}),
        }

    def _data_summary(self) -> dict:
        if not self.data_per_hour:
            return {}
        top_key, top = max(self._bytes.items(), key=lambda kv: kv[1], default=(None, 0))
        return {
            "data_mb": round(self._data_total / MB, 1),
            "busiest_data_mb": round(top / MB, 1),
            "busiest_data_who": mask_address(top_key) if top_key else None,
            "data_over": sum(1 for k, b in self._bytes.items() if k != SITE_SERVER and b > self.data_per_hour),
        }

    def piece(self, summary: dict) -> dict:
        """This process's line for one hour, as saved (services/read_budget_store)."""
        return {**summary, "proc": int(self.started)}

    def pop_due(self) -> list[dict]:
        """Hour lines waiting to be saved (only hours that saw requests)."""
        due, self._due = [p for p in self._due if p.get("requests")], []
        return due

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
        out = []
        for k, c in top:
            row = {"who": mask_address(k), "requests": c}
            if self.data_per_hour:
                row["data_mb"] = round(self._bytes.get(k, 0) / MB, 1)
            if self._bots.get(k):
                row["bot"] = self._bots[k]
            out.append(row)
        return out

    def busiest_data(self, n: int = 5) -> list[dict]:
        """Top visitors by call data in the current hour, addresses masked."""
        now = self.clock()
        if not self.data_per_hour or now - (now % 3600) != self._window:
            return []
        top = sorted(self._bytes.items(), key=lambda kv: kv[1], reverse=True)[:n]
        return [{"who": mask_address(k), "data_mb": round(b / MB, 1),
                 "requests": self._counts.get(k, 0), **({"bot": self._bots[k]} if self._bots.get(k) else {})}
                for k, b in top]

    def over_budget(self) -> int:
        now = self.clock()
        if now - (now % 3600) != self._window:
            return 0
        return sum(1 for c in self._counts.values() if c > self.per_hour)


def counted(method: str, path: str, count_edge: bool = False) -> bool:
    if method != "GET" or not path.startswith("/api/"):
        return False
    return not path.startswith(SKIP_PREFIXES) and (count_edge or not is_edge_path(path))


class ReadBudgetMiddleware:
    def __init__(self, app, budget: HourlyBudget | None = None, mode: str | None = None,
                 saver=None, data_mode_override: str | None = None, calls=None,
                 calls_mode_override: str | None = None, day_saver=None,
                 count_edge: bool | None = None):
        global current_budget, current_mode
        self.app = app
        built_from_env = budget is None
        if saver is None and budget is None:
            from services.read_budget_store import save_pieces_safely as saver
        self.saver = saver
        if budget is None:
            per_hour = _int_env("API_HOURLY_BUDGET", DEFAULT_PER_HOUR)
            data_bytes = _int_env("API_HOURLY_DATA_MB", DEFAULT_DATA_MB) * MB
            if per_hour or data_bytes:
                # Request budget 0 with the data meter on: count, never refuse by requests.
                budget = HourlyBudget(per_hour or 10**9, _int_env("API_BUDGET_MAX_KEYS", 50_000),
                                      data_per_hour=data_bytes)
        from middleware import calls_meter as cm
        self.budget = budget
        if self.budget is not None and calls is None and built_from_env:
            from services.read_budget_store import saved_day_pieces_safely
            calls = cm.CallsMeter(cm._int_env("API_HOURLY_CALLS", cm.DEFAULT_HOURLY),
                                  cm._int_env("API_DAILY_CALLS", cm.DEFAULT_DAILY),
                                  loader=saved_day_pieces_safely)
            if day_saver is None:
                from services.read_budget_store import save_day_pieces_safely as day_saver
        if self.budget is not None and calls is not None and calls.on:
            self.budget.calls = calls
            self.calls = calls
        else:
            self.calls = None
        self.calls_mode = (calls_mode_override or cm.calls_mode()) if self.calls is not None else "off"
        self.day_saver = day_saver
        self.count_edge = count_edge_paths() if count_edge is None else count_edge
        self.mode = (mode or budget_mode()) if budget is not None else "off"
        self.data_mode = (
            (data_mode_override or data_mode())
            if budget is not None and budget.data_per_hour else "off"
        )
        current_budget, current_mode = self.budget, self.mode
        global current_data_mode, current_calls_mode
        current_data_mode = self.data_mode
        current_calls_mode = self.calls_mode

    def _save_due(self) -> None:
        """Save finished or 10-minute hour lines (and day counts) off the request path."""
        jobs = [(self.saver, self.budget.pop_due())]
        if self.calls is not None:
            jobs.append((self.day_saver, self.calls.pop_due()))
        for saver, due in jobs:
            if not due or saver is None:
                continue
            try:
                asyncio.get_running_loop().run_in_executor(None, saver, due)
            except RuntimeError:
                pass

    async def __call__(self, scope, receive, send):
        if (
            self.budget is None
            or scope.get("type") != "http"
            or not counted(scope.get("method", ""), scope.get("path", ""), self.count_edge)
        ):
            await self.app(scope, receive, send)
            return
        try:
            request = Request(scope)
            key = client_ip_key(request)
            bot = bot_name(request.headers.get("user-agent", ""))
        except Exception:
            key, bot = None, None
        path = scope.get("path", "")
        metered = bool(self.budget.data_per_hour) or self.calls is not None
        data_route = bool(key) and metered and is_data_path(path, self.count_edge)
        allowed = (
            not key
            or str(key).startswith("site-render:")
            or self.budget.take(
                str(key), deep=is_deep(path, scope.get("query_string", b"")), bot=bot,
            )
        )
        self._save_due()
        if not allowed and self.mode != "watch":
            await self._refuse(send, "Too many requests from this address this hour. Please try again later.")
            return
        if not data_route:
            await self.app(scope, receive, send)
            return
        shared = str(key).startswith("site-render:")
        if shared:
            key = SITE_SERVER
        elif self.budget.data_over(str(key)) and self.data_mode == "enforce":
            await self._refuse(send, "This address has read a lot of calls this hour. Please try again later.")
            return
        if not shared and self.calls is not None and self.calls_mode == "enforce" and self.calls.over(str(key)):
            await self._refuse(send, "This address has read a lot of calls today. Please try again later.")
            return
        sent = 0
        chunks: list[bytes] = []
        keep = self.calls is not None
        status = [200]

        async def counting_send(message):
            nonlocal sent
            if message.get("type") == "http.response.start":
                status[0] = int(message.get("status", 200))
            elif message.get("type") == "http.response.body":
                body = message.get("body") or b""
                sent += len(body)
                if keep and sent <= 2_000_000:
                    chunks.append(body)
            await send(message)

        try:
            await self.app(scope, receive, counting_send)
        finally:
            self.budget.add_data(str(key), sent)
            if keep and status[0] == 200:
                from middleware.calls_meter import count_calls
                self.calls.add(str(key), count_calls(b"".join(chunks)))

    async def _refuse(self, send, text: str) -> None:
        body = json.dumps({"detail": text}).encode()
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
