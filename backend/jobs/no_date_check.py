"""One-year check for calls with a target and no stated date. DRAFT, OFF.

The owner's rule (2026-12-23): such a call is its own group. We check it once,
12 months after it was said, by our clock: the price then, the share of the
way to the target, the stock and the index over that year, and "moved away"
if it went the other way. No right / wrong; never in the accuracy percent or a
ranking. The arithmetic is services/fair_score.no_date_check.

Runs only when the FAIR_SCORE_STORE switch is on AND migration 0029 has run;
otherwise it returns at once. It is NOT scheduled in worker.py: scheduling is
part of the go-live step.

Which calls: a target, a timeframe_source that marks the window as the
classifier's own (services/fair_score.UNDATED_TIMEFRAME_SOURCES), and no final
check yet. Calls under a year old get state 'less_than_a_year'.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import text as sql_text

INDEX_TICKER = "SPY"


def run_no_date_checks(limit: int = 2000) -> dict:
    from database import BgSessionLocal as SessionLocal
    from services.fair_score import (
        UNDATED_TIMEFRAME_SOURCES, NO_DATE_CHECK_MONTHS, add_months, no_date_check,
    )
    from services.fair_score_store import NO_DATE_TABLE, fair_store_ready, write_no_date_checks
    from jobs.historical_evaluator import _closest_price, _fetch_history

    db = SessionLocal()
    try:
        if not fair_store_ready(db):
            return {"skipped": "switch off or migration not run"}
        rows = db.execute(sql_text(f"""
            SELECT p.id, p.ticker, p.prediction_date, p.entry_price, p.target_price,
                   p.target_low, p.target_high
            FROM predictions p
            LEFT JOIN {NO_DATE_TABLE} c ON c.prediction_id = p.id
            WHERE LOWER(COALESCE(p.timeframe_source, '')) = ANY(:srcs)
              AND (p.target_price IS NOT NULL OR p.target_low IS NOT NULL)
              AND p.prediction_date IS NOT NULL
              AND (c.prediction_id IS NULL OR c.state = 'less_than_a_year')
            ORDER BY p.ticker
            LIMIT :lim
        """), {"srcs": sorted(UNDATED_TIMEFRAME_SOURCES), "lim": limit}).fetchall()
    finally:
        db.close()

    today = datetime.utcnow().date()
    by_ticker = defaultdict(list)
    for r in rows:
        by_ticker[r[1]].append(r)
    index_prices = _fetch_history(INDEX_TICKER, None, None) or {}

    out = []
    for ticker, rs in by_ticker.items():
        prices = None
        for (pid, _t, said, entry, tgt, lo, hi) in rs:
            said_d = said.date() if hasattr(said, "date") else said
            due = add_months(said_d, NO_DATE_CHECK_MONTHS)
            if prices is None and due <= today:
                prices = _fetch_history(ticker, None, None) or {}
            start = (_closest_price(prices, said_d) if prices else None) or entry
            then = _closest_price(prices, due) if (prices and due <= today) else None
            c = no_date_check(
                start, lo if lo is not None else tgt, hi, said_d, today, price_then=then,
                index_start=_closest_price(index_prices, said_d),
                index_then=_closest_price(index_prices, due) if due <= today else None,
            )
            out.append((pid, c))

    db = SessionLocal()
    try:
        n = write_no_date_checks(db, out)
        db.commit()
    finally:
        db.close()
    states = defaultdict(int)
    for _, c in out:
        states[c.state] += 1
    return {"written": n, "states": dict(states)}


if __name__ == "__main__":
    print(run_no_date_checks())
