"""refresh_alpha_13w.py — fill prediction_alpha_13w from price_bars.

For every directional (bullish/bearish) prediction whose 13-week window has
closed, compute the signed 13-week excess return vs SPY and store it once in
the prediction_alpha_13w side table (migration 0026). The leaderboard ranks on
these values — see services/alpha_rank.py for the why.

Properties:
  * Reads price_bars only. No external API calls, no writes to predictions.
  * Idempotent: INSERT .. ON CONFLICT DO NOTHING, and rows already present are
    skipped up front. Safe to re-run at any time.
  * First run (empty table) walks the whole history one calendar quarter of
    predictions per statement; later runs only revisit the last
    RETRY_LOOKBACK_DAYS of predictions, which also picks up calls whose price
    bars arrived late.
  * If the table does not exist yet (migration not run) it logs and returns —
    the leaderboard keeps its accuracy fallback until then.

Entry = first close strictly AFTER the call date (within 7 days), so the value
is what a follower could actually have traded. Exit = last close on or before
entry + 91 days (within 7 days back). SPY is read on the same two bar dates.
Crypto-sector rows are skipped: several coin symbols collide with equity
tickers in price_bars and would be priced off the wrong asset.
"""
from __future__ import annotations

import time
from datetime import date, timedelta

from sqlalchemy import text as sql_text

from services.alpha_rank import (
    ALPHA_HORIZON_DAYS, ALPHA_MAX_ABS_STOCK_RETURN, ALPHA_TABLE,
)
from services.prediction_visibility import unscored_sql

RETRY_LOOKBACK_DAYS = 3 * 365
_BATCH_DAYS = 92

_FILL_SQL = f"""
INSERT INTO {ALPHA_TABLE}
    (prediction_id, forecaster_id, alpha_13w, stock_return, spy_return,
     entry_date, window_close)
SELECT c.id, c.forecaster_id,
       ROUND((c.sgn * ((x.close / e.close - 1) - (sx.close / se.close - 1)) * 100)::numeric, 2),
       ROUND(((x.close / e.close - 1) * 100)::numeric, 2),
       ROUND(((sx.close / se.close - 1) * 100)::numeric, 2),
       e.bar_date,
       e.bar_date + {ALPHA_HORIZON_DAYS}
FROM (
    SELECT p.id, p.forecaster_id, UPPER(p.ticker) AS tk,
           p.prediction_date::date AS d,
           CASE WHEN p.direction = 'bullish' THEN 1 ELSE -1 END AS sgn
    FROM predictions p
    WHERE p.direction IN ('bullish', 'bearish')
      AND p.prediction_date IS NOT NULL
      AND p.forecaster_id IS NOT NULL
      AND p.ticker IS NOT NULL
      AND COALESCE(p.sector, '') <> 'Crypto'
      -- Calls held back while they are checked again (2026-12-23) get no
      -- 13-week row, so they count on no board and in no "proven" verdict.
      -- The data change that labels them also takes out their existing rows;
      -- once the label is cleared the next refresh adds them back.
      AND NOT (COALESCE(p.evaluation_deferred, FALSE)
               AND COALESCE(p.evaluation_deferred_reason, '') LIKE 'rechecking%')
      AND p.prediction_date >= :lo
      AND p.prediction_date <  :hi
      AND NOT {unscored_sql("p")}
      AND NOT EXISTS (SELECT 1 FROM {ALPHA_TABLE} a WHERE a.prediction_id = p.id)
) c
JOIN LATERAL (
    SELECT b.bar_date, b.close FROM price_bars b
    WHERE b.ticker = c.tk AND b.bar_date > c.d AND b.bar_date <= c.d + 7
    ORDER BY b.bar_date ASC LIMIT 1
) e ON TRUE
JOIN LATERAL (
    SELECT b.bar_date, b.close FROM price_bars b
    WHERE b.ticker = c.tk
      AND b.bar_date <= e.bar_date + {ALPHA_HORIZON_DAYS}
      AND b.bar_date >  e.bar_date + {ALPHA_HORIZON_DAYS} - 7
    ORDER BY b.bar_date DESC LIMIT 1
) x ON TRUE
JOIN LATERAL (
    SELECT b.close FROM price_bars b
    WHERE b.ticker = 'SPY' AND b.bar_date <= e.bar_date AND b.bar_date > e.bar_date - 7
    ORDER BY b.bar_date DESC LIMIT 1
) se ON TRUE
JOIN LATERAL (
    SELECT b.close FROM price_bars b
    WHERE b.ticker = 'SPY' AND b.bar_date <= x.bar_date AND b.bar_date > x.bar_date - 7
    ORDER BY b.bar_date DESC LIMIT 1
) sx ON TRUE
WHERE e.close > 0 AND se.close > 0
  AND ABS(x.close / e.close - 1) <= {ALPHA_MAX_ABS_STOCK_RETURN}
ON CONFLICT (prediction_id) DO NOTHING
"""


