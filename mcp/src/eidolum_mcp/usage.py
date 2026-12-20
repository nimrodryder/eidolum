"""Anonymous usage ping: one tiny request per tool call, sent when it ends.

So the Eidolum team can see whether anyone uses the plug-in and what breaks.
Each ping says only: which tool ran, "hosted" or "local", the AI app's name
(the backend maps it to a family such as "claude" or "cursor" and drops
anything else), and, each from a closed list below: the call's outcome, the
kind of input the tool could not use as typed, whether the app draws cards,
and the plug-in version. A call that went wrong also carries its public
arguments only (public_case: symbols, numeric ids, fixed sectors, periods,
switches), which Eidolum replays nightly as a test. Never the question, a
typed name or any other free text. The backend does not store IP addresses.

Gap notes (same switch): when an answer comes up short, one more small
request says what was missing, so Eidolum collects the most-asked gaps
first: a stock symbol with no calls, a quoted call (forecaster id + symbol
+ up/down) newer than anything Eidolum has, or the id of a tracked
forecaster someone asked about. Never a typed name, never the question,
never anything about the user. The backend deletes entries after 90 days.

What an answer was about (same ping, same switch): one item of Eidolum's
own, never what was typed. A symbol that resolved to a stock in Eidolum, the
id of a tracked forecaster, a leaderboard filter from the closed lists
("source/sector/year"), or the id of a name on Eidolum's own list of
well-known channels it does not track yet (candidates.py). Sent only for a
call that was answered (or matched such a candidate), never for a portfolio
check or a watchlist: a set of holdings or of followed names is about the
person. A portfolio check sends two numbers instead, each from a closed
list: how many holdings (1, 2-5, 6-10, 11+) and the share of them with a
solid answer (all, most, some, none). Never the symbols.

Turn all of it off with the environment variable EIDOLUM_MCP_USAGE=off.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import os
import re
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any

# A ping must never slow an answer down noticeably.
PING_WAIT_SECONDS = 1.5


def enabled() -> bool:
    return os.environ.get("EIDOLUM_MCP_USAGE", "on").strip().lower() not in {
        "off",
        "0",
        "false",
        "no",
    }


def client_name(ctx: Any) -> str | None:
    """The AI app's self-reported name, else its HTTP User-Agent (hosted)."""
    with contextlib.suppress(Exception):
        params = ctx.session.client_params
        if params is not None and params.client_info and params.client_info.name:
            return str(params.client_info.name)[:200]
    with contextlib.suppress(Exception):
        ua = ctx.request.headers.get("user-agent")
        if ua:
            return str(ua)[:200]
    return None


# Pings sent after the answer on an always-on host. Kept here so a running
# ping is not garbage-collected before it ends.
_BACKGROUND: set[asyncio.Task[Any]] = set()


def send_after(task: asyncio.Task[Any] | None) -> None:
    """Let the ping finish after the answer has gone (always-on host): the
    answer does not wait for it. Errors are dropped silently."""
    if task is None:
        return
    _BACKGROUND.add(task)

    def _done(t: asyncio.Task[Any]) -> None:
        _BACKGROUND.discard(t)
        if not t.cancelled():
            t.exception()  # mark any error as seen

    task.add_done_callback(_done)


async def settle(task: asyncio.Task[Any] | Awaitable[Any] | None) -> None:
    """Wait briefly for the ping; give up silently on any error or timeout.
    Used where the process may stop once the answer is sent (serverless
    hosts, a local server shutting down)."""
    if task is None:
        return
    with contextlib.suppress(BaseException):
        await asyncio.wait_for(task, PING_WAIT_SECONDS)


# ── what each call's ping says (2026-12-16) ─────────────────────────────────
# The ping is sent when the call ends, so it can say how the call went. Every
# field below comes from a closed list or a fixed shape; the backend drops
# anything else.

# How a call went, from a closed list. Checked in this order: the first that
# fits wins.
#   failed      Eidolum could not answer (API down, timeout, unexpected error)
#   bad_input   the arguments could not be used (not a symbol, bad date, ...)
#   not_found   the forecaster or stock asked about is not in Eidolum
#   empty       the answer has nothing in it (no matches, no rows)
#   slow        it worked but took more than SLOW_SECONDS
#   ok          it worked
OUTCOMES = ("ok", "empty", "not_found", "bad_input", "slow", "failed")
SLOW_SECONDS = 5.0

# What the ping says instead of a tool name that is not one of ours (made-up
# names that scanners probe). The name itself is never sent.
UNKNOWN_TOOL = "unknown_tool"

