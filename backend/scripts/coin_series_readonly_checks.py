"""Read-only counts for the coin price-series question (2026-12-23).

price_bars has no coin prices: under BTC it holds Grayscale's Bitcoin Mini
Trust, under SOL the stock Emeren, and so on. These three queries count how
many coin calls exist and whether their stored entry price is on the coin's
scale, how many sit in prediction_alpha_13w, and show the four calls named in
the progress-to-target test.

READ-ONLY: the session is set read-only, every query is capped at 60 seconds,
queries run ONE AT A TIME, and the transaction is rolled back at the end.

  DATABASE_URL=... python scripts/coin_series_readonly_checks.py [--out FILE.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs.refresh_alpha_13w import COIN_SKIP_SQL, coin_params  # noqa: E402
from services.alpha_rank import ALPHA_TABLE      # noqa: E402

# The fill's own rule (jobs.refresh_alpha_13w.COIN_SKIP_SQL), turned round and
# in psycopg2 placeholder style, so the counts are exactly the rows it skips.
COIN_CALL = "NOT (" + COIN_SKIP_SQL.replace(":coins", "%(coins)s").replace(
    ":collisions", "%(collisions)s").replace(":equity_sources", "%(equity_sources)s") + ")"

QUERIES = {
    # entry_price / bar close near 1 = priced as the stock-exchange instrument (wrong);
    # far above 1 = priced as the coin (right).
    "q1_coin_calls_by_symbol_sector_source": f"""
WITH c AS (
  SELECT p.id, UPPER(p.ticker) AS tk, COALESCE(p.sector, '') = 'Crypto' AS crypto_sector,
         COALESCE(p.source_type, '') AS src, p.outcome, p.entry_price, p.prediction_date::date AS d
  FROM predictions p WHERE {COIN_CALL})
SELECT c.tk, c.crypto_sector, c.src, COUNT(*) AS calls,
       COUNT(*) FILTER (WHERE c.outcome IN ('hit','near','miss','correct','incorrect')) AS scored,
       COUNT(b.close) AS with_bar_on_call_day,
       COUNT(*) FILTER (WHERE b.close > 0 AND c.entry_price / b.close BETWEEN 0.5 AND 2) AS entry_on_stock_scale
FROM c LEFT JOIN price_bars b ON b.ticker = c.tk AND b.bar_date = c.d
GROUP BY 1, 2, 3 ORDER BY calls DESC""",
    "q2_coin_rows_in_alpha_13w": f"""
SELECT UPPER(p.ticker) AS tk, COALESCE(p.sector, '') AS sector, COALESCE(p.source_type, '') AS src,
       COUNT(*) AS rows, COUNT(DISTINCT a.forecaster_id) AS people, ROUND(AVG(a.alpha_13w)::numeric, 2) AS avg_alpha
FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
WHERE {COIN_CALL}
GROUP BY 1, 2, 3 ORDER BY rows DESC""",
    # The four calls named in /mnt/project-files/scoring/progress-to-target/REPORT.md.
    "q3_named_calls": """
SELECT p.id, p.ticker, p.direction, p.prediction_date::date AS d, p.entry_price, p.target_price,
       p.actual_return, p.outcome,
       (SELECT b.close FROM price_bars b WHERE b.ticker = UPPER(p.ticker) AND b.bar_date <= p.prediction_date::date
         ORDER BY b.bar_date DESC LIMIT 1) AS bar_close_same_symbol
FROM predictions p WHERE p.id IN (630005, 630089, 630382, 612569) ORDER BY p.id""",
}


def connect():
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL / DATABASE_PUBLIC_URL not set")
    # The 60 s cap is a connection option, so it holds after a rollback too
    # (a SET inside the transaction would be undone by the first rollback).
    conn = psycopg2.connect(url, options="-c statement_timeout=60s")
    conn.set_session(readonly=True, autocommit=False)
    return conn


def _save(out, path):
    if path:
        with open(os.path.expanduser(path), "w") as fh:
            json.dump(out, fh, indent=1, default=str)


def run(conn, out_path=None) -> dict:
    """Run the queries one at a time. The JSON file is rewritten after every
    query, and a failed query is recorded and rolled back so the next one
    still runs (a read-only session: nothing to undo)."""
    out, params = {}, coin_params()
    cur = conn.cursor()
    try:
        for name, sql in QUERIES.items():          # one at a time, never in parallel
            t = time.time()
            try:
                cur.execute(sql, params)
            except Exception as e:                 # noqa: BLE001 - report and go on
                conn.rollback()
                out[name] = {"seconds": round(time.time() - t, 1), "error": str(e).strip()}
                print(f"\n== {name} FAILED: {out[name]['error']}")
                _save(out, out_path)
                continue
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            out[name] = {"seconds": round(time.time() - t, 1), "rows": rows}
            print(f"\n== {name} ({len(rows)} rows, {out[name]['seconds']} s)")
            print(" | ".join(cols))
            for r in rows:
                print(" | ".join("" if v is None else str(v) for v in r.values()))
            _save(out, out_path)
    finally:
        conn.rollback()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", help="also write the results to this JSON file (rewritten after each query)")
    a = ap.parse_args(argv)
    conn = connect()
    try:
        res = run(conn, a.out)
    finally:
        conn.close()
    if a.out:
        print(f"\nwritten: {a.out}")
    if any("error" in v for v in res.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
