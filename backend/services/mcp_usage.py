"""Usage counts for the Eidolum MCP plug-in (AI-assistant connector).

Why (2026-12-10): we want to know whether anyone uses the plug-in, without
collecting anything about who they are. Each tool call sends one tiny ping:
which tool ran, the AI app family (from a fixed list), and whether it is the
hosted connector or a local install. Nothing else is stored: no IP address,
no question text, no tool arguments, no ids.

Storage: one row per UTC day in the existing key/value `config` table
(key "mcp_usage:YYYY-MM-DD", value = JSON {"mode|tool|client": count}), so
no migration is needed. A day holds at most a few dozen keys.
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


def record(db, tool: str, mode: str, client: str | None, day: date | None = None) -> bool:
    """Add one tool call to today's counts. Returns False if the input is not
    one of the known tools / modes (nothing is written then)."""
    if tool not in TOOLS or mode not in MODES:
        return False
    day = day or _utc_today()
    key = f"{KEY_PREFIX}{day.isoformat()}"
    bucket = f"{mode}|{tool}|{client_family(client)}"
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
                           {"k": key, "v": json.dumps({bucket: 1})})
            else:
                counts = _load(row[0])
                counts[bucket] = counts.get(bucket, 0) + 1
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
        for bucket, n in counts.items():
            parts = bucket.split("|")
            if len(parts) != 3:
                continue
            mode, tool, client = parts
            by_mode[mode] = by_mode.get(mode, 0) + n
            by_tool[tool] = by_tool.get(tool, 0) + n
            by_client[client] = by_client.get(client, 0) + n
        out.append({
            "day": key[len(KEY_PREFIX):],
            "total": sum(by_mode.values()),
            "by_mode": by_mode,
            "by_tool": by_tool,
            "by_client": by_client,
        })
    out.sort(key=lambda r: r["day"], reverse=True)
    return out


def summary_line(db, today: date | None = None) -> str | None:
    """One Hebrew line for the daily health email; None if nothing to say."""
    today = today or _utc_today()
    rows = daily_counts(db, days=7, today=today)
    if not rows:
        return "אף אחד לא השתמש בתוסף ב-7 הימים האחרונים"
    yesterday = (today - timedelta(days=1)).isoformat()
    y = next((r["total"] for r in rows if r["day"] == yesterday), 0)
    week = sum(r["total"] for r in rows)
    hosted = sum(r["by_mode"].get("hosted", 0) for r in rows)
    local = sum(r["by_mode"].get("local", 0) for r in rows)
    days_used = sum(1 for r in rows if r["total"])
    return (f"{y:,} שימושים אתמול, {week:,} ב-7 ימים ({days_used} ימים עם שימוש). "
            f"דרך הקישור: {hosted:,}, התקנה מקומית: {local:,}")
