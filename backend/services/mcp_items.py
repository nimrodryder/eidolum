"""What plug-in answers were about: one counter per catalogue item per day.

Why (2026-12-20, Nimrod: "collect the maximum the rules allow, without
keeping typed words"): to decide what to collect, fix and warm up first.
Never changes a record, a ranking or an answer.

What is counted: only an item of OURS that an answer was built for:
  stock       a symbol Eidolum has calls on (checked here before counting)
  forecaster  a forecaster id that exists (checked here)
  board       a leaderboard filter from closed lists: "<source>/<sector>/<year>"
  candidate   an id from Eidolum's own list of well-known untracked channels
              (data/mcp_candidate_ids.json; the plug-in matched a typed name
              to it exactly and sent only the id)
Anything else is dropped silently. Never a typed name, never the question.

What is stored: per UTC day one row in the key/value `config` table
(key "mcp_items:YYYY-MM-DD", value JSON {"kind|item": count}). Nothing else:
no time of day, no app, no outcome, no address, nothing that ties two calls
together. Not from portfolio checks or watchlists (a set of holdings is the
sensitive thing; on a quiet day the day's counters would be one person's
list). Rows older than KEEP_DAYS are deleted. Admin views and the health
email show an item only when it has SHOW_MIN or more asks in the window.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from sqlalchemy import text as sql_text
from sqlalchemy.exc import IntegrityError

KEY_PREFIX = "mcp_items:"
KINDS = ("stock", "forecaster", "board", "candidate")
# Tools whose answers never count an item (I1): a set of holdings or of
# followed names is about the person, not the catalogue.
NO_ITEM_TOOLS = frozenset({"eidolum_portfolio_check", "eidolum_watchlist"})
MAX_KEYS_PER_DAY = 5000
KEEP_DAYS = 90
SHOW_MIN = 3

BOARD_SOURCES = ("all", "wallst", "youtube", "x")
FIRST_YEAR = 2000

_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
_ID = re.compile(r"^[1-9][0-9]{0,9}$")
_CANDIDATE = re.compile(r"^c[0-9]{1,5}$")

_CANDIDATES_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "data", "mcp_candidate_ids.json")


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


@lru_cache(maxsize=1)
def candidate_ids() -> frozenset[str]:
    """Our own candidate ids (the plug-in ships the names; the API needs only
    the ids to check one exists)."""
    try:
        with open(_CANDIDATES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return frozenset(str(x) for x in data.get("ids", []) if _CANDIDATE.match(str(x)))
    except (OSError, ValueError):
        return frozenset()


def _sectors() -> tuple[str, ...]:
    from services.board_warmup import SECTORS
    return tuple(SECTORS)


def board_ok(item: str, today: date | None = None) -> bool:
    parts = item.split("/")
    if len(parts) != 3:
        return False
    source, sector, year = parts
    if source not in BOARD_SOURCES:
        return False
    if sector != "all" and sector not in _sectors():
        return False
    if year != "all":
        if not year.isdigit():
            return False
        if not FIRST_YEAR <= int(year) <= (today or _utc_today()).year:
            return False
    return True


def valid(db, kind: str, item) -> str | None:
    """The item as it is counted, or None when it is not one of ours."""
    if kind not in KINDS or not isinstance(item, str) or not item or len(item) > 64:
        return None
    if kind == "stock":
        sym = item.strip().upper()
        if not _SYMBOL.match(sym):
            return None
        hit = db.execute(sql_text("SELECT 1 FROM predictions WHERE ticker = :t LIMIT 1"),
                         {"t": sym}).first()
        return sym if hit else None
    if kind == "forecaster":
        if not _ID.match(item):
            return None
        hit = db.execute(sql_text("SELECT 1 FROM forecasters WHERE id = :i"),
                         {"i": int(item)}).first()
        return item if hit else None
    if kind == "board":
        return item if board_ok(item) else None
    if kind == "candidate":
        return item if item in candidate_ids() else None
    return None


def _load(value) -> dict[str, int]:
    try:
        data = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: int(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, (int, float))}


def _rollback(db) -> None:
    try:
        db.rollback()
    except Exception:
        pass


def purge(db, today: date | None = None) -> int:
    """Delete day rows older than KEEP_DAYS. Returns how many."""
    cutoff = (today or _utc_today()) - timedelta(days=KEEP_DAYS)
    rows = db.execute(sql_text("SELECT key FROM config WHERE key LIKE :p AND key < :c"),
                      {"p": KEY_PREFIX + "%", "c": f"{KEY_PREFIX}{cutoff.isoformat()}"}).fetchall()
    for (k,) in rows:
        db.execute(sql_text("DELETE FROM config WHERE key = :k"), {"k": k})
    if rows:
        db.commit()
    return len(rows)


def record(db, kind: str, item, day: date | None = None) -> bool:
    """Count one answer about one item. False when nothing was written (not
    one of ours, or the day is full). Never raises."""
    try:
        clean = valid(db, kind, item)
        if clean is None:
            return False
        day = day or _utc_today()
        key = f"{KEY_PREFIX}{day.isoformat()}"
        bucket = f"{kind}|{clean}"
        for _attempt in range(2):
            try:
                row = db.execute(
                    sql_text("SELECT value FROM config WHERE key = :k FOR UPDATE")
                    if db.bind.dialect.name == "postgresql"
                    else sql_text("SELECT value FROM config WHERE key = :k"),
                    {"k": key},
                ).first()
                if row is None:
                    purge(db, day)  # first count of the day: drop rows past 90 days
                    db.execute(sql_text("INSERT INTO config (key, value) VALUES (:k, :v)"),
                               {"k": key, "v": json.dumps({bucket: 1})})
                else:
                    counts = _load(row[0])
                    if bucket not in counts and len(counts) >= MAX_KEYS_PER_DAY:
                        _rollback(db)
                        return False
                    counts[bucket] = counts.get(bucket, 0) + 1
                    db.execute(sql_text("UPDATE config SET value = :v WHERE key = :k"),
                               {"k": key, "v": json.dumps(counts, sort_keys=True)})
                db.commit()
                return True
            except IntegrityError:
                _rollback(db)  # two first counts of the day raced; retry as UPDATE
        return False
    except Exception as e:
        print(f"[mcp_items] record failed: {e}", flush=True)
        _rollback(db)
        return False


def top(db, days: int = 7, today: date | None = None, minimum: int = SHOW_MIN,
        limit: int = 50) -> dict[str, list[dict]]:
    """Most-asked items per kind over the last ``days`` days; only items with
    ``minimum`` or more asks in that window."""
    today = today or _utc_today()
    start = today - timedelta(days=max(1, days) - 1)
    rows = db.execute(
        sql_text("SELECT key, value FROM config WHERE key >= :a AND key <= :b"),
        {"a": f"{KEY_PREFIX}{start.isoformat()}", "b": f"{KEY_PREFIX}{today.isoformat()}"},
    ).fetchall()
    sums: dict[tuple[str, str], int] = {}
    for _key, value in rows:
        for bucket, n in _load(value).items():
            kind, _, item = bucket.partition("|")
            if kind in KINDS and item:
                sums[(kind, item)] = sums.get((kind, item), 0) + n
    out: dict[str, list[dict]] = {k: [] for k in KINDS}
    for (kind, item), n in sorted(sums.items(), key=lambda kv: (-kv[1], kv[0])):
        if n >= minimum and len(out[kind]) < limit:
            out[kind].append({"item": item, "asks": n})
    return out


def summary_line(db, today: date | None = None) -> str | None:
    """One Hebrew line for the daily health email; None when nothing reached
    SHOW_MIN asks in 7 days."""
    t = top(db, days=7, today=today, limit=5)
    names = {"stock": "מניות", "forecaster": "חזאים (מזהה)", "board": "טבלאות",
             "candidate": "ערוצים שאין לנו"}
    parts = []
    for kind in KINDS:
        if t[kind]:
            parts.append(f"{names[kind]}: " + ", ".join(f"{r['item']} {r['asks']}" for r in t[kind]))
    if not parts:
        return None
    return f"על מה שאלו בתוסף ב-7 ימים ({SHOW_MIN}+ פעמים): " + "; ".join(parts)
