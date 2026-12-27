"""Older calls of an expert need a free account; a site-wide brake on deep reads.

Every other limit is per address, and a copier who keeps changing addresses
stays under all of them. An account is a key a new address does not replace,
and a site-wide count adds up however many addresses are used.

Everything here is off unless its switch is set (Railway, service eidolum):

  PUBLIC_ANON_PROFILE_ROWS  rows of one expert's list a caller without a
                            qualifying account may reach (0 = off, the
                            default). Past it the page answers 200 with no
                            rows and "more_requires_account": true.
  ACCOUNT_DAILY_CALLS       rows past that depth one account may read per UTC
                            day (0 = no allowance check)
  ACCOUNT_NEW_DAILY_CALLS   the same for an account younger than 7 days
                            (0 = same as ACCOUNT_DAILY_CALLS)
  ACCOUNT_DEPTH_MODE        watch (default: count only) or enforce (429 on
                            deep pages past the allowance)
  ACCOUNT_GRANDFATHER_BEFORE  ISO date; password accounts made before it
                            qualify without a confirmed address (default
                            2026-12-28, which covers the existing users)
  GLOBAL_DEEP_PER_HOUR      deep reads (pages past the first) by callers
                            without a qualifying account, summed over all
                            addresses in one hour, per process (0 = off)
  GLOBAL_DEEP_MODE          watch (default) or enforce. In enforce, past the
                            bar and for the rest of that hour, those callers
                            get only the first page of an expert's list.

A qualifying account: a valid token, the user exists and is not banned, and
the address is confirmed. v1 has no email confirmation for password sign-ups,
so Google accounts qualify, and password accounts made before
ACCOUNT_GRANDFATHER_BEFORE.

Requests sent with the site key and no visitor address (the hosted plug-in)
are not clipped: plug-in answers carry no quotes, links, targets or returns,
and many people stand behind its shared addresses.
"""
from __future__ import annotations

import datetime as dt
import os
import threading
import time
from dataclasses import dataclass

from middleware.calls_meter import CallsMeter

ACCOUNT_DAY_KEY = "account_depth_daily"
MODES = ("watch", "enforce")
NEW_ACCOUNT_DAYS = 7
DEFAULT_GRANDFATHER = "2026-12-28"


def _int_env(name: str, default: int = 0) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def _mode(name: str) -> str:
    raw = (os.environ.get(name) or "").strip().lower()
    return raw if raw in MODES else "watch"


def anon_profile_rows() -> int:
    return _int_env("PUBLIC_ANON_PROFILE_ROWS")


def account_mode() -> str:
    return _mode("ACCOUNT_DEPTH_MODE")


def brake_mode() -> str:
    return _mode("GLOBAL_DEEP_MODE")


def grandfather_before() -> dt.datetime | None:
    raw = (os.environ.get("ACCOUNT_GRANDFATHER_BEFORE") or DEFAULT_GRANDFATHER).strip()
    if raw.lower() in ("", "off", "none", "0"):
        return None
    try:
        return dt.datetime.fromisoformat(raw)
    except ValueError:
        return None


# ── who is asking ────────────────────────────────────────────────────────────


@dataclass
class Caller:
    user_id: int | None = None
    new_account: bool = False
    plugin: bool = False          # site key, no visitor address

    @property
    def has_account(self) -> bool:
        return self.user_id is not None


def qualifies(user, now: dt.datetime | None = None) -> bool:
    """A user row that may read past the anonymous depth."""
    if user is None or getattr(user, "is_banned", 0):
        return False
    if (getattr(user, "auth_provider", None) or "email") == "google":
        return True
    cutoff = grandfather_before()
    created = getattr(user, "created_at", None)
    return bool(cutoff and created and created < cutoff)


def caller_for(request, db) -> Caller:
    """Who is asking: a qualifying account, the plug-in, or nobody known.

    Any failure (no token, forged, expired, unknown or banned user) is
    treated as no account."""
    try:
        from rate_limit import site_bucket
        if str(site_bucket(request) or "").startswith("site-render:"):
            return Caller(plugin=True)
    except Exception:
        pass
    header = request.headers.get("authorization", "") if request is not None else ""
    if not header.lower().startswith("bearer "):
        return Caller()
    try:
        from auth import get_current_user
        from models import User
        uid = get_current_user(header.split(None, 1)[1].strip()).get("user_id")
        user = db.query(User).filter(User.id == int(uid)).first()
    except Exception:
        return Caller()
    if not qualifies(user):
        return Caller()
    created = getattr(user, "created_at", None)
    new = bool(created and dt.datetime.utcnow() - created < dt.timedelta(days=NEW_ACCOUNT_DAYS))
    return Caller(user_id=int(user.id), new_account=new)


# ── site-wide brake ──────────────────────────────────────────────────────────


