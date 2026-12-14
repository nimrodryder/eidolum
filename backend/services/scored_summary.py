"""What was checked lately, and how fresh each source is.

Powers GET /api/activity/scored-summary (used by the AI-assistant plug-in's
"what was checked this week" tool). Old calls keep reaching the end of their
time window every day, so this has something new to say even when few new
calls are being collected.

Three read-only parts, built only from Eidolum's own outcomes:

  scored     calls whose window ended in the last N days and that have a
             result: totals, per source, the forecasters with the most right
             calls in the window, and a sample of the calls.
  last_checked_at  when the scorer last gave any call its result (powers
             "results last checked" on the site).
  freshness  per source: the date of the newest call, how many calls arrived
             in the last 7 / 30 days, and calls per month for the last 12
             months, so a reader can see a collection gap instead of
             mistaking old data for current.

No prices, targets, quotes or links leave this module. Community/user
predictions are left out (only Wall St, YouTube and X sources).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import text as sql_text

from routers._prediction_filters import hedged_filter_sql
from services.prediction_visibility import yt_visible_filter

SOURCES = ("wallst", "youtube", "x")
MIN_FORECASTER_CALLS = 3
MAX_FORECASTERS = 15
MAX_CALLS = 30
FRESHNESS_MONTHS = 12

# Same grouping as the leaderboard's ?source= filter (routers/leaderboard.py).
SOURCE_CASE = """CASE
    WHEN p.source_type IN ('x', 'twitter') OR p.verified_by = 'x_scraper' THEN 'x'
    WHEN p.source_type = 'youtube' THEN 'youtube'
    WHEN p.source_type = 'article' OR p.verified_by IN
         ('massive_benzinga', 'benzinga_api', 'fmp_ratings', 'fmp_grades', 'fmp_pt',
          'fmp_daily_grades', 'alphavantage', 'benzinga_rss', 'marketbeat_rss', 'yfinance')
         THEN 'wallst'
    ELSE 'other' END"""

_RIGHT = "('hit', 'correct')"
_WRONG = "('miss', 'incorrect')"
_SCORED = "('hit', 'correct', 'near', 'miss', 'incorrect')"


def _visible():
    return f"{yt_visible_filter('p')}{hedged_filter_sql('p')}"


def accuracy_pct(right, close, wrong):
    """Site-wide rule: right = 1, close = 1/2, wrong = 0."""
    n = (right or 0) + (close or 0) + (wrong or 0)
    return round(100.0 * ((right or 0) + 0.5 * (close or 0)) / n, 1) if n else None


def _counts(right, close, wrong):
    right, close, wrong = int(right or 0), int(close or 0), int(wrong or 0)
    return {"scored": right + close + wrong, "right": right, "close": close,
            "wrong": wrong, "accuracy": accuracy_pct(right, close, wrong)}


def _iso(d):
    return d.isoformat() if d is not None else None


def _month_keys(now, months):
    """['2026-01', ..., '2026-12'] ending with the current month."""
    y, m, out = now.year, now.month, []
    for _ in range(months):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return list(reversed(out))


def build_scored(db, days, now):
    start = now - timedelta(days=days)
    params = {"start": start, "end": now}
    where = f"""
        p.outcome IN {_SCORED}
        AND p.evaluation_date >= :start AND p.evaluation_date <= :end
        AND {_visible()}"""

    by_source = {s: _counts(0, 0, 0) for s in SOURCES}
    rows = db.execute(sql_text(f"""
        SELECT src,
               COUNT(*) FILTER (WHERE outcome IN {_RIGHT}),
               COUNT(*) FILTER (WHERE outcome = 'near'),
               COUNT(*) FILTER (WHERE outcome IN {_WRONG})
        FROM (SELECT {SOURCE_CASE} AS src, p.outcome FROM predictions p WHERE {where}) t
        GROUP BY src
    """), params).fetchall()
    for src, right, close, wrong in rows:
        if src in by_source:
            by_source[src] = _counts(right, close, wrong)
    total = _counts(*(sum(by_source[s][k] for s in SOURCES) for k in ("right", "close", "wrong")))

    forecasters = [
        {"forecaster_id": r[0], "name": r[1], "firm": r[2], "source": r[3],
         **_counts(r[4], r[5], r[6]),
         "overall_accuracy": round(float(r[7]), 1) if r[7] is not None else None}
        for r in db.execute(sql_text(f"""
            SELECT f.id, f.name, f.firm, t.src, t.right_n, t.close_n, t.wrong_n, f.accuracy_score
            FROM (
                SELECT p.forecaster_id, MIN({SOURCE_CASE}) AS src,
                       COUNT(*) FILTER (WHERE p.outcome IN {_RIGHT}) AS right_n,
                       COUNT(*) FILTER (WHERE p.outcome = 'near') AS close_n,
                       COUNT(*) FILTER (WHERE p.outcome IN {_WRONG}) AS wrong_n
                FROM predictions p
                WHERE {where} AND {SOURCE_CASE} <> 'other'
                GROUP BY p.forecaster_id
                HAVING COUNT(*) >= :min_calls
            ) t
            JOIN forecasters f ON f.id = t.forecaster_id
            ORDER BY (t.right_n + 0.5 * t.close_n) DESC, t.wrong_n ASC, f.id
            LIMIT :lim
        """), {**params, "min_calls": MIN_FORECASTER_CALLS, "lim": MAX_FORECASTERS}).fetchall()
    ]

    calls = [
        {"id": r[0], "ticker": r[1], "direction": r[2], "outcome": r[3],
         "prediction_date": _iso(r[4]), "evaluation_date": _iso(r[5]), "window_days": r[6],
         "forecaster_id": r[7], "forecaster_name": r[8], "source": r[9], "company_name": r[10]}
        for r in db.execute(sql_text(f"""
            SELECT p.id, p.ticker, p.direction, p.outcome, p.prediction_date,
                   p.evaluation_date, p.window_days, f.id, f.name, {SOURCE_CASE} AS src,
                   ts.company_name
            FROM predictions p
            JOIN forecasters f ON f.id = p.forecaster_id
            LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
            WHERE {where} AND {SOURCE_CASE} <> 'other'
            ORDER BY p.evaluation_date DESC, p.id DESC
            LIMIT :lim
        """), {**params, "lim": MAX_CALLS}).fetchall()
    ]

    return {"window_days": days, "from": start.date().isoformat(), "to": now.date().isoformat(),
            **total, "by_source": by_source, "forecasters": forecasters, "calls": calls}


def build_freshness(db, now):
    months = _month_keys(now, FRESHNESS_MONTHS)
    first = datetime(int(months[0][:4]), int(months[0][5:]), 1)
    out = {s: {"latest_call_date": None, "calls_last_7d": 0, "calls_last_30d": 0,
               "monthly_calls": {m: 0 for m in months}} for s in SOURCES}
    # Calls dated in the future are data errors; keep them out of "latest".
    where = f"p.prediction_date >= :first AND p.prediction_date <= :now AND {_visible()}"
    params = {"first": first, "now": now}

    for src, latest, d7, d30 in db.execute(sql_text(f"""
        SELECT src, MAX(prediction_date),
               COUNT(*) FILTER (WHERE prediction_date >= :d7),
               COUNT(*) FILTER (WHERE prediction_date >= :d30)
        FROM (SELECT {SOURCE_CASE} AS src, p.prediction_date FROM predictions p WHERE {where}) t
        GROUP BY src
    """), {**params, "d7": now - timedelta(days=7), "d30": now - timedelta(days=30)}).fetchall():
        if src in out:
            out[src].update(latest_call_date=latest.date().isoformat() if latest else None,
                            calls_last_7d=int(d7 or 0), calls_last_30d=int(d30 or 0))

    for src, month, n in db.execute(sql_text(f"""
        SELECT src, to_char(prediction_date, 'YYYY-MM'), COUNT(*)
        FROM (SELECT {SOURCE_CASE} AS src, p.prediction_date FROM predictions p WHERE {where}) t
        GROUP BY src, 2
    """), params).fetchall():
        if src in out and month in out[src]["monthly_calls"]:
            out[src]["monthly_calls"][month] = int(n or 0)

    for s in SOURCES:
        out[s]["monthly_calls"] = [{"month": m, "calls": out[s]["monthly_calls"][m]} for m in months]
    return out


def build_last_checked(db, now, lookback_days=30):
    """When the scorer last gave a call its result (UTC ISO, or None).

    Shown on the site as "results last checked". Only looks back
    `lookback_days`: an older value would mean scoring stopped, and then the
    site should say nothing rather than show a stale date as fresh."""
    rows = db.execute(sql_text(f"""
        SELECT MAX(p.evaluated_at) FROM predictions p
        WHERE p.outcome IN {_SCORED}
          AND p.evaluated_at >= :since AND p.evaluated_at <= :now
          AND {_visible()}
    """), {"since": now - timedelta(days=lookback_days), "now": now}).fetchall()
    latest = rows[0][0] if rows else None
    return latest.replace(microsecond=0).isoformat() + "Z" if latest else None


def build_summary(db, days=7, now=None):
    now = now or datetime.utcnow()
    return {"as_of": now.replace(microsecond=0).isoformat() + "Z",
            "last_checked_at": build_last_checked(db, now),
            "scored": build_scored(db, days, now),
            "freshness": build_freshness(db, now)}
