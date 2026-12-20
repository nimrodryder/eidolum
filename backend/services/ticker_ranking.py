"""Rank forecasters on ONE ticker without letting tiny samples win.

Same Bayesian shrinkage as the sector/theme top lists (routers/themes.py,
commit 759699c):

    adjusted = (points + C * m) / (scored + C)
    points   = right + 0.5 * close          (site-wide three-tier accuracy)
    m        = the ticker's pooled accuracy over everyone listed
    C        = THEME_SECTOR_SHRINKAGE_C (default 20)

A forecaster who is 4/4 on a ticker gets pulled most of the way back to the
ticker's average, so they cannot top the list on a coin flip, while a record
of 60+ calls keeps close to its true rate. `adjusted` is only a sort key:
responses show the raw accuracy and the call count, never the adjusted score.
"""
from __future__ import annotations

from typing import Iterable


# "Most accurate on this stock": 10 checked calls on the stock, or 5 when
# fewer than STOCK_STEP_DOWN_BELOW forecasters reach 10 (decided 2026-12-11).
STOCK_MIN_STEPS = (10, 5)
STOCK_STEP_DOWN_BELOW = 3


def three_tier_accuracy(right: int, close: int, scored: int) -> float:
    return round((right + 0.5 * close) / scored * 100, 1) if scored > 0 else 0.0


def rank_ticker_forecasters(
    stats: Iterable[tuple[int, int, int, int]],
    min_scored: int = 3,
    shrink_c: int = 20,
) -> list[dict]:
    """stats rows: (forecaster_id, scored, right, close).

    Returns dicts sorted best first with forecaster_id, scored, right, close,
    accuracy (raw three-tier %) and the hidden sort key `_adjusted`.
    """
    rows = [
        (int(fid), int(scored), int(right), int(close or 0))
        for fid, scored, right, close in stats
        if scored and int(scored) >= min_scored
    ]
    if not rows:
        return []
    total_scored = sum(r[1] for r in rows)
    total_points = sum(r[2] + 0.5 * r[3] for r in rows)
    mean = total_points / total_scored if total_scored else 0.5
    c = max(1, int(shrink_c))
    out = []
    for fid, scored, right, close in rows:
        points = right + 0.5 * close
        out.append({
            "forecaster_id": fid,
            "scored": scored,
            "right": right,
            "close": close,
            "accuracy": three_tier_accuracy(right, close, scored),
            "_adjusted": (points + c * mean) / (scored + c),
        })
    out.sort(key=lambda r: (-r["_adjusted"], -r["scored"], r["forecaster_id"]))
    return out


def rank_with_stock_minimum(
    stats: Iterable[tuple[int, int, int, int]],
    ticker: str,
    asked: int | None = None,
    shrink_c: int = 20,
) -> tuple[list[dict], int, str | None]:
    """Rank with the stock minimum: 10 checked calls, or 5 when fewer than
    STOCK_STEP_DOWN_BELOW forecasters reach 10. ``asked`` (a caller's own
    minimum) is used as is. Returns (ranked, minimum used, note or None)."""
    stats = list(stats)
    ranked: list[dict] = []
    used = asked or STOCK_MIN_STEPS[0]
    for used in ((asked,) if asked else STOCK_MIN_STEPS):
        ranked = rank_ticker_forecasters(stats, min_scored=used, shrink_c=shrink_c)
        if len(ranked) >= STOCK_STEP_DOWN_BELOW:
            break
    note = None
    if not asked and used < STOCK_MIN_STEPS[0] and ranked:
        note = (f"Few forecasters have {STOCK_MIN_STEPS[0]}+ checked calls on {ticker}, "
                f"so this list includes records with {used}+.")
    return ranked, used, note


_SCORED_SQL = "('hit', 'correct', 'near', 'miss', 'incorrect')"


def ticker_forecaster_sources(db, ticker: str, forecaster_ids: list[int]) -> dict[int, str]:
    """Where each listed forecaster's scored calls on this ticker came from:
    'wallst', 'youtube', 'x' or 'other' (the one most of their calls on the
    ticker carry; same grouping as the leaderboard's ?source= filter).

    Lets a client show, say, only analysts in a "most accurate on NVDA" list.
    Runs in a savepoint and returns {} on any error, so it can never break the
    page that calls it.
    """
    ids = sorted({int(i) for i in forecaster_ids})
    if not ids:
        return {}
    from sqlalchemy import text as sql_text

    from services.scored_summary import SOURCE_CASE
    try:
        with db.begin_nested():
            rows = db.execute(sql_text(f"""
                SELECT p.forecaster_id, MODE() WITHIN GROUP (ORDER BY {SOURCE_CASE})
                FROM predictions p
                WHERE p.ticker = :t AND p.forecaster_id = ANY(:ids)
                  AND p.outcome IN {_SCORED_SQL}
                GROUP BY p.forecaster_id
            """), {"t": ticker, "ids": ids}).fetchall()
    except Exception:
        return {}
    return {int(r[0]): r[1] for r in rows if r[1]}