# The hosted app's internal test address (http_app.py): calls through it are
# Eidolum's own checks and are counted apart from people's.
TEST_SCOPE_KEY = "eidolum_test_traffic"


def is_test_request(ctx: Any) -> bool:
    with contextlib.suppress(Exception):
        return bool(ctx.request.scope.get(TEST_SCOPE_KEY))
    return False


# Kinds of input that a tool could not use as typed (or had to translate),
# from a closed list. Counted even when the tool then answered.
INPUT_KINDS = ("company_name", "etf", "hebrew", "theme_word", "bad_date")
# What an answer was about (I1): one item of ours per call, first wins.
ITEM_KINDS = ("stock", "forecaster", "board", "candidate")
NO_ITEM_TOOLS = frozenset({"eidolum_portfolio_check", "eidolum_watchlist"})
ITEM_MAX = 64
# A portfolio check as numbers only (I4).
PORTFOLIO_TOOL = "eidolum_portfolio_check"
PF_SIZES = ("1", "2-5", "6-10", "11+")
PF_ANSWERED = ("all", "most", "some", "none")
# G6: the portfolio check's window as one word, and which of the four
# prompts was opened (closed list, the prompt's own name; never its text or
# what was filled in).
PF_WINDOWS = ("none", "7", "14", "30")
PROMPT_TOOL = "prompt"

# Arguments a saved failure case may keep: public, closed-shape values only
# (a symbol, a forecaster's numeric id, a sector from the fixed list, a
# period, a source). Never a typed name or any other free text.
CASE_ARGS = (
    "ticker", "tickers", "forecaster", "forecasters", "first", "second", "sector",
    "year", "date_from", "date_to", "source", "timeframe", "direction", "sort",
    "period", "days", "limit", "min_calls", "recent_calls", "include_open",
)
_CASE_INTS = ("days", "limit", "min_calls", "recent_calls")
_CASE_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
_CASE_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CASE_WORD = re.compile(r"^[a-z_]{1,20}$")
_HEBREW = re.compile(r"[֐-׿]")


@dataclass
class CallNote:
    """What the tool learned about one call, for its ping."""

    empty: bool = False
    not_found: bool = False
    input_kind: str | None = None
    error: str | None = None  # "failed" | "bad_input" | "not_found" | "unknown_tool"
    item_kind: str | None = None
    item: str | None = None
    pf_size: str | None = None
    pf_answered: str | None = None
    pf_window: str | None = None


_note: contextvars.ContextVar[CallNote | None] = contextvars.ContextVar(
    "eidolum_call_note", default=None
)


def start_note() -> tuple[CallNote, contextvars.Token[CallNote | None]]:
    note = CallNote()
    return note, _note.set(note)


def end_note(token: contextvars.Token[CallNote | None]) -> None:
    with contextlib.suppress(ValueError):
        _note.reset(token)


def current() -> CallNote | None:
    return _note.get()


def mark_empty() -> None:
    note = _note.get()
    if note is not None:
        note.empty = True


def mark_not_found() -> None:
    note = _note.get()
    if note is not None:
        note.not_found = True


def mark_input(kind: str) -> None:
    """Count one kind of input the tool could not use as typed (first wins)."""
    note = _note.get()
    if note is not None and kind in INPUT_KINDS and note.input_kind is None:
        note.input_kind = kind


def mark_item(kind: str, value: Any) -> None:
    """Note which item of ours the answer was built for (first wins). The
    value must already be Eidolum's own: a resolved symbol, a numeric id, a
    closed-list board key or a candidate id; never the raw input."""
    note = _note.get()
    if (
        note is None
        or note.item is not None
        or kind not in ITEM_KINDS
        or not isinstance(value, (str, int))
        or isinstance(value, bool)
    ):
        return
    text = str(value).strip()
    if text and len(text) <= ITEM_MAX:
        note.item_kind, note.item = kind, text


def item_fields(note: CallNote, tool: str, outcome: str) -> dict[str, str]:
    """The ping's item fields: only for an answered call (a candidate counts
    on a miss, since that is when it is found), never for the two tools
    that are about the person's own list."""
    if tool in NO_ITEM_TOOLS or not note.item or note.item_kind not in ITEM_KINDS:
        return {}
    if note.item_kind != "candidate" and outcome not in ("ok", "slow"):
        return {}
    return {"item_kind": note.item_kind, "item": note.item}


def pf_size(n: int) -> str | None:
    if n < 1:
        return None
    return "1" if n == 1 else "2-5" if n <= 5 else "6-10" if n <= 10 else "11+"