class DeepBrake:
    """Deep reads by callers without an account this hour, in this process."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self._hour = -1.0
        self.count = 0
        self.passed_at: float | None = None
        self._lock = threading.Lock()

    def _turn(self) -> None:
        now = self.clock()
        hour = now - (now % 3600)
        if hour != self._hour:
            self._hour, self.count, self.passed_at = hour, 0, None

    def add(self, bar: int) -> None:
        with self._lock:
            self._turn()
            self.count += 1
            if bar and self.count > bar and self.passed_at is None:
                self.passed_at = self.clock()

    def engaged(self, bar: int) -> bool:
        with self._lock:
            self._turn()
            return bool(bar and self.count > bar)

    def summary(self, bar: int, mode: str) -> dict:
        with self._lock:
            self._turn()
            return {"deep_this_hour": self.count, "bar": bar, "mode": mode,
                    "brake_on": bool(bar and self.count > bar and mode == "enforce"),
                    "bar_passed": bool(bar and self.count > bar)}


brake = DeepBrake()


# ── per-account daily allowance ──────────────────────────────────────────────


def _new_meter() -> CallsMeter:
    from services.read_budget_store import saved_day_pieces_safely
    # per_day only switches the meter on; the limit per account is checked in
    # over_allowance (new accounts get a smaller one).
    return CallsMeter(0, 10**9, loader=lambda: saved_day_pieces_safely(ACCOUNT_DAY_KEY))


accounts: CallsMeter | None = None


def _meter() -> CallsMeter:
    global accounts
    if accounts is None:
        accounts = _new_meter()
    return accounts


def allowance(caller: Caller) -> int:
    daily = _int_env("ACCOUNT_DAILY_CALLS")
    new = _int_env("ACCOUNT_NEW_DAILY_CALLS")
    return (new or daily) if caller.new_account else daily


def over_allowance(caller: Caller) -> bool:
    limit = allowance(caller)
    if not caller.has_account or not limit:
        return False
    meter = _meter()
    meter._turn()
    return meter.today(f"u:{caller.user_id}") >= limit


def add_deep_rows(caller: Caller, rows: int) -> None:
    if not caller.has_account or rows <= 0:
        return
    meter = _meter()
    meter.add(f"u:{caller.user_id}", rows)
    due = meter.pop_due()
    if due:
        from services.read_budget_store import save_day_pieces_safely
        threading.Thread(target=save_day_pieces_safely, args=(due, ACCOUNT_DAY_KEY), daemon=True).start()


# ── the one decision every expert list goes through ──────────────────────────


@dataclass
class Depth:
    rows: int                     # rows to fetch (0 = answer empty)
    blocked: bool = False         # stopped by the account rule or the brake
    refuse: bool = False          # 429: the account used up today's allowance
    deep_from: int = 0            # rows at or past this index count as deep
    caller: Caller | None = None


def decide(request, db, offset: int, limit: int, profile_cap: int) -> Depth:
    """Rows to fetch for one page of an expert's list.

    With every switch off this is exactly clip_to_depth(offset, limit,
    profile_cap), as before."""
    from utils.list_depth import clip_to_depth

    anon = anon_profile_rows()
    bar = _int_env("GLOBAL_DEEP_PER_HOUR")
    rows = clip_to_depth(offset, limit, profile_cap)
    if not anon and not bar:
        return Depth(rows=rows)
    caller = caller_for(request, db)
    if caller.plugin:
        return Depth(rows=rows, caller=caller)
    if caller.has_account:
        if anon and offset + max(rows, 1) > anon:
            if over_allowance(caller) and account_mode() == "enforce":
                return Depth(rows=0, refuse=True, caller=caller)
        return Depth(rows=rows, deep_from=anon, caller=caller)
    # No account.
    deep_page = offset > 0
    if deep_page and bar:
        brake.add(bar)
        if brake_mode() == "enforce" and brake.engaged(bar):
            return Depth(rows=0, blocked=True, caller=caller)
    if anon and (not profile_cap or anon < profile_cap) and offset + limit > anon:
        # Part or all of this page lies past the anonymous depth.
        return Depth(rows=clip_to_depth(offset, rows, anon), blocked=True, caller=caller)
    return Depth(rows=rows, caller=caller)


def after_fetch(depth: Depth, offset: int, fetched: int) -> None:
    """Count the deep rows an account just read."""
    if depth.caller is None or not depth.caller.has_account or not depth.deep_from:
        return
    deep = max(0, offset + fetched - max(offset, depth.deep_from))
    add_deep_rows(depth.caller, deep)


def older_calls(total: int, profile_cap: int) -> int:
    anon = anon_profile_rows()
    reach = min(total, profile_cap) if profile_cap else total
    return max(0, reach - anon) if anon else 0


def status() -> dict:
    """For the admin check page."""
    bar = _int_env("GLOBAL_DEEP_PER_HOUR")
    return {
        "anon_profile_rows": anon_profile_rows(),
        "account_daily_calls": _int_env("ACCOUNT_DAILY_CALLS"),
        "account_new_daily_calls": _int_env("ACCOUNT_NEW_DAILY_CALLS"),
        "account_mode": account_mode(),
        "brake": brake.summary(bar, brake_mode()),
    }


REFUSE_TEXT = "You've read a lot of older calls today. Please try again tomorrow."


# ── new accounts per address per day ─────────────────────────────────────────
# SIGNUP_PER_ADDRESS_DAY (0 = off, the default): new accounts one address may
# make per UTC day, so free accounts can't be made in bulk from one address.
# In memory, per process.


class SignupCap:
    def __init__(self, clock=time.time):
        self.clock = clock
        self._day = -1.0
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def _turn(self) -> None:
        now = self.clock()
        day = now - (now % 86400)
        if day != self._day:
            self._day, self._counts = day, {}

    def full(self, address: str, per_day: int) -> bool:
        with self._lock:
            self._turn()
            return bool(per_day and self._counts.get(address, 0) >= per_day)

    def add(self, address: str) -> None:
        with self._lock:
            self._turn()
            if len(self._counts) < 50_000:
                self._counts[address] = self._counts.get(address, 0) + 1


signups = SignupCap()
SIGNUP_FULL_TEXT = "Too many new accounts from this address today. Please try again tomorrow."


def _address(request) -> str:
    try:
        from rate_limit import client_ip_key
        return str(client_ip_key(request))
    except Exception:
        return "unknown"


def signup_allowed(request) -> bool:
    return not signups.full(_address(request), _int_env("SIGNUP_PER_ADDRESS_DAY"))


def signup_made(request) -> None:
    if _int_env("SIGNUP_PER_ADDRESS_DAY"):
        signups.add(_address(request))
