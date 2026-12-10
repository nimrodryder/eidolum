"""What happened lately with one forecaster.

Powers GET /api/forecaster/{id}/activity, which the AI-assistant plug-in's
watchlist tool calls once per followed forecaster to answer "what happened
this week with the analysts I follow?":

  scored     their calls whose window ended in the last N days and that got
             a result (right / close / wrong), newest result first
  new_calls  calls they made in the last N days (open or already scored),
             newest first

Also powers GET /api/forecaster/{id}/accuracy-periods: exact right / close /
wrong counts for the last 12 months and the last 2 years, so the plug-in does
not have to estimate them from a capped page of the forecaster's latest calls.

Read-only. Outcomes, directions and dates only: no prices, targets or quotes.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

from routers._prediction_filters import hedged_filter_sql
from sqlalchemy import text as sql_text

from services.prediction_visibility import yt_visible_filter
from services.scored_summary import _counts

MAX_CALLS = 15

_RIGHT = "('hit', 'correct')"
_WRONG = "('miss', 'incorrect')"
_SCORED = "('hit', 'correct', 'near', 'miss', 'incorrect')"


def _iso(d):
    return d.isoformat() if d is not None else None


def _call(r):
    return {"id": r[0], "ticker": r[1], "company_name": r[2], "direction": r[3],
            "outcome": r[4], "prediction_date": _iso(r[5]),
            "evaluation_date": _iso(r[6]), "window_days": r[7]}


_COLS = """p.id, p.ticker, ts.company_name, p.direction, p.outcome,
           p.prediction_date, p.evaluation_date, p.window_days"""


def forecaster_activity(db, forecaster_id: int, days: int, now) -> dict:
    start = now - timedelta(days=days)
    params = {"fid": forecaster_id, "start": start, "end": now, "lim": MAX_CALLS}
    vis = f"{yt_visible_filter('p')}{hedged_filter_sql('p')}"

    scored_where = f"""p.forecaster_id = :fid AND p.outcome IN {_SCORED}
        AND p.evaluation_date >= :start AND p.evaluation_date <= :end AND {vis}"""
    right, close, wrong = db.execute(sql_text(f"""
        SELECT COUNT(*) FILTER (WHERE p.outcome IN {_RIGHT}),
               COUNT(*) FILTER (WHERE p.outcome = 'near'),
               COUNT(*) FILTER (WHERE p.outcome IN {_WRONG})
        FROM predictions p WHERE {scored_where}
    """), params).first()
    scored_calls = db.execute(sql_text(f"""
        SELECT {_COLS} FROM predictions p
        LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
        WHERE {scored_where}
        ORDER BY p.evaluation_date DESC, p.id DESC LIMIT :lim
    """), params).fetchall()

    new_where = f"""p.forecaster_id = :fid
        AND p.prediction_date >= :start AND p.prediction_date <= :end AND {vis}"""
    n_all, n_up, n_down = db.execute(sql_text(f"""
        SELECT COUNT(*),
               COUNT(*) FILTER (WHERE p.direction = 'bullish'),
               COUNT(*) FILTER (WHERE p.direction = 'bearish')
        FROM predictions p WHERE {new_where}
    """), params).first()
    new_calls = db.execute(sql_text(f"""
        SELECT {_COLS} FROM predictions p
        LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
        WHERE {new_where}
        ORDER BY p.prediction_date DESC, p.id DESC LIMIT :lim
    """), params).fetchall()

    last = db.execute(sql_text(f"""
        SELECT MAX(p.prediction_date) FROM predictions p
        WHERE p.forecaster_id = :fid AND {vis}
    """), params).scalar()

    return {
        "forecaster_id": forecaster_id,
        "window": {"from": _iso(start.date()), "to": _iso(now.date()), "days": days},
        "scored": {**_counts(right, close, wrong),
                   "calls": [_call(r) for r in scored_calls]},
        "new_calls": {"count": int(n_all or 0), "up": int(n_up or 0),
                      "down": int(n_down or 0),
                      "calls": [_call(r) for r in new_calls]},
        "last_call_date": _iso(last.date()) if last is not None else None,
    }


# (name, days). A call belongs to a period by the day its result came in.
ACCURACY_PERIODS = (("last_12_months", 365), ("last_2_years", 730))


def accuracy_periods(db, forecaster_id: int, now) -> dict:
    """Exact right / close / wrong per period, counted over every scored call
    (same visibility rules as the profile), not a page of the latest ones."""
    today = now.date()
    end = datetime.combine(today + timedelta(days=1), time.min)
    params = {"fid": forecaster_id, "end": end}
    cols = []
    for i, (_, days) in enumerate(ACCURACY_PERIODS):
        # The last `days` days up to and including today.
        params[f"s{i}"] = datetime.combine(today - timedelta(days=days - 1), time.min)
        in_period = f"p.evaluation_date >= :s{i}"
        cols += [f"COUNT(*) FILTER (WHERE {in_period} AND p.outcome IN {_RIGHT})",
                 f"COUNT(*) FILTER (WHERE {in_period} AND p.outcome = 'near')",
                 f"COUNT(*) FILTER (WHERE {in_period} AND p.outcome IN {_WRONG})"]
    widest = max(range(len(ACCURACY_PERIODS)), key=lambda i: ACCURACY_PERIODS[i][1])
    row = db.execute(sql_text(f"""
        SELECT {", ".join(cols)}
        FROM predictions p
        WHERE p.forecaster_id = :fid AND p.outcome IN {_SCORED}
          AND p.evaluation_date >= :s{widest} AND p.evaluation_date < :end
          AND {yt_visible_filter('p')}{hedged_filter_sql('p')}
    """), params).first()
    periods = {}
    for i, (name, days) in enumerate(ACCURACY_PERIODS):
        periods[name] = {"days": days, "from": _iso(params[f"s{i}"].date()),
                         **_counts(*row[i * 3:i * 3 + 3])}
    return {"forecaster_id": forecaster_id, "as_of": _iso(today), "periods": periods}
