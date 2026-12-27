"""Saved hour lines of the read budget, so its admin table survives restarts.

middleware/read_budget.py keeps its counts in memory; each deploy used to
wipe the "last 24 hours" table. Each process now saves its own line for the
current hour every 10 minutes and when the hour ends: one JSON list in the
config table under KEY, lines older than KEEP_HOURS dropped. A line holds
counts and one masked address (a.b.c.x), nothing else.

A line is keyed by (hour_start, proc), proc = when that process started, so
a process replaces its own earlier line for the hour and a restart adds a
second line. merged_hours() adds the parts of one hour together.
"""
from __future__ import annotations

import json
import logging
import time

log = logging.getLogger(__name__)

KEY = "read_budget_history"
KEEP_HOURS = 48
MAX_LINES = 400


def _load(raw: str | None) -> list[dict]:
    try:
        rows = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and "hour_start" in r]


def save_pieces(db, pieces: list[dict], now: float | None = None) -> None:
    """Write this process's hour lines (one transaction)."""
    from models import Config

    if not pieces:
        return
    now = time.time() if now is None else now
    q = db.query(Config).filter(Config.key == KEY)
    try:
        row = q.with_for_update().first()
    except Exception:
        row = q.first()
    lines = _load(row.value if row else None)
    fresh = {(p["hour_start"], p.get("proc")) for p in pieces}
    lines = [r for r in lines if (r["hour_start"], r.get("proc")) not in fresh] + list(pieces)
    oldest = now - KEEP_HOURS * 3600
    lines = sorted((r for r in lines if r["hour_start"] >= oldest), key=lambda r: r["hour_start"])
    value = json.dumps(lines[-MAX_LINES:], separators=(",", ":"))
    if row:
        row.value = value
    else:
        db.add(Config(key=KEY, value=value))
    db.commit()


def save_pieces_safely(pieces: list[dict]) -> None:
    """Background save: never raises (a failed save only loses one line)."""
    try:
        from database import BgSessionLocal
        db = BgSessionLocal()
    except Exception:
        log.warning("[read-budget] no database for saving hour lines")
        return
    try:
        save_pieces(db, pieces)
    except Exception as e:
        db.rollback()
        log.warning("[read-budget] could not save hour lines: %s", type(e).__name__)
    finally:
        db.close()


def saved_pieces(db) -> list[dict]:
    from models import Config

    row = db.query(Config).filter(Config.key == KEY).first()
    return _load(row.value if row else None)


def merged_hours(pieces: list[dict], live: list[dict], hours: int = 24,
                 now: float | None = None) -> list[dict]:
    """One line per hour, newest first: saved parts plus this process's live lines.

    live = this process's own lines (they replace its saved ones)."""
    now = time.time() if now is None else now
    by_part = {(p["hour_start"], p.get("proc")): p for p in pieces}
    for p in live:
        by_part[(p["hour_start"], p.get("proc"))] = p
    oldest = now - (now % 3600) - (hours - 1) * 3600
    out: dict[int, dict] = {}
    for p in by_part.values():
        h = int(p["hour_start"])
        if h < oldest:
            continue
        line = out.setdefault(h, {"hour_start": h, "visitors": 0, "requests": 0, "busiest": 0,
                                  "busiest_who": None, "busiest_bot": None, "over": 0,
                                  "deep": 0, "bots": 0, "parts": 0})
        for k in ("visitors", "requests", "over", "deep", "bots"):
            line[k] += int(p.get(k) or 0)
        if "calls" in p:
            line["calls"] = line.get("calls", 0) + int(p.get("calls") or 0)
            line["calls_over"] = line.get("calls_over", 0) + int(p.get("calls_over") or 0)
            line["busiest_calls"] = max(line.get("busiest_calls", 0), int(p.get("busiest_calls") or 0))
            if p.get("plugin_calls"):
                line["plugin_calls"] = line.get("plugin_calls", 0) + int(p["plugin_calls"])
        if "data_mb" in p:
            line["data_mb"] = round(line.get("data_mb", 0) + float(p.get("data_mb") or 0), 1)
            line["data_over"] = line.get("data_over", 0) + int(p.get("data_over") or 0)
            if float(p.get("busiest_data_mb") or 0) >= line.get("busiest_data_mb", 0):
                line["busiest_data_mb"] = float(p.get("busiest_data_mb") or 0)
                line["busiest_data_who"] = p.get("busiest_data_who")
        line["parts"] += 1
        if int(p.get("busiest") or 0) > line["busiest"]:
            line["busiest"] = int(p["busiest"])
            line["busiest_who"] = p.get("busiest_who")
            line["busiest_bot"] = p.get("busiest_bot")
        if p.get("current"):
            line["current"] = True
    return [out[h] for h in sorted(out, reverse=True)]


# ── Daily calls per visitor (middleware/calls_meter.py) ──────────────────────
DAY_KEY = "read_budget_daily"


def save_day_pieces(db, pieces: list[dict], now: float | None = None, key: str = DAY_KEY) -> None:
    """Write this process's day counts (hashed addresses only); keep 2 days."""
    from models import Config

    if not pieces:
        return
    now = time.time() if now is None else now
    q = db.query(Config).filter(Config.key == key)
    try:
        row = q.with_for_update().first()
    except Exception:
        row = q.first()
    try:
        lines = [r for r in json.loads(row.value if row else "[]") if isinstance(r, dict) and "day" in r]
    except (TypeError, ValueError):
        lines = []
    fresh = {(p["day"], p.get("proc")) for p in pieces}
    oldest = now - (now % 86400) - 86400
    lines = [r for r in lines if (r["day"], r.get("proc")) not in fresh and r["day"] >= oldest] + list(pieces)
    value = json.dumps(lines[-50:], separators=(",", ":"))
    if row:
        row.value = value
    else:
        db.add(Config(key=key, value=value))
    db.commit()


def save_day_pieces_safely(pieces: list[dict], key: str = DAY_KEY) -> None:
    try:
        from database import BgSessionLocal
        db = BgSessionLocal()
    except Exception:
        return
    try:
        save_day_pieces(db, pieces, key=key)
    except Exception as e:
        db.rollback()
        log.warning("[calls-meter] could not save day counts: %s", type(e).__name__)
    finally:
        db.close()


def saved_day_pieces_safely(key: str = DAY_KEY) -> list[dict]:
    """Saved day counts of all processes, or [] when the database can't be read."""
    try:
        from database import BgSessionLocal
        from models import Config
        db = BgSessionLocal()
    except Exception:
        return []
    try:
        row = db.query(Config).filter(Config.key == key).first()
        rows = json.loads(row.value) if row and row.value else []
        return [r for r in rows if isinstance(r, dict) and "day" in r]
    except Exception:
        return []
    finally:
        db.close()