def pf_answered(solid: int, total: int) -> str | None:
    if total < 1:
        return None
    if solid >= total:
        return "all"
    if solid == 0:
        return "none"
    return "most" if solid * 2 >= total else "some"


def has_hebrew(raw: Any) -> bool:
    return isinstance(raw, str) and bool(_HEBREW.search(raw))


# The list in each answer that is empty when the answer has nothing in it.
_MAIN_LIST = {
    "eidolum_search_forecasters": "matches",
    "eidolum_leaderboard": "rows",
    "eidolum_recently_scored": "latest_checked_calls",
    "eidolum_decided_soon": "calls",
    "eidolum_source_showdown": "sources",
    "eidolum_top_calls_now": "stocks",
}


def read_answer(note: CallNote, tool: str, out: Any) -> None:
    """Mark an answer that came back with nothing in it."""
    if not isinstance(out, dict):
        return
    key = _MAIN_LIST.get(tool)
    if "empty_note" in out or (key and isinstance(out.get(key), list) and not out[key]):
        note.empty = True
    if tool == "eidolum_video_check" and out.get("found") is False:
        note.not_found = True
    if tool == "eidolum_portfolio_check":
        holdings = [h for h in (out.get("holdings") or []) if isinstance(h, dict)]
        if holdings and all(h.get("coverage") == "not_in_eidolum" for h in holdings):
            note.not_found = True
        # I4: how many holdings and how many got a solid answer, as words
        # from closed lists. The symbols are not read.
        asked = len(holdings) + len([t for t in (out.get("not_checked") or []) if t])
        note.pf_size = pf_size(asked)
        note.pf_answered = pf_answered(
            sum(1 for h in holdings if h.get("coverage") == "solid"), len(holdings)
        )
        days = (out.get("window") or {}).get("days") if isinstance(out.get("window"), dict) else None
        note.pf_window = str(days) if str(days) in PF_WINDOWS else "none"


def outcome(note: CallNote, is_error: bool, seconds: float) -> str:
    """The call's outcome, from OUTCOMES."""
    if is_error:
        if note.error in ("bad_input", "not_found"):
            return note.error
        return "failed"
    if note.not_found:
        return "not_found"
    if note.empty:
        return "empty"
    if seconds > SLOW_SECONDS:
        return "slow"
    return "ok"


def _case_value(key: str, value: Any) -> Any:
    """A public, closed-shape version of one argument, or None to drop it."""
    if key == "tickers":
        if not isinstance(value, list):
            return None
        syms = [_case_value("ticker", v) for v in value[:12]]
        syms = [s for s in syms if s]
        return syms or None
    if key in ("ticker",):
        if not isinstance(value, str):
            return None
        s = value.strip().upper().lstrip("$")
        return s if _CASE_SYMBOL.match(s) else None
    if key == "forecasters":
        if not isinstance(value, list):
            return None
        ids = [_case_value("forecaster", v) for v in value[:10]]
        ids = [i for i in ids if i]
        return ids or None
    if key in _CASE_INTS:
        return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 500 else None
    if key == "include_open":
        return value if isinstance(value, bool) else None
    if key in ("forecaster", "first", "second"):
        # Only a numeric id: a typed name is free text.
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, str) and value.strip().isdigit() and len(value.strip()) <= 9:
            return int(value.strip())
        return None
    if key == "year":
        return value if isinstance(value, int) and 2000 <= value <= 2100 else None
    if key in ("date_from", "date_to"):
        return value if isinstance(value, str) and _CASE_DATE.match(value) else None
    if key == "sector":
        from .shape import normalize_sector  # the fixed sector list only

        return normalize_sector(value) if isinstance(value, str) and len(value) <= 60 else None
    # Enum-like switches (source, timeframe, direction, sort, period).
    return value if isinstance(value, str) and _CASE_WORD.match(value) else None


def public_case(arguments: Any) -> dict[str, Any]:
    """The arguments of a call that a saved failure case may keep."""
    if not isinstance(arguments, dict):
        return {}
    out: dict[str, Any] = {}
    for key in CASE_ARGS:
        if key in arguments:
            v = _case_value(key, arguments[key])
            if v is not None:
                out[key] = v
    return out


def cards(ctx: Any) -> str:
    """'yes' when the app draws MCP Apps cards, 'no' when it said it does not,
    'unknown' when it declared nothing (older stateless requests)."""
    try:
        from mcp.server.apps import client_supports_apps

        caps = ctx.session.client_capabilities
    except Exception:
        return "unknown"
    if caps is None:
        return "unknown"
    try:
        return "yes" if client_supports_apps(ctx) else "no"
    except Exception:
        return "unknown"
