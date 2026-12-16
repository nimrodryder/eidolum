"""Two forecasters side by side, optionally within one sector.

Powers GET /api/forecasters/compare, which the AI-assistant plug-in uses to
answer "Goldman vs Morgan Stanley on chip stocks": for each of the two, the
same numbers the leaderboard uses (right / close / wrong, 13-week return of
up calls above the S&P 500, the always-up comparison), restricted to the
sector when one is given, plus a head-to-head on the stocks both of them
called.

Read-only. Outcomes, directions, dates and Eidolum-computed returns only: no
prices, targets or quotes.
"""
from __future__ import annotations

from sqlalchemy import text as sql_text

from services.alpha_rank import ALPHA_MIN_CALLS, ALPHA_TABLE, ALPHA_WINDOW_DAYS

MAX_SHARED_TICKERS = 8

_RIGHT = ("hit", "correct")
_WRONG = ("miss", "incorrect")
_SCORED = "('hit', 'correct', 'near', 'miss', 'incorrect')"


def _tally(right, close, wrong):
    right, close, wrong = int(right or 0), int(close or 0), int(wrong or 0)
    n = right + close + wrong
    return {"scored": n, "right": right, "close": close, "wrong": wrong,
            "accuracy": round(100.0 * (right + 0.5 * close) / n, 1) if n else None}


def _sum(tallies):
    return _tally(*(sum(t[k] for t in tallies) for k in ("right", "close", "wrong")))


def _up_vs_sp500(db, fid, where_clauses, params):
    where = " AND ".join(list(where_clauses) + [
        "p.forecaster_id = :fid", "p.direction = 'bullish'",
        "a.window_close <= CURRENT_DATE",
        f"a.window_close > CURRENT_DATE - {int(ALPHA_WINDOW_DAYS)}",
    ])
    try:
        n, avg, stock, spy = db.execute(sql_text(f"""
            SELECT COUNT(*), AVG(a.alpha_13w), AVG(a.stock_return), AVG(a.spy_return)
            FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
            WHERE {where}
        """), {**params, "fid": fid}).first()
    except Exception as e:
        print(f"[Compare] alpha unavailable for {fid}: {e}")
        try: db.rollback()
        except Exception: pass
        return {"calls": 0, "avg_alpha": None, "avg_stock_return": None, "avg_sp500_return": None}
    n = int(n or 0)
    # Same floor as the track record: a few calls are not a record.
    ok = n >= ALPHA_MIN_CALLS and avg is not None
    return {"calls": n,
            "avg_alpha": round(float(avg), 2) if ok else None,
            # Plain 13-week moves behind avg_alpha (stock, and the S&P 500 over the same days).
            "avg_stock_return": round(float(stock), 2) if ok and stock is not None else None,
            "avg_sp500_return": round(float(spy), 2) if ok and spy is not None else None}


def compare_forecasters(db, a: int, b: int, sector: str | None = None) -> dict | None:
    """None when the request targets a source whose feature flag is off."""
    from routers.forecasters import _always_up_baseline
    from routers.leaderboard import _leaderboard_filter_clauses

    built = _leaderboard_filter_clauses(db, sector=sector, scored_only=False)
    if built is None:
        return None
    where_clauses, params, _ = built
    where = " AND ".join(where_clauses)

    per_ticker: dict[int, dict[str, dict]] = {a: {}, b: {}}
    for fid, ticker, right, close, wrong in db.execute(sql_text(f"""
        SELECT p.forecaster_id, p.ticker,
               COUNT(*) FILTER (WHERE p.outcome IN ('hit', 'correct')),
               COUNT(*) FILTER (WHERE p.outcome = 'near'),
               COUNT(*) FILTER (WHERE p.outcome IN ('miss', 'incorrect'))
        FROM predictions p
        WHERE {where} AND p.forecaster_id IN (:fa, :fb) AND p.outcome IN {_SCORED}
          AND p.ticker IS NOT NULL
        GROUP BY p.forecaster_id, p.ticker
    """), {**params, "fa": a, "fb": b}).fetchall():
        per_ticker[fid][ticker] = _tally(right, close, wrong)

    open_calls = dict(db.execute(sql_text(f"""
        SELECT p.forecaster_id, COUNT(*) FROM predictions p
        WHERE {where} AND p.forecaster_id IN (:fa, :fb) AND p.outcome = 'pending'
        GROUP BY p.forecaster_id
    """), {**params, "fa": a, "fb": b}).fetchall())

    shared = sorted(set(per_ticker[a]) & set(per_ticker[b]))
    top = sorted(shared, key=lambda t: (-(per_ticker[a][t]["scored"] + per_ticker[b][t]["scored"]), t))

    def side(fid):
        return {
            "forecaster_id": fid,
            "record": _sum(per_ticker[fid].values()),
            "open": int(open_calls.get(fid, 0)),
            "stocks_called": len(per_ticker[fid]),
            "up_vs_sp500": _up_vs_sp500(db, fid, where_clauses, params),
            **_always_up_baseline(db, fid, where_clauses, params),
        }

    return {
        "sector": sector,
        "a": side(a),
        "b": side(b),
        "shared": {
            "tickers": len(shared),
            "a": _sum([per_ticker[a][t] for t in shared]),
            "b": _sum([per_ticker[b][t] for t in shared]),
            "top": [{"ticker": t, "a": per_ticker[a][t], "b": per_ticker[b][t]}
                    for t in top[:MAX_SHARED_TICKERS]],
        },
    }
