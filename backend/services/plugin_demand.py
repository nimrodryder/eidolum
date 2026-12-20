"""What people ask the AI plug-in for that Eidolum does not cover yet.

Why (2026-12-15): every question to the plug-in should make Eidolum better.
When an answer comes up short, the plug-in sends one small note saying what
was missing, and this list counts them so the most-asked gaps get collected
first. The notes only steer what Eidolum collects; the data itself always
comes from Eidolum's own sources and checks, never from what someone typed.

Kinds of gap:
  name        a forecaster name / handle that matched nobody (typed text,
              normalised and screened: no e-mail, link or phone number,
              at most 6 words / 60 characters). Kept ONLY when it comes
              from the plug-in's request page (via="request"), where a
              person typed it and pressed Send themselves. Plug-in answers
              never send a name; older plug-in versions still in use did,
              and those notes are dropped here (red team IR3).
  ticker      a stock symbol with no calls in Eidolum, kept only when it is a
              listed symbol Eidolum already knows (company_profiles, the
              listed-company list; ticker_sectors; the coin list). Anything
              else that merely looks like a symbol (a surname, initials, a
              private company) is typed text and is dropped (red team IR2).
  call        a quoted call (forecaster id + stock + direction) newer than
              anything Eidolum has from that forecaster on that stock
  forecaster  a tracked forecaster asked about (to fill their history first)

Nothing about the person asking is stored: no IP, no question text, no app
name. Per entry: first and last day asked (the day only, never the time, so
two notes sent by one answer cannot be matched up by their stamp), how many
asks, on how many different days. Entries not asked for in 90 days are
deleted.

Storage: the existing key/value `config` table (key
"plugin_demand:<kind>:<value>"), so no migration. Each kind is capped.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from sqlalchemy import text as sql_text
from sqlalchemy.exc import IntegrityError

KEY_PREFIX = "plugin_demand:"
KINDS = ("name", "ticker", "call", "forecaster")
MAX_PER_KIND = 5000
KEEP_DAYS = 90

_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
_EMAIL = re.compile(r"\S+@\S+\.\S+")
_LINK = re.compile(r"(https?://|www\.|\.com\b|\.io\b|\.net\b|\.org\b)", re.I)
_NAME_OK = re.compile(r"[^\w .&'\-]", re.UNICODE)


def _now(now=None) -> datetime:
    return (now or datetime.utcnow()).replace(microsecond=0)


def _day(ts: datetime) -> str:
    """The day only ('2026-12-20'). Older entries may still hold a full
    stamp; both compare correctly as strings against a day."""
    return ts.date().isoformat()


def clean_name(raw) -> str | None:
    """A typed name, normalised; None when it is not safe or not a name.

    Leading '@' is dropped (handles), case and spacing are folded. Anything
    that looks like an e-mail, a link or a phone number, or reads like a
    sentence rather than a name, is not kept.
    """
    if not isinstance(raw, str):
        return None
    s = " ".join(raw.split()).strip().lstrip("@").strip()
    if not (2 <= len(s) <= 60):
        return None
    if _EMAIL.search(s) or _LINK.search(s):
        return None
    if sum(ch.isdigit() for ch in s) >= 5 or s.replace(" ", "").isdigit():
        return None
    if len(s.split()) > 6:
        return None
    s = _NAME_OK.sub("", s).strip().lower()
    return s if len(s) >= 2 else None


def clean_ticker(raw) -> str | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip().upper().lstrip("$")
    return s if _TICKER.match(s) else None


def entry_key(kind: str, value=None, forecaster_id=None, ticker=None,
              direction=None) -> str | None:
    """The config key for one gap, or None when the input is not valid."""
    if kind == "name":
        v = clean_name(value)
        return f"{KEY_PREFIX}name:{v}" if v else None
    if kind == "ticker":
        t = clean_ticker(value if value is not None else ticker)
        return f"{KEY_PREFIX}ticker:{t}" if t else None
    if kind in ("call", "forecaster"):
        try:
            fid = int(forecaster_id)
        except (TypeError, ValueError):
            return None
        if fid <= 0:
            return None
        if kind == "forecaster":
            return f"{KEY_PREFIX}forecaster:{fid}"
        t = clean_ticker(ticker)
        if not t:
            return None
        d = direction if direction in ("up", "down") else "any"
        return f"{KEY_PREFIX}call:{fid}:{t}:{d}"
    return None


def listed(db, ticker: str) -> bool:
    """True when the symbol is on a list Eidolum already holds. Fails closed:
    a missing table or a read error means the note is not kept."""
    try:
        from crypto_prices import CRYPTO_TICKERS
        if ticker in CRYPTO_TICKERS:
            return True
    except Exception:
        pass
    for sql in ("SELECT 1 FROM company_profiles WHERE ticker = :t LIMIT 1",
                "SELECT 1 FROM ticker_sectors WHERE ticker = :t LIMIT 1"):
        try:
            if db.execute(sql_text(sql), {"t": ticker}).first() is not None:
                return True
        except Exception:
            _rollback(db)
    return False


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


def purge(db, kind: str | None = None, now=None) -> int:
    """Delete entries not asked for in KEEP_DAYS days. Returns how many."""
    cutoff = _day(_now(now) - timedelta(days=KEEP_DAYS))
    prefix = KEY_PREFIX + (f"{kind}:" if kind else "")
    rows = db.execute(sql_text("SELECT key, value FROM config WHERE key LIKE :p"),
                      {"p": prefix + "%"}).fetchall()
    old = [k for k, v in rows if (_load(v).get("last") or "") < cutoff]
    for k in old:
        db.execute(sql_text("DELETE FROM config WHERE key = :k"), {"k": k})
    if old:
        db.commit()
    return len(old)


def record(db, kind: str, value=None, forecaster_id=None, ticker=None,
           direction=None, now=None, via=None) -> bool:
    """Count one ask for a gap. False when nothing was written (bad input,
    or the list is full). Never raises: a note must never break an answer."""
    key = entry_key(kind, value, forecaster_id, ticker, direction)
    if key is None:
        return False
    if kind == "ticker" and not listed(db, key.rsplit(":", 1)[1]):
        return False
    if kind == "name" and via != "request":
        return False
    day = _day(_now(now))
    try:
        for _attempt in range(2):
            try:
                row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"),
                                 {"k": key}).first()
                if row is None:
                    p = f"{KEY_PREFIX}{kind}:%"
                    n = db.execute(sql_text("SELECT COUNT(*) FROM config WHERE key LIKE :p"),
                                   {"p": p}).scalar() or 0
                    if n >= MAX_PER_KIND and purge(db, kind, now) == 0:
                        return False
                    db.execute(sql_text("INSERT INTO config (key, value) VALUES (:k, :v)"),
                               {"k": key, "v": json.dumps({"first": day, "last": day,
                                                           "asks": 1, "days": 1})})
                else:
                    data = _load(row[0])
                    last_day = str(data.get("last") or "")[:10]
                    data["asks"] = int(data.get("asks") or 0) + 1
                    data["days"] = int(data.get("days") or 1) + (1 if last_day != day else 0)
                    data["last"] = day
                    # An entry written before day-only stamps keeps its day.
                    data["first"] = str(data.get("first") or day)[:10]
                    db.execute(sql_text("UPDATE config SET value = :v WHERE key = :k"),
                               {"k": key, "v": json.dumps(data, sort_keys=True)})
                db.commit()
                return True
            except IntegrityError:
                _rollback(db)  # two first asks raced on the INSERT; retry as UPDATE
        return False
    except Exception as e:
        print(f"[plugin_demand] record failed: {e}", flush=True)
        _rollback(db)
        return False


def forget(db, kind: str, value=None, forecaster_id=None, ticker=None,
           direction=None) -> None:
    """The gap is filled: drop it from the list. Never raises."""
    key = entry_key(kind, value, forecaster_id, ticker, direction)
    if key is None:
        return
    try:
        db.execute(sql_text("DELETE FROM config WHERE key = :k"), {"k": key})
        db.commit()
    except Exception as e:
        print(f"[plugin_demand] forget failed: {e}", flush=True)
        _rollback(db)


def _row(kind: str, rest: str, data: dict) -> dict:
    out: dict = {"kind": kind, "asks": int(data.get("asks") or 0),
                 "days_asked": int(data.get("days") or 1),
                 "first_asked": data.get("first"), "last_asked": data.get("last")}
    if kind == "name":
        out["name"] = rest
    elif kind == "ticker":
        out["ticker"] = rest
    elif kind == "forecaster":
        out["forecaster_id"] = int(rest) if rest.isdigit() else rest
    else:  # call
        fid, _, tail = rest.partition(":")
        ticker, _, direction = tail.rpartition(":")
        out.update(forecaster_id=int(fid) if fid.isdigit() else fid,
                   ticker=ticker, direction=direction)
    return out


def pending(db, kind: str | None = None, limit: int = 200,
            since_days: int | None = None, now=None) -> list[dict]:
    """Open gaps, most different days asked first, then most asks, then newest."""
    if kind is not None and kind not in KINDS:
        return []
    prefix = KEY_PREFIX + (f"{kind}:" if kind else "")
    rows = db.execute(sql_text("SELECT key, value FROM config WHERE key LIKE :p"),
                      {"p": prefix + "%"}).fetchall()
    since = _day(_now(now) - timedelta(days=since_days)) if since_days else None
    keep = _day(_now(now) - timedelta(days=KEEP_DAYS))
    out = []
    for key, value in rows:
        k, _, rest = key[len(KEY_PREFIX):].partition(":")
        if k not in KINDS:
            continue
        data = _load(value)
        last = data.get("last") or ""
        if last < keep or (since and last < since):
            continue
        out.append(_row(k, rest, data))
    out.sort(key=lambda r: (r["days_asked"], r["asks"], r["last_asked"] or ""), reverse=True)
    return out[:limit]


def summary_line(db, now=None) -> str | None:
    """One Hebrew line for the daily health email; None when nothing was asked."""
    rows = pending(db, limit=MAX_PER_KIND * len(KINDS), since_days=7, now=now)
    if not rows:
        return None
    by: dict[str, list[dict]] = {k: [] for k in KINDS}
    for r in rows:
        by[r["kind"]].append(r)

    def top(kind: str, label) -> str:
        r = by[kind][0]
        return f" (הכי מבוקש: {label(r)}, {r['asks']} פעמים)"

    parts = []
    if by["name"]:
        parts.append(f"{len(by['name'])} שמות שלא מצאנו" + top("name", lambda r: r["name"]))
    if by["ticker"]:
        parts.append(f"{len(by['ticker'])} מניות בלי קריאות" + top("ticker", lambda r: r["ticker"]))
    if by["call"]:
        parts.append(f"{len(by['call'])} קריאות שצוטטו ועוד אין אצלנו")
    if by["forecaster"]:
        parts.append(f"{len(by['forecaster'])} מומחים ששאלו עליהם")
    return "ב-7 ימים: " + ", ".join(parts)
