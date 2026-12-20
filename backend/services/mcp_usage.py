"""Usage counts for the Eidolum MCP plug-in (AI-assistant connector).

Why (2026-12-10): we want to know whether anyone uses the plug-in, without
collecting anything about who they are. Each tool call sends one tiny ping:
which tool ran, the AI app family (from a fixed list), and whether it is the
hosted connector or a local install. Nothing else is stored: no IP address,
no question text, no tool arguments, no ids.

Storage: one row per UTC day in the existing key/value `config` table
(key "mcp_usage:YYYY-MM-DD", value = JSON {"mode|tool|client": count}), so
no migration is needed. A day holds at most a few dozen keys.

Since 2026-12-16 the ping is sent when a call ends and also says, from
closed lists only: how the call went (OUTCOMES), the kind of input the tool
could not use as typed (INPUT_KINDS), whether the app draws cards, and the
plug-in's version. Extra buckets in the same day's JSON:
  "o|<tool>|<outcome>"   calls per outcome (people's calls only)
  "k|<tool>|<kind>"      bad-input kinds
  "c|<mode>|<yes|no|unknown>"  card-drawing apps
  "v|<mode>|<x.y.z>"     plug-in versions
  "x|unknown_tool|-"     calls to tools that do not exist (scanners); the
                         name is never kept
  "test|<tool>|<client>" calls through the hosted app's internal test address
                         (Eidolum's own checks), kept apart from people's
  "p|page|<event>"       the plug-in's first page (PAGE_EVENTS)
  "pf|size|<n>", "pf|answered|<share>", "pf|window|<days>"  portfolio checks
                         as closed-list words only
  "pr|<mode>|<prompt>"   one of the four ready-made prompts was opened

Which catalogue item an answer was about is counted elsewhere
(services/mcp_items.py), in a row of its own with nothing else beside it.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text as sql_text
from sqlalchemy.exc import IntegrityError

KEY_PREFIX = "mcp_usage:"

TOOLS = frozenset({
    "eidolum_search_forecasters",
    "eidolum_get_forecaster",
    "eidolum_leaderboard",
    "eidolum_ticker_calls",
    "eidolum_overview",
    "eidolum_recently_scored",
    "eidolum_check_call",
    "eidolum_watchlist",
    "eidolum_compare",
    "eidolum_portfolio_check",
    "eidolum_video_check",
    "eidolum_decided_soon",
    "eidolum_source_showdown",
    "eidolum_top_calls_now",
})
MODES = frozenset({"hosted", "local"})
TEST_MODE = "test"
UNKNOWN_TOOL = "unknown_tool"
# The plug-in's own first page ("try it here", 2026-12-20): what a visitor
# did, as one closed-list word. Counted on their own line ("p|page|<event>"),
# never as a tool call. "page" includes bots, so it is an upper bound.
PAGE_TOOL = "page"
PAGE_EVENTS = ("page", "try_example", "try_own", "add_claude", "add_after_try", "copy_question")
OUTCOMES = ("ok", "empty", "not_found", "bad_input", "slow", "failed")
INPUT_KINDS = ("company_name", "etf", "hebrew", "theme_word", "bad_date")
CARDS = ("yes", "no", "unknown")
# A portfolio check, as numbers only (Part I4): how many holdings, and the
# share of them that got a solid answer. Never the symbols.
PORTFOLIO_TOOL = "eidolum_portfolio_check"
PF_SIZES = ("1", "2-5", "6-10", "11+")
PF_ANSWERED = ("all", "most", "some", "none")
# G6 (2026-12-20): the window a portfolio check was asked for, and which of
# the plug-in's four ready-made prompts an app opened (the prompt's own name;
# nothing filled in). Counted as "pf|window|<w>" and "pr|<mode>|<name>".
PF_WINDOWS = ("none", "7", "14", "30")
PROMPT_TOOL = "prompt"
PROMPTS = ("check_my_stocks", "my_weekly_check", "check_a_tip", "check_a_video")
_VERSION = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
# Health email: a tool is red when more than this share of its calls failed
# yesterday, on at least FAIL_MIN_CALLS calls.
FAIL_RED_SHARE = 0.10
FAIL_MIN_CALLS = 5

# App families. The raw client name is never stored: anything not matched
# here becomes "other", so a free-text name can't smuggle in personal data.
_CLIENT_FAMILIES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"claude[\s_-]*code"), "claude-code"),
    (re.compile(r"claude|anthropic"), "claude"),
    (re.compile(r"chatgpt|openai"), "chatgpt"),
    (re.compile(r"cursor"), "cursor"),
    (re.compile(r"windsurf|codeium"), "windsurf"),
    (re.compile(r"copilot|vs\s?code|visual studio"), "vscode"),
    (re.compile(r"gemini|google"), "gemini"),
    (re.compile(r"\bzed\b"), "zed"),
    (re.compile(r"goose"), "goose"),
    (re.compile(r"cline|roo"), "cline"),
    (re.compile(r"mcp[\s_-]*inspector"), "inspector"),
]
CLIENTS = frozenset({fam for _, fam in _CLIENT_FAMILIES} | {"other"})


def client_family(raw: str | None) -> str:
    """Map an app name (or an already-mapped family) to a fixed family."""
    s = (raw or "").strip().lower()[:200]
    if s in CLIENTS:
        return s
    for pat, fam in _CLIENT_FAMILIES:
        if pat.search(s):
            return fam
    return "other"


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _load(value: str | None) -> dict[str, int]:
    try:
        data = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: int(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, (int, float))}


def buckets(tool: str, mode: str, client: str | None, outcome: str | None = None,
            input_kind: str | None = None, cards: str | None = None,
            version: str | None = None, test: bool = False,
            pf_size: str | None = None, pf_answered: str | None = None,
            pf_window: str | None = None, prompt: str | None = None) -> list[str]:
    """The counters one ping adds to; [] when the ping is not valid (nothing
    is written then). Every part comes from a closed list."""
    if mode not in MODES:
        return []
    if tool == UNKNOWN_TOOL:
        return ["x|unknown_tool|-"]
    if tool == PAGE_TOOL:
        # The event word travels in ``outcome``; nothing else is kept.
        return [f"p|page|{outcome}"] if (mode == "hosted" and outcome in PAGE_EVENTS) else []
    if tool == PROMPT_TOOL:
        if prompt not in PROMPTS:
            return []
        return [f"{TEST_MODE}|{PROMPT_TOOL}|{prompt}"] if test else [f"pr|{mode}|{prompt}"]
    if tool not in TOOLS:
        return []
    fam = client_family(client)
    if test:
        return [f"{TEST_MODE}|{tool}|{fam}"]
    out = [f"{mode}|{tool}|{fam}"]
    if outcome in OUTCOMES:
        out.append(f"o|{tool}|{outcome}")
    if input_kind in INPUT_KINDS:
        out.append(f"k|{tool}|{input_kind}")
    if cards in CARDS:
        out.append(f"c|{mode}|{cards}")
    if isinstance(version, str) and _VERSION.match(version):
        out.append(f"v|{mode}|{version}")
    if tool == PORTFOLIO_TOOL:
        if pf_size in PF_SIZES:
            out.append(f"pf|size|{pf_size}")
        if pf_answered in PF_ANSWERED:
            out.append(f"pf|answered|{pf_answered}")
        if pf_window in PF_WINDOWS:
            out.append(f"pf|window|{pf_window}")
    return out


def record(db, tool: str, mode: str, client: str | None, day: date | None = None,
           **extra) -> bool:
    """Add one tool call to today's counts. Returns False if the input is not
    one of the known tools / modes (nothing is written then). ``extra`` takes
    outcome, input_kind, cards, version and test (see buckets)."""
    keys = buckets(tool, mode, client, **extra)
    if not keys:
        return False
    day = day or _utc_today()
    key = f"{KEY_PREFIX}{day.isoformat()}"
    for _attempt in range(2):
        try:
            row = db.execute(
                sql_text("SELECT value FROM config WHERE key = :k FOR UPDATE")
                if db.bind.dialect.name == "postgresql"
                else sql_text("SELECT value FROM config WHERE key = :k"),
                {"k": key},
            ).first()
            if row is None:
                db.execute(sql_text("INSERT INTO config (key, value) VALUES (:k, :v)"),
                           {"k": key, "v": json.dumps({b: 1 for b in keys}, sort_keys=True)})
            else:
                counts = _load(row[0])
                for b in keys:
                    counts[b] = counts.get(b, 0) + 1
                db.execute(sql_text("UPDATE config SET value = :v WHERE key = :k"),
                           {"k": key, "v": json.dumps(counts, sort_keys=True)})
            db.commit()
            return True
        except IntegrityError:
            # Two first-of-the-day pings raced on the INSERT; retry as UPDATE.
            db.rollback()
    return False


def daily_counts(db, days: int = 30, today: date | None = None) -> list[dict]:
    """Per-day counts, newest first: [{day, total, by_mode, by_tool, by_client}]."""
    today = today or _utc_today()
    start = today - timedelta(days=max(1, days) - 1)
    rows = db.execute(
        sql_text("SELECT key, value FROM config WHERE key >= :a AND key <= :b"),
        {"a": f"{KEY_PREFIX}{start.isoformat()}", "b": f"{KEY_PREFIX}{today.isoformat()}"},
    ).fetchall()
    out = []
    for key, value in rows:
        counts = _load(value)
        by_mode: dict[str, int] = {}
        by_tool: dict[str, int] = {}
        by_client: dict[str, int] = {}
        outcomes: dict[str, dict[str, int]] = {}
        input_kinds: dict[str, dict[str, int]] = {}
        cards: dict[str, dict[str, int]] = {}
        versions: dict[str, dict[str, int]] = {}
        unknown_tool = test_calls = 0
        page: dict[str, int] = {}
        portfolio: dict[str, dict[str, int]] = {"size": {}, "answered": {}, "window": {}}
        prompts: dict[str, int] = {}
        for bucket, n in counts.items():
            parts = bucket.split("|")
            if len(parts) != 3:
                continue
            a, b, c = parts
            if a in MODES:
                by_mode[a] = by_mode.get(a, 0) + n
                by_tool[b] = by_tool.get(b, 0) + n
                by_client[c] = by_client.get(c, 0) + n
            elif a == TEST_MODE:
                test_calls += n
            elif a == "x":
                unknown_tool += n
            elif a == "p":
                page[c] = page.get(c, 0) + n
            elif a == "pr":
                prompts[c] = prompts.get(c, 0) + n
            elif a == "pf" and b in portfolio:
                portfolio[b][c] = portfolio[b].get(c, 0) + n
            else:
                table = {"o": outcomes, "k": input_kinds, "c": cards, "v": versions}.get(a)
                if table is not None:
                    table.setdefault(b, {})
                    table[b][c] = table[b].get(c, 0) + n
        out.append({
            "day": key[len(KEY_PREFIX):],
            "total": sum(by_mode.values()),
            "by_mode": by_mode,
            "by_tool": by_tool,
            "by_client": by_client,
            "outcomes": outcomes,
            "input_kinds": input_kinds,
            "cards": cards,
            "versions": versions,
            "unknown_tool": unknown_tool,
            "test_calls": test_calls,
            "page": page,
            "portfolio": portfolio,
            "prompts": prompts,
        })
    out.sort(key=lambda r: r["day"], reverse=True)
    return out


def _sum_tables(rows: list[dict], name: str) -> dict[str, int]:
    """Sum one per-tool table over days into {value: count} across tools."""
    out: dict[str, int] = {}
    for r in rows:
        for per in (r.get(name) or {}).values():
            for k, n in per.items():
                out[k] = out.get(k, 0) + n
    return out


def summary_line(db, today: date | None = None) -> str | None:
    """One Hebrew line for the daily health email; None if nothing to say."""
    today = today or _utc_today()
    rows = daily_counts(db, days=7, today=today)
    if not rows or not any(r["total"] or r["unknown_tool"] or r["test_calls"] for r in rows):
        return "אף אחד לא השתמש בתוסף ב-7 הימים האחרונים"
    yesterday = (today - timedelta(days=1)).isoformat()
    y = next((r["total"] for r in rows if r["day"] == yesterday), 0)
    week = sum(r["total"] for r in rows)
    hosted = sum(r["by_mode"].get("hosted", 0) for r in rows)
    local = sum(r["by_mode"].get("local", 0) for r in rows)
    days_used = sum(1 for r in rows if r["total"])
    line = (f"{y:,} שימושים אתמול, {week:,} ב-7 ימים ({days_used} ימים עם שימוש). "
            f"דרך הקישור: {hosted:,}, התקנה מקומית: {local:,}")
    outcomes = _sum_tables(rows, "outcomes")
    counted = sum(outcomes.values())
    if counted:
        names = {"ok": "תקין", "empty": "ריק", "not_found": "לא נמצא", "bad_input": "קלט שגוי",
                 "slow": "איטי", "failed": "נכשל"}
        parts = [f"{names[k]} {outcomes[k] * 100 // counted}%" for k in OUTCOMES if outcomes.get(k)]
        line += ". איך עברו הקריאות: " + ", ".join(parts)
    kinds = _sum_tables(rows, "input_kinds")
    if kinds:
        names = {"company_name": "שם חברה", "etf": "קרן סל", "hebrew": "עברית",
                 "theme_word": "נושא במקום מניה", "bad_date": "תאריך לא תקני"}
        line += ". קלט לא רגיל: " + ", ".join(f"{names[k]} {kinds[k]}" for k in INPUT_KINDS if kinds.get(k))
    cards = _sum_tables(rows, "cards")
    if sum(cards.values()):
        line += (f". אפליקציות שמציירות כרטיס: {cards.get('yes', 0):,} כן, {cards.get('no', 0):,} לא, "
                 f"{cards.get('unknown', 0):,} לא ידוע")
    versions = _sum_tables(rows, "versions")
    if versions:
        top = sorted(versions.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        line += ". גרסאות: " + ", ".join(f"{v} ({n:,})" for v, n in top)
    unknown = sum(r["unknown_tool"] for r in rows)
    tests = sum(r["test_calls"] for r in rows)
    if unknown or tests:
        line += f". לא נספרו: {tests:,} בדיקות שלנו, {unknown:,} קריאות לכלים שלא קיימים (סורקים)"
    return line


def failing_tools(db, today: date | None = None) -> list[dict]:
    """Tools whose calls failed more than FAIL_RED_SHARE of the time yesterday
    (UTC), on at least FAIL_MIN_CALLS calls. Most failing first."""
    today = today or _utc_today()
    day = (today - timedelta(days=1)).isoformat()
    row = next((r for r in daily_counts(db, days=2, today=today) if r["day"] == day), None)
    out = []
    for tool, per in ((row or {}).get("outcomes") or {}).items():
        calls = sum(per.values())
        failed = per.get("failed", 0)
        if calls >= FAIL_MIN_CALLS and failed > FAIL_RED_SHARE * calls:
            out.append({"tool": tool, "calls": calls, "failed": failed,
                        "share": round(failed / calls, 3)})
    out.sort(key=lambda r: (-r["share"], -r["calls"], r["tool"]))
    return out


def failing_check(db, today: date | None = None) -> tuple[bool, str]:
    """(ok, Hebrew detail) for the daily health email."""
    today = today or _utc_today()
    bad = failing_tools(db, today)
    if not bad:
        return True, (f"אף כלי לא נכשל ביותר מ-{int(FAIL_RED_SHARE * 100)}% מהקריאות אתמול "
                      f"(בודקים כלים עם {FAIL_MIN_CALLS} קריאות ומעלה)")
    parts = [f"{b['tool'].replace('eidolum_', '')}: {b['failed']} מתוך {b['calls']} "
             f"({round(b['share'] * 100)}%)" for b in bad]
    return False, f"נכשלו אתמול ביותר מ-{int(FAIL_RED_SHARE * 100)}% מהקריאות: " + ", ".join(parts)
