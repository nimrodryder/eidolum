"""One forecaster's record on one stock.

Powers GET /api/forecaster/{id}/on-ticker/{ticker}, which the AI-assistant
plug-in uses to answer "should I trust this call?": when someone reads that a
bank or an influencer just made a call on a stock, how did that same source do
on that same stock before?

Read-only. Outcomes, directions and dates only: no prices, targets or quotes.
"""
from __future__ import annotations

from sqlalchemy import text as sql_text

from routers._prediction_filters import hedged_filter_sql
from services.prediction_visibility import yt_visible_filter
from services.sector_filter import effective_sector
from utils.sector import DISPLAY_OTHER

MAX_CALLS = 10

_RIGHT = ("hit", "correct")
_WRONG = ("miss", "incorrect")
_SCORED = _RIGHT + ("near",) + _WRONG


def _tally(rows):
    right = sum(1 for o in rows if o in _RIGHT)
    close = sum(1 for o in rows if o == "near")
    wrong = sum(1 for o in rows if o in _WRONG)
    n = right + close + wrong
    return {"scored": n, "right": right, "close": close, "wrong": wrong,
            "accuracy": round(100.0 * (right + 0.5 * close) / n, 1) if n else None}


def forecaster_on_ticker(db, forecaster_id: int, ticker: str) -> dict:
    from utils.ticker import canonical_ticker
    ticker = canonical_ticker(ticker)
    rows = db.execute(sql_text(f"""
        SELECT p.id, p.direction, p.outcome, p.prediction_date, p.evaluation_date,
               p.window_days, p.sector
        FROM predictions p
        WHERE p.forecaster_id = :fid AND p.ticker = :t
          AND {yt_visible_filter('p')}{hedged_filter_sql('p')}
        ORDER BY p.prediction_date DESC NULLS LAST, p.id DESC
    """), {"fid": forecaster_id, "t": ticker}).fetchall()

    ref = db.execute(sql_text(
        "SELECT company_name, sector FROM ticker_sectors WHERE ticker = :t"), {"t": ticker}).first()
    # Same rule as every other view (services/sector_filter): the call's own
    # stamped sector first, the reference row only when that does not place.
    sector = effective_sector(next((r[6] for r in rows if r[6]), None), ref[1] if ref else None)

    scored = [r for r in rows if r[2] in _SCORED]
    dated = [r[3] for r in rows if r[3] is not None]
    record = _tally([r[2] for r in scored])
    record.update(
        up=_tally([r[2] for r in scored if r[1] == "bullish"]),
        down=_tally([r[2] for r in scored if r[1] == "bearish"]),
        open=sum(1 for r in rows if r[2] == "pending"),
        total_calls=len(rows),
        first_call_date=min(dated).date().isoformat() if dated else None,
        last_call_date=max(dated).date().isoformat() if dated else None,
    )
    return {
        "forecaster_id": forecaster_id,
        "ticker": ticker,
        "company_name": ref[0] if ref else None,
        "sector": None if sector == DISPLAY_OTHER else sector,
        "on_ticker": record,
        "calls": [
            {"id": r[0], "direction": r[1], "outcome": r[2],
             "prediction_date": r[3].isoformat() if r[3] else None,
             "evaluation_date": r[4].isoformat() if r[4] else None,
             "window_days": r[5]}
            for r in rows[:MAX_CALLS]
        ],
    }
