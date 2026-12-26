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

Splits (2026-12-26): a lasting, split-sized jump in price_bars between the
entry and exit bars is taken out when the split table lists it, and a call
whose window holds an unlisted one gets no row (services/alpha13w_splits).
The job therefore selects the candidate rows, applies that rule in Python and
inserts what is left. _FILL_SQL (the old one-statement fill, no split rule) is
kept only for scripts that still import it.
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


def _candidates_sql(ids: bool = False) -> str:
    """_FILL_SQL's candidate rows, before the bounds check, with the bar dates
    and closes the split rule needs. ids=True narrows to :ids."""
    head, body = _FILL_SQL.split("FROM (\n", 1)
    body = "FROM (\n" + body
    body = body.replace(
        "WHERE e.close > 0 AND se.close > 0\n  AND ABS(x.close / e.close - 1) <= "
        f"{ALPHA_MAX_ABS_STOCK_RETURN}\nON CONFLICT (prediction_id) DO NOTHING\n",
        "WHERE e.close > 0 AND se.close > 0\n")
    assert "ON CONFLICT" not in body, "refresh_alpha_13w._FILL_SQL changed; update _candidates_sql"
    if ids:
        anchor = "AND p.prediction_date >= :lo"
        assert body.count(anchor) == 1
        body = body.replace(anchor, "AND p.id = ANY(:ids)\n      " + anchor)
    return ("SELECT c.id, c.forecaster_id, c.tk, c.sgn, e.bar_date, e.close, "
            "x.bar_date, x.close, se.close, sx.close\n" + body)


_INSERT_SQL = f"""
INSERT INTO {ALPHA_TABLE}
    (prediction_id, forecaster_id, alpha_13w, stock_return, spy_return, entry_date, window_close)
VALUES (:pid, :fid, :alpha, :stock, :spy, :entry, :wclose)
ON CONFLICT (prediction_id) DO NOTHING
"""


def candidate_rows(db, lo, hi, ids=None) -> tuple[list, dict]:
    """Rows the job would insert for calls dated [lo, hi) (optionally only
    :ids), with the split rule applied. Returns (rows as dicts, counts)."""
    from services import return_display as rd
    from services.alpha13w_splits import adjust_exit, values
    params = {"lo": lo, "hi": hi}
    if ids is not None:
        params["ids"] = list(ids)
    raw = db.execute(sql_text(_candidates_sql(ids is not None)), params).fetchall()
    tks = sorted({r[2] for r in raw})
    jumps = rd._split_jumps(db, tks) if tks else {}
    with_jumps = [t for t in tks if jumps.get(t)]
    listed = rd._listed_splits(db, with_jumps) if with_jumps else {}
    out, counts = [], {"candidates": len(raw), "split_listed": 0, "split_unlisted": 0,
                       "out_of_bounds": 0}
    for pid, fid, tk, sgn, e_d, e_c, x_d, x_c, se_c, sx_c in raw:
        x_adj, status = adjust_exit(e_d, x_d, x_c, jumps.get(tk), listed.get(tk))
        if status == "unlisted":
            counts["split_unlisted"] += 1
            continue
        v = values(sgn, e_c, x_adj, se_c, sx_c)
        if v is None:
            counts["out_of_bounds"] += 1
            continue
        counts["split_listed"] += int(status == "listed")
        out.append({"pid": pid, "fid": fid, "alpha": v[0], "stock": v[1], "spy": v[2],
                    "entry": e_d, "wclose": e_d + timedelta(days=ALPHA_HORIZON_DAYS),
                    "split": status})
    return out, counts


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
    skipped_split = 0
    batches = 0
    cur = lo
    while cur < hi_cap:
        nxt = min(cur + timedelta(days=_BATCH_DAYS), hi_cap)
        rows, counts = candidate_rows(db, cur, nxt)
        for i in range(0, len(rows), 1000):
            chunk = [{k: r[k] for k in ("pid", "fid", "alpha", "stock", "spy", "entry", "wclose")}
                     for r in rows[i:i + 1000]]
            res = db.execute(sql_text(_INSERT_SQL), chunk)
            inserted += max(res.rowcount or 0, 0)
        db.commit()
        skipped_split += counts["split_unlisted"]
        batches += 1
        cur = nxt

    ms = int((time.time() - t0) * 1000)
    print(f"[alpha_13w] inserted={inserted} pruned={pruned} skipped_unlisted_split={skipped_split} "
          f"batches={batches} range={lo}..{hi_cap} in {ms}ms", flush=True)
    return {"inserted": inserted, "batches": batches, "pruned": pruned,
            "skipped_unlisted_split": skipped_split, "ms": ms}


if __name__ == "__main__":
    import sys
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        print(refresh_alpha_13w(_db, full="--full" in sys.argv))
    finally:
        _db.close()
