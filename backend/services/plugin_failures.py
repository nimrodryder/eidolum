"""Plug-in calls that went wrong, kept as cases to replay (2026-12-16).

Why: a call that failed, came back empty or did not find what was asked is
the best test there is. Each one is kept with its PUBLIC arguments only (a
stock symbol, a forecaster's numeric id, a sector from the fixed list, a
period, a source or direction switch), replayed every night by GitHub
Actions (.github/workflows/mcp-replay-failures.yml), and kept as a
regression case once it works: a case that worked and breaks again is
flagged.

Never kept: typed names, Hebrew or any other free text, the question, the
app, an IP or anything about the person. Cases not seen for 90 days are
deleted. Nothing here feeds rankings or the data; it only tests the plug-in.

Storage: the existing key/value `config` table, key
"plugin_failure:<16 hex>" (a hash of tool + arguments), value JSON:
  tool, args, outcome (last seen), first, last, asks, days,
  replay {at, outcome}, fixed_at (first replay that came back ok),
  regressed (it was fixed and failed again)
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta

from sqlalchemy import text as sql_text
from sqlalchemy.exc import IntegrityError

from services import mcp_usage

KEY_PREFIX = "plugin_failure:"
KEEP_DAYS = 90
MAX_CASES = 2000
# Outcomes kept as cases ("slow" and "ok" are not failures).
KEPT_OUTCOMES = ("empty", "not_found", "bad_input", "failed")

SECTORS = (
    "Technology", "Healthcare", "Financial Services", "Energy", "Consumer Cyclical",
    "Consumer Defensive", "Industrials", "Communication Services", "Real Estate",
    "Utilities", "Basic Materials", "Crypto",
)
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WORD = re.compile(r"^[a-z_]{1,20}$")
_ID_KEYS = ("forecaster", "first", "second")
_INT_KEYS = ("days", "limit", "min_calls", "recent_calls")
_WORD_KEYS = ("source", "timeframe", "direction", "sort", "period")


def _clean_value(key: str, v):
    if key == "ticker":
        return v if isinstance(v, str) and _SYMBOL.match(v) else None
    if key == "tickers":
        if not isinstance(v, list):
            return None
        syms = [s for s in v[:12] if isinstance(s, str) and _SYMBOL.match(s)]
        return syms or None
    if key in _ID_KEYS:
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 10**9 else None
    if key == "forecasters":
        if not isinstance(v, list):
            return None
        ids = [i for i in v[:10] if isinstance(i, int) and not isinstance(i, bool) and 0 < i < 10**9]
        return ids or None
    if key in _INT_KEYS:
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 500 else None
    if key == "include_open":
        return v if isinstance(v, bool) else None
    if key == "year":
        return v if isinstance(v, int) and not isinstance(v, bool) and 2000 <= v <= 2100 else None
    if key in ("date_from", "date_to"):
        return v if isinstance(v, str) and _DATE.match(v) else None
    if key == "sector":
        return v if v in SECTORS else None
    if key in _WORD_KEYS:
        return v if isinstance(v, str) and _WORD.match(v) else None
    return None


def clean_args(raw) -> dict:
    """Only the public, closed-shape arguments (checked again here: the
    plug-in's own filter is not trusted)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in list(raw.items())[:30]:
        if isinstance(k, str):
            c = _clean_value(k, v)
            if c is not None:
                out[k] = c
    return out


def case_id(tool: str, args: dict) -> str:
    blob = json.dumps([tool, args], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _now(now=None) -> datetime:
    return (now or datetime.utcnow()).replace(microsecond=0)


def _iso(ts: datetime) -> str:
    return ts.isoformat() + "Z"


def _load(raw) -> dict:
    try:
        data = json.loads(raw) if isinstance(raw, str) else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _rollback(db) -> None:
    try:
        db.rollback()
    except Exception:
        pass


def purge(db, now=None) -> int:
    """Delete cases not seen for KEEP_DAYS days. Returns how many."""
    cutoff = _iso(_now(now) - timedelta(days=KEEP_DAYS))
    rows = db.execute(sql_text("SELECT key, value FROM config WHERE key LIKE :p"),
                      {"p": KEY_PREFIX + "%"}).fetchall()
    old = [k for k, v in rows if (_load(v).get("last") or "") < cutoff]
    for k in old:
        db.execute(sql_text("DELETE FROM config WHERE key = :k"), {"k": k})
    if old:
        db.commit()
    return len(old)


def record(db, tool: str, outcome: str, args, now=None) -> bool:
    """Keep one call that went wrong. False when nothing was written. Never
    raises: a case must never break the ping."""
    if tool not in mcp_usage.TOOLS or outcome not in KEPT_OUTCOMES:
        return False
    clean = clean_args(args)
    key = KEY_PREFIX + case_id(tool, clean)
    ts = _now(now)
    stamp, day = _iso(ts), ts.date().isoformat()
    try:
        for _attempt in range(2):
            try:
                row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"),
                                 {"k": key}).first()
                if row is None:
                    n = db.execute(sql_text("SELECT COUNT(*) FROM config WHERE key LIKE :p"),
                                   {"p": KEY_PREFIX + "%"}).scalar() or 0
                    if n >= MAX_CASES and purge(db, now) == 0:
                        return False
                    data = {"tool": tool, "args": clean, "outcome": outcome,
                            "first": stamp, "last": stamp, "asks": 1, "days": 1}
                    db.execute(sql_text("INSERT INTO config (key, value) VALUES (:k, :v)"),
                               {"k": key, "v": json.dumps(data, sort_keys=True)})
                else:
                    data = _load(row[0])
                    last_day = str(data.get("last") or "")[:10]
                    data["asks"] = int(data.get("asks") or 0) + 1
                    data["days"] = int(data.get("days") or 1) + (1 if last_day != day else 0)
                    data["last"] = stamp
                    data["outcome"] = outcome
                    db.execute(sql_text("UPDATE config SET value = :v WHERE key = :k"),
                               {"k": key, "v": json.dumps(data, sort_keys=True)})
                db.commit()
                return True
            except IntegrityError:
                _rollback(db)  # two first failures raced on the INSERT
        return False
    except Exception as e:
        print(f"[plugin_failures] record failed: {e}", flush=True)
        _rollback(db)
        return False


def cases(db, limit: int = 500, now=None) -> list[dict]:
    """Kept cases, most different days seen first (for the replay)."""
    keep = _iso(_now(now) - timedelta(days=KEEP_DAYS))
    rows = db.execute(sql_text("SELECT key, value FROM config WHERE key LIKE :p"),
                      {"p": KEY_PREFIX + "%"}).fetchall()
    out = []
    for key, value in rows:
        data = _load(value)
        if (data.get("last") or "") < keep or data.get("tool") not in mcp_usage.TOOLS:
            continue
        out.append({"id": key[len(KEY_PREFIX):], "tool": data["tool"],
                    "args": clean_args(data.get("args")), "outcome": data.get("outcome"),
                    "first": data.get("first"), "last": data.get("last"),
                    "asks": int(data.get("asks") or 0), "days": int(data.get("days") or 1),
                    "replay": data.get("replay"), "fixed_at": data.get("fixed_at"),
                    "regressed": bool(data.get("regressed"))})
    out.sort(key=lambda r: (r["days"], r["asks"], r["last"] or ""), reverse=True)
    return out[:limit]


def save_replay(db, results, now=None) -> dict:
    """Store a nightly replay: [{id, outcome}]. A case whose replay is ok is
    fixed (and stays a regression case); a fixed case that fails again is
    marked regressed. Returns counts."""
    stamp = _iso(_now(now))
    counts = {"saved": 0, "ok": 0, "still_failing": 0, "regressed": 0, "newly_fixed": 0}
    for r in (results or [])[:MAX_CASES]:
        if not isinstance(r, dict):
            continue
        cid, outcome = r.get("id"), r.get("outcome")
        if not (isinstance(cid, str) and re.fullmatch(r"[0-9a-f]{16}", cid)) or outcome not in mcp_usage.OUTCOMES:
            continue
        key = KEY_PREFIX + cid
        row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"), {"k": key}).first()
        if row is None:
            continue
        data = _load(row[0])
        works = outcome in ("ok", "slow")
        data["replay"] = {"at": stamp, "outcome": outcome}
        if works:
            counts["ok"] += 1
            if not data.get("fixed_at"):
                data["fixed_at"] = stamp
                counts["newly_fixed"] += 1
            data["regressed"] = False
        else:
            counts["still_failing"] += 1
            if data.get("fixed_at"):
                data["regressed"] = True
                counts["regressed"] += 1
        db.execute(sql_text("UPDATE config SET value = :v WHERE key = :k"),
                   {"k": key, "v": json.dumps(data, sort_keys=True)})
        counts["saved"] += 1
    db.commit()
    return counts


def summary_line(db, now=None) -> str | None:
    """One Hebrew line for the daily health email; None when nothing is kept."""
    rows = cases(db, limit=MAX_CASES, now=now)
    if not rows:
        return None
    fixed = sum(1 for r in rows if r["fixed_at"] and not r["regressed"])
    broke = sum(1 for r in rows if r["regressed"])
    replayed = [r["replay"]["at"] for r in rows if isinstance(r.get("replay"), dict) and r["replay"].get("at")]
    last = max(replayed)[:10] if replayed else None
    line = (f"{len(rows)} קריאות שנכשלו או חזרו ריקות שמורות לבדיקה חוזרת (רק סימול, מספר מומחה, "
            f"סקטור ותקופה). {fixed} כבר עובדות")
    if broke:
        line += f", {broke} עבדו ונשברו שוב"
    line += f". הרצה חוזרת אחרונה: {last}" if last else ". עוד לא הורצו מחדש"
    return line
