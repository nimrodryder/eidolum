"""Calls on a short list of stocks whose check day fell in the last N days.

Powers GET /api/activity/decided, which the plug-in's weekly portfolio check
reads once for up to 25 holdings ("14 calls on NVDA were decided this week,
9 right").

Rules (2026-12-20 red team of PR 165):
- The window is on ``evaluation_date``, the call's check day, and never after
  today. ``evaluated_at`` is when the scorer ran, so a re-score batch would
  otherwise show months-old calls as decided this week.
- Rows count by the same rules as a forecaster's record on the stock page:
  scored outcome plus ``stock_record_filter_sql`` (visible, not hedged /
  reported speech / ambiguous / weak basket / no claim / insider).
- Rows are slim on purpose: no target or entry price, no quote, no context,
  no source link. This route must never become a bulk pull of Wall St rows.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from sqlalchemy import text as sql_text

from services.prediction_visibility import stock_record_filter_sql
from services.scored_summary import SOURCE_CASE

MAX_TICKERS = 25
MAX_DAYS = 60
DEFAULT_DAYS = 7
PER_TICKER = 10
ROW_LIMIT = 250

_TICKER_RE = re.compile(r"^[A-Z0-9.\-]{1,15}$")
_SCORED = "('hit', 'correct', 'near', 'miss', 'incorrect')"


def parse_tickers(raw: Optional[str]) -> list[str]:
    """'nvda, AAPL,,brk.b' -> ['NVDA', 'AAPL', 'BRK.B'] (order kept, no repeats).

    Raises ValueError when empty, on a bad symbol, or past MAX_TICKERS."""
    out: list[str] = []
    for part in (raw or "").split(","):
        sym = part.strip().upper()
        if not sym:
            continue
        if not _TICKER_RE.match(sym):
            raise ValueError(f"Not a ticker symbol: {part.strip()[:20]!r}")
        if sym not in out:
            out.append(sym)
    if not out:
        raise ValueError("Give at least one ticker symbol")
    if len(out) > MAX_TICKERS:
        raise ValueError(f"At most {MAX_TICKERS} tickers")
    return out


def _iso_day(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    return value.isoformat()


SOURCES = ("wallst", "youtube", "x")


def decided_on_stocks(db, tickers: list[str], days: int = DEFAULT_DAYS,
                      today: Optional[dt.date] = None,
                      source: Optional[str] = None) -> dict:
    """Per-stock counts and the newest decided calls for ``tickers``.

    Window: check day from ``today - days + 1`` through ``today`` (UTC dates).
    Every asked ticker gets a counts row, zeros included, in the asked order.
    ``source`` (wallst / youtube / x) keeps one source only, counts and rows
    alike: the plug-in asks for Wall St only while YouTube and X call dates
    are still the day Eidolum read them (PR 151).
    """
    today = today or dt.datetime.utcnow().date()
    start = today - dt.timedelta(days=days - 1)
    end_excl = today + dt.timedelta(days=1)
    where = f"""
        FROM predictions p
        JOIN forecasters f ON f.id = p.forecaster_id
        WHERE p.ticker = ANY(:tickers)
          AND p.outcome IN {_SCORED}
          AND p.evaluation_date >= :start
          AND p.evaluation_date < :end_excl
          {stock_record_filter_sql("p")}
          {f"AND {SOURCE_CASE} = :src" if source in SOURCES else ""}
    """
    params = {"tickers": list(tickers), "start": start, "end_excl": end_excl}
    if source in SOURCES:
        params["src"] = source

    counts = {t: {"ticker": t, "decided": 0, "right": 0, "close": 0, "wrong": 0}
              for t in tickers}
    for r in db.execute(sql_text(f"""
        SELECT p.ticker, COUNT(*),
               COUNT(*) FILTER (WHERE p.outcome IN ('hit', 'correct')),
               COUNT(*) FILTER (WHERE p.outcome = 'near'),
               COUNT(*) FILTER (WHERE p.outcome IN ('miss', 'incorrect'))
        {where}
        GROUP BY p.ticker
    """), params).fetchall():
        counts[r[0]].update(decided=int(r[1]), right=int(r[2]),
                            close=int(r[3]), wrong=int(r[4]))

    rows = db.execute(sql_text(f"""
        SELECT id, ticker, direction, outcome, evaluation_date, prediction_date,
               forecaster_id, forecaster_name, source
        FROM (
            SELECT p.id, p.ticker, p.direction, p.outcome, p.evaluation_date,
                   p.prediction_date, f.id AS forecaster_id, f.name AS forecaster_name,
                   {SOURCE_CASE} AS source,
                   ROW_NUMBER() OVER (PARTITION BY p.ticker
                                      ORDER BY p.evaluation_date DESC, p.id DESC) AS rn
            {where}
        ) ranked
        WHERE rn <= {PER_TICKER}
        ORDER BY evaluation_date DESC, id DESC
        LIMIT {ROW_LIMIT}
    """), params).fetchall()

    calls = [{
        "id": r[0], "ticker": r[1], "direction": r[2], "outcome": r[3],
        "check_day": _iso_day(r[4]), "call_day": _iso_day(r[5]),
        "forecaster_id": r[6], "forecaster_name": r[7], "source": r[8],
    } for r in rows]

    return {
        "days": days,
        "source": source if source in SOURCES else None,
        "window": {"from": start.isoformat(), "to": today.isoformat()},
        "per_ticker_rows_max": PER_TICKER,
        "tickers": [counts[t] for t in tickers],
        "calls": calls,
    }
