"""Calls meter: how many forecasts one visitor received, per hour and per day.

The call data meter in read_budget.py counts megabytes. People think in
forecasts, and a forecast row's size differs between routes, so this meter
counts the rows themselves on the same routes (an expert's list, a firm's
list, one call, disclosures): the length of the "predictions" list in the
answer, the length of a list answer, or 1 for a single call.

Settings (environment):
  API_HOURLY_CALLS      forecasts one visitor may receive per hour. Default
                        3000 (an expert page shows 25, so this is 120 expert
                        pages an hour, one every 30 seconds without a break).
                        0 = no hourly limit.
  API_DAILY_CALLS       forecasts per UTC day. Default 10000. 0 = no daily limit.
  API_CALLS_BUDGET_MODE "watch" (default) only counts; "enforce" answers 429
                        on those routes once a visitor is over either limit.

The daily count survives restarts: every 10 minutes each process saves the
day's count of every visitor past SAVE_MIN calls (address hashed, never the
address itself) to the config table (services/read_budget_store.py, key
read_budget_daily). A new process loads the other processes' saved counts
for today and adds them to its own.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time

log = logging.getLogger(__name__)

MODES = ("enforce", "watch")
DEFAULT_HOURLY = 3000
DEFAULT_DAILY = 10000
SAVE_EVERY_S = 600
SAVE_MIN = 200      # visitors below this many calls today are not saved
SAVE_MAX_KEYS = 2000
MAX_BODY = 2_000_000  # answers bigger than this are not parsed (counted as 0)


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def calls_mode() -> str:
    raw = (os.environ.get("API_CALLS_BUDGET_MODE") or "").strip().lower()
    return raw if raw in MODES else "watch"


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# The one line for site-key traffic with no visitor address (hosted plug-in):
# counted and shown, never refused, never counted as "over".
SHARED_KEY = "site server (plug-in)"

# Keys whose lists hold forecast rows (expert/firm lists, stock pages).
ROW_KEYS = ("predictions", "recent_predictions", "pending_predictions", "recent_evaluated")


def count_calls(body: bytes) -> int:
    """Forecast rows in one JSON answer."""
    if not body or len(body) > MAX_BODY:
        return 0
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return 0
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict):
        lists = [data.get(k) for k in ROW_KEYS]
        lists = [rows for rows in lists if isinstance(rows, list)]
        if lists:
            return sum(len(rows) for rows in lists)
        if "id" in data and ("ticker" in data or "outcome" in data):
            return 1
    return 0


class CallsMeter:
    def __init__(self, per_hour: int, per_day: int, clock=time.time, loader=None):
        self.per_hour = per_hour
        self.per_day = per_day
        self.clock = clock
        self.loader = loader          # () -> list of saved day pieces
        self.started = clock()
        self._hour = -1.0
        self._day = -1.0
        self._hourly: dict[str, int] = {}
        self._daily: dict[str, int] = {}
        self._baseline: dict[str, int] = {}
        self._baseline_day = -1.0
        self._hour_total = 0
        self._last_saved = -1.0
        self._due: list[dict] = []

    @property
    def on(self) -> bool:
        return bool(self.per_hour or self.per_day)

    def _turn(self) -> None:
        now = self.clock()
        hour = now - (now % 3600)
        day = now - (now % 86400)
        if hour != self._hour:
            self._hour, self._hourly, self._hour_total = hour, {}, 0
        if day != self._day:
            if self._day >= 0 and self._daily:
                self._due.append(self.day_piece())
            self._day, self._daily = day, {}
            self._last_saved = now
        if self._baseline_day != day and self.loader is not None:
            self._baseline_day = day
            self._baseline = self._load_baseline(day)

    def _load_baseline(self, day: float) -> dict[str, int]:
        try:
            pieces = self.loader() or []
        except Exception:
            return {}
        out: dict[str, int] = {}
        for p in pieces:
            if int(p.get("day", -1)) != int(day) or p.get("proc") == int(self.started):
                continue
            for h, n in (p.get("top") or {}).items():
                out[h] = out.get(h, 0) + int(n)
        return out

    def today(self, key: str) -> int:
        return self._daily.get(key, 0) + self._baseline.get(hash_key(key), 0)

    def over(self, key: str) -> bool:
        if not self.on:
            return False
        self._turn()
        if self.per_hour and self._hourly.get(key, 0) > self.per_hour:
            return True
        return bool(self.per_day and self.today(key) > self.per_day)

    def add(self, key: str, n: int) -> None:
        if not self.on or n <= 0:
            return
        self._turn()
        self._hourly[key] = self._hourly.get(key, 0) + n
        self._hour_total += n
        before = self.today(key)
        self._daily[key] = self._daily.get(key, 0) + n
        if self.per_day and before <= self.per_day < before + n:
            log.warning("[calls-meter] visitor over %d calls today", self.per_day)
        now = self.clock()
        if now - self._last_saved >= SAVE_EVERY_S:
            self._last_saved = now
            self._due.append(self.day_piece())

    def day_piece(self) -> dict:
        top = sorted(((hash_key(k), n) for k, n in self._daily.items() if n >= SAVE_MIN),
                     key=lambda kv: kv[1], reverse=True)[:SAVE_MAX_KEYS]
        return {"day": int(self._day), "proc": int(self.started), "top": dict(top)}

    def pop_due(self) -> list[dict]:
        due, self._due = self._due, []
        return due

    def hour_summary(self, hour_start: int) -> dict:
        """Numbers for one hour line (read_budget joins them in). Asked for the
        hour that just ended before this meter has turned, so it still holds it."""
        if not self.on:
            return {}
        if int(self._hour) != int(hour_start):
            return {"calls": 0, "busiest_calls": 0, "calls_over": 0}
        top = max(self._hourly.values(), default=0)
        over = sum(1 for k in self._hourly
                   if k != SHARED_KEY and self.per_hour and self._hourly[k] > self.per_hour)
        line = {"calls": self._hour_total, "busiest_calls": top, "calls_over": over}
        if self._hourly.get(SHARED_KEY):
            line["plugin_calls"] = self._hourly[SHARED_KEY]
        return line

    def busiest(self, mask, n: int = 5) -> list[dict]:
        if not self.on:
            return []
        self._turn()
        top = sorted(self._hourly.items(), key=lambda kv: kv[1], reverse=True)[:n]
        return [{"who": mask(k), "calls_hour": c, "calls_today": self.today(k)} for k, c in top]