def ticker_latest_calls(db, ticker: str, forecaster_ids: list[int]) -> dict[int, dict]:
    """Each listed forecaster's newest call on this ticker, open or checked:
    {forecaster_id: {prediction_id, direction, prediction_date,
    evaluation_date, outcome}}.

    Pairs "most accurate on this stock" with "what did they say last", so a
    portfolio check can show both. Same visibility as the stock page counts
    (ambiguous-symbol and weak-basket rows hidden). Runs in a savepoint and
    returns {} on any error, so it can never break the page that calls it.
    """
    ids = sorted({int(i) for i in forecaster_ids})
    if not ids:
        return {}
    from sqlalchemy import text as sql_text

    # Same rows as the ranking and the on-ticker record (one count everywhere).
    from services.prediction_visibility import stock_record_filter_sql
    hide = stock_record_filter_sql("p")
    try:
        with db.begin_nested():
            rows = db.execute(sql_text(f"""
                SELECT DISTINCT ON (p.forecaster_id)
                       p.forecaster_id, p.id, p.direction, p.prediction_date,
                       p.evaluation_date, p.outcome
                FROM predictions p
                WHERE p.ticker = :t AND p.forecaster_id = ANY(:ids)
                  AND p.prediction_date IS NOT NULL{hide}
                ORDER BY p.forecaster_id, p.prediction_date DESC, p.id DESC
            """), {"t": ticker, "ids": ids}).fetchall()
    except Exception:
        return {}

    def _iso(v):
        return v.isoformat() if hasattr(v, "isoformat") else (str(v) if v else None)

    return {
        int(r[0]): {
            "prediction_id": int(r[1]),
            "direction": r[2],
            "prediction_date": _iso(r[3]),
            "evaluation_date": _iso(r[4]),
            "outcome": r[5],
        }
        for r in rows
    }


def few_calls_forecasters(stats: Iterable[tuple[int, int, int, int]], limit: int = 3) -> list[dict]:
    """Who has the most checked calls on a stock where nobody reaches the
    stock minimum (STOCK_MIN_STEPS[-1]). Used for the "not enough calls yet"
    state: the page names them with counts only ("right 2 of 3"), never a
    percentage and never as "most accurate".

    stats rows: (forecaster_id, scored, right, close). Sorted by most checked
    calls, then most right, then id.
    """
    rows = [
        (int(fid), int(scored), int(right), int(close or 0))
        for fid, scored, right, close in stats
        if scored and int(scored) > 0
    ]
    rows.sort(key=lambda r: (-r[1], -r[2], r[0]))
    return [
        {"forecaster_id": fid, "scored": scored, "right": right, "close": close}
        for fid, scored, right, close in rows[:max(0, int(limit))]
    ]


def up_call_baseline(db, ticker: str) -> dict | None:
    """How often calls that said "up" on this stock turned out right:
    {"checked": N, "right_pct": P} with P on the site's three-tier scale
    (right = 1, close = 0.5), or None when there are none.

    A record on a stock that only went up is easy to get by always saying
    "up"; this is the yardstick the stock page shows next to each record.
    Runs in a savepoint and returns None on any error.
    """
    from sqlalchemy import text as sql_text

    from routers._prediction_filters import ambiguous_symbol_filter_sql, weak_basket_filter_sql
    hide = ambiguous_symbol_filter_sql("p") + weak_basket_filter_sql("p")
    try:
        with db.begin_nested():
            row = db.execute(sql_text(f"""
                SELECT COUNT(*),
                       COUNT(*) FILTER (WHERE p.outcome IN ('hit', 'correct')),
                       COUNT(*) FILTER (WHERE p.outcome = 'near')
                FROM predictions p
                WHERE p.ticker = :t AND p.direction = 'bullish'
                  AND p.outcome IN {_SCORED_SQL}{hide}
            """), {"t": ticker}).first()
    except Exception:
        return None
    checked = int(row[0] or 0) if row else 0
    if checked == 0:
        return None
    return {"checked": checked,
            "right_pct": three_tier_accuracy(int(row[1] or 0), int(row[2] or 0), checked)}