# Calls taken out of every score (no date / fair value) leave the 13-week table
# too. The table is derived from price_bars, so this only drops cached values:
# clearing the call's flag lets the next refresh compute it again.
_PRUNE_SQL = f"""
DELETE FROM {ALPHA_TABLE} a
USING predictions p
WHERE p.id = a.prediction_id AND {unscored_sql("p")}
"""


def _table_exists(db) -> bool:
    try:
        return db.execute(sql_text("SELECT to_regclass(:t)"), {"t": ALPHA_TABLE}).scalar() is not None
    except Exception:
        db.rollback()
        return False


def refresh_alpha_13w(db, full: bool = False, today: date | None = None) -> dict:
    """Fill missing prediction_alpha_13w rows. Returns {"inserted", "batches", "ms"}."""
    t0 = time.time()
    if not _table_exists(db):
        print(f"[alpha_13w] {ALPHA_TABLE} missing — run migrations/0026_prediction_alpha_13w.sql", flush=True)
        return {"inserted": 0, "batches": 0, "ms": 0, "skipped": "no_table"}

    pruned = max(db.execute(sql_text(_PRUNE_SQL)).rowcount or 0, 0)
    db.commit()

    today = today or date.today()
    # Only calls whose 13w window (plus the up-to-7-day entry lag) has closed.
    hi_cap = today - timedelta(days=ALPHA_HORIZON_DAYS + 1)

    existing = db.execute(sql_text(f"SELECT EXISTS (SELECT 1 FROM {ALPHA_TABLE})")).scalar()
    if full or not existing:
        lo = db.execute(sql_text(
            "SELECT MIN(prediction_date)::date FROM predictions "
            "WHERE direction IN ('bullish','bearish')"
        )).scalar()
    else:
        lo = today - timedelta(days=RETRY_LOOKBACK_DAYS)
    if lo is None or lo >= hi_cap:
        return {"inserted": 0, "batches": 0, "pruned": pruned, "ms": int((time.time() - t0) * 1000)}

    inserted = 0
    batches = 0
    cur = lo
    while cur < hi_cap:
        nxt = min(cur + timedelta(days=_BATCH_DAYS), hi_cap)
        res = db.execute(sql_text(_FILL_SQL), {"lo": cur, "hi": nxt})
        db.commit()
        inserted += max(res.rowcount or 0, 0)
        batches += 1
        cur = nxt

    ms = int((time.time() - t0) * 1000)
    print(f"[alpha_13w] inserted={inserted} pruned={pruned} batches={batches} range={lo}..{hi_cap} in {ms}ms", flush=True)
    return {"inserted": inserted, "batches": batches, "pruned": pruned, "ms": ms}


if __name__ == "__main__":
    import sys
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        print(refresh_alpha_13w(_db, full="--full" in sys.argv))
    finally:
        _db.close()
