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
Coin calls are skipped. price_bars holds no coin prices: under a coin's
symbol it holds whatever trades on a stock exchange with that symbol (BTC and
ETH = Grayscale's mini trusts since July 2024, SOL = Emeren, LTC = LTC
Properties, ...). Until 2026-12 only rows with sector 'Crypto' were skipped,
so a coin call stored without that sector was priced off the stock-exchange
instrument. Now a row is skipped when its symbol is on the coin list
(crypto_prices.CRYPTO_TICKERS), unless it is a collision symbol from an
equity source (analyst feed or stock-trade filing) or carries a stock sector
(then it really is the stock: LTC Properties, an Emeren insider trade, a
Sandstorm Gold call tagged Basic Materials). Same rule as
crypto_prices.is_crypto_for_source / equity_route_for_row.
"""
from __future__ import annotations

import time
from datetime import date, timedelta

from sqlalchemy import text as sql_text

from services.alpha_rank import (
    ALPHA_HORIZON_DAYS, ALPHA_MAX_ABS_STOCK_RETURN, ALPHA_TABLE,
)

RETRY_LOOKBACK_DAYS = 3 * 365
_BATCH_DAYS = 92

# A coin call (crypto_prices.CRYPTO_TICKERS) is skipped by its SYMBOL. A
# collision symbol (SAND = Sandstorm Gold, LTC = LTC Properties ...) is the
# stock when the row comes from an equity source (analyst feed or insider /
# congress filing, crypto_prices.EQUITY_SOURCES) OR carries a stock sector (set
# and not 'Crypto'): production 2026-12-23 had 6 YouTube SAND calls with sector
# Basic Materials and entries on the Sandstorm scale. Bind with coin_params().
# Shared with jobs/investor_picks_job.py and scripts/coin_series_readonly_checks.py.
COIN_SKIP_SQL = (
    "NOT (UPPER(p.ticker) = ANY(:coins) "
    "AND NOT (UPPER(p.ticker) = ANY(:collisions) "
    "AND (COALESCE(p.verified_by, '') = ANY(:equity_sources) "
    "OR COALESCE(p.sector, '') NOT IN ('', 'Crypto'))))"
)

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
      AND {COIN_SKIP_SQL}
      AND p.prediction_date >= :lo
      AND p.prediction_date <  :hi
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


def coin_params() -> dict:
    """The coin rule's lists, from the one place the evaluator reads them."""
    from crypto_prices import COLLISION_SYMBOLS, CRYPTO_TICKERS, EQUITY_SOURCES
    return {"coins": sorted(CRYPTO_TICKERS), "collisions": sorted(COLLISION_SYMBOLS),
            "equity_sources": sorted(EQUITY_SOURCES)}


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
        return {"inserted": 0, "batches": 0, "ms": int((time.time() - t0) * 1000)}

    inserted = 0
    batches = 0
    cur = lo
    while cur < hi_cap:
        nxt = min(cur + timedelta(days=_BATCH_DAYS), hi_cap)
        res = db.execute(sql_text(_FILL_SQL), {"lo": cur, "hi": nxt, **coin_params()})
        db.commit()
        inserted += max(res.rowcount or 0, 0)
        batches += 1
        cur = nxt

    ms = int((time.time() - t0) * 1000)
    print(f"[alpha_13w] inserted={inserted} batches={batches} range={lo}..{hi_cap} in {ms}ms", flush=True)
    return {"inserted": inserted, "batches": batches, "ms": ms}


if __name__ == "__main__":
    import sys
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        print(refresh_alpha_13w(_db, full="--full" in sys.argv))
    finally:
        _db.close()
