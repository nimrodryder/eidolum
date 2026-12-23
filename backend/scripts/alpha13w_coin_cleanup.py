#!/usr/bin/env python3
"""Move coin calls out of prediction_alpha_13w (the board's 13-week measure).

price_bars holds no coin prices: under a coin's symbol it holds whatever trades
on a stock exchange with that symbol (BTC, ETH = Grayscale's mini trusts since
July 2024; SOL = Emeren; LTC = LTC Properties ...). refresh_alpha_13w skipped
only rows with sector 'Crypto', so coin calls stored without that sector were
measured on the stock-exchange instrument. The job now skips them by symbol
(same rule as the live evaluator); this script MOVES the rows already there
into prediction_alpha_13w_excluded (migration 0031), in one transaction, with
the reason and the approved plan's sha256. Nothing is deleted outright.

DRY RUN BY DEFAULT: read-only session, SELECT only, files out. ``--apply``
needs the owner's typed approval for this exact plan file (its sha256).
prediction_alpha_13w is a derived table (the job can rebuild it); the side
table and a backup file both hold every moved row, and ``--undo`` moves them
back exactly.

Usage, from backend/ (one heavy query at a time on the live database):
  DATABASE_URL=... python scripts/alpha13w_coin_cleanup.py --out ~/alpha-coins/run1
  DATABASE_URL=... python scripts/alpha13w_coin_cleanup.py --apply ~/alpha-coins/run1 --confirm <sha256>
  DATABASE_URL=... python scripts/alpha13w_coin_cleanup.py --undo ~/alpha-coins/run1/backup_<ts>.json.gz --confirm-undo
After an apply: the alpha board cache clears on API restart (or within 10 minutes).
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs.refresh_alpha_13w import coin_params  # noqa: E402
from services.alpha_rank import ALPHA_TABLE      # noqa: E402

EXCLUDED_TABLE = "prediction_alpha_13w_excluded"
REASON = "coin_priced_as_stock_exchange_instrument"
# Every column of prediction_alpha_13w (migration 0026), so a move and its undo are exact.
COLS = ["prediction_id", "forecaster_id", "alpha_13w", "stock_return", "spy_return", "entry_date", "window_close",
        "computed_at"]

ROWS_SQL = f"""
SELECT {', '.join('a.' + c for c in COLS)}, UPPER(p.ticker) AS ticker, COALESCE(p.sector, '') AS sector,
       COALESCE(p.source_type, '') AS source_type, COALESCE(p.verified_by, '') AS verified_by, p.direction,
       p.entry_price
FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
WHERE UPPER(p.ticker) = ANY(%(coins)s)
  AND NOT (UPPER(p.ticker) = ANY(%(collisions)s) AND COALESCE(p.verified_by, '') = ANY(%(equity_sources)s))
ORDER BY a.prediction_id
"""

BOARD_SQL = f"""
SELECT a.forecaster_id, COUNT(*), AVG(a.alpha_13w)
FROM {ALPHA_TABLE} a JOIN predictions p ON p.id = a.prediction_id
WHERE p.direction = 'bullish' AND a.forecaster_id = ANY(%(fids)s)
GROUP BY a.forecaster_id
"""


def connect(readonly: bool):
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL / DATABASE_PUBLIC_URL not set")
    # The 60 s cap is a connection option, so it holds after a rollback too
    # (a SET inside the transaction would be undone by the first rollback).
    conn = psycopg2.connect(url, options="-c statement_timeout=60s")
    conn.set_session(readonly=readonly, autocommit=False)
    return conn


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dry_run(out):
    os.makedirs(out, exist_ok=True)
    conn = connect(readonly=True)
    cur = conn.cursor()
    cur.execute(ROWS_SQL, coin_params())
    names = [d.name for d in cur.description]
    rows = [dict(zip(names, r)) for r in cur.fetchall()]
    fids = sorted({r["forecaster_id"] for r in rows})
    before = {}
    if fids:
        cur.execute(BOARD_SQL, {"fids": fids})
        before = {f: (n, float(m)) for f, n, m in cur.fetchall()}
    conn.rollback()
    conn.close()

    removed = defaultdict(list)
    for r in rows:
        if r["direction"] == "bullish":
            removed[r["forecaster_id"]].append(float(r["alpha_13w"]))
    people = []
    for f in fids:
        n0, m0 = before.get(f, (0, None))
        rem = removed.get(f, [])
        n1 = n0 - len(rem)
        m1 = ((m0 * n0 - sum(rem)) / n1) if (m0 is not None and n1 > 0) else None
        people.append({"forecaster_id": f, "up_calls_before": n0, "up_calls_after": n1,
                       "mean_before": None if m0 is None else round(m0, 2),
                       "mean_after": None if m1 is None else round(m1, 2),
                       "board_min_10_before": n0 >= 10, "board_min_10_after": n1 >= 10})
    # entry_price on the coin scale vs the stock-exchange bar: ratio tells which instrument was used
    def scale(r):
        ep = r.get("entry_price")
        return None if not ep else float(ep)
    c = Counter()
    for r in rows:
        c[f"{r['ticker']}|sector={r['sector'] or 'none'}|{r['source_type'] or r['verified_by']}"] += 1
    plan = {"made_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
            # numbers kept as their exact text (Decimal -> str) so an undo puts back the same value
            "rows": [{k: (v.isoformat() if isinstance(v, dt.date) else str(v) if hasattr(v, "as_tuple") else v)
                      for k, v in r.items() if k in COLS} for r in rows]}
    pp = os.path.join(out, "plan.json.gz")
    with gzip.open(pp, "wt") as fh:
        json.dump(plan, fh, default=str)
    summary = {"plan_sha256": sha256_file(pp), "rows_to_remove": len(rows), "forecasters": len(fids),
               "leave_the_10_call_board": sum(1 for p in people if p["board_min_10_before"] and not p["board_min_10_after"]),
               "by_ticker_sector_source": dict(c.most_common()), "people": people,
               "entry_price_examples": [{"id": r["prediction_id"], "ticker": r["ticker"], "entry_price": scale(r)}
                                        for r in rows[:20]]}
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    print(json.dumps({k: v for k, v in summary.items() if k != "people"}, indent=1, default=str))
    print(f"apply only after approval: --apply {out} --confirm {summary['plan_sha256']}")


def apply(run_dir, confirm):
    pp = os.path.join(run_dir, "plan.json.gz")
    sha = sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}); it is what the owner approved.")
    with gzip.open(pp, "rt") as fh:
        plan = json.load(fh)
    ids = [r["prediction_id"] for r in plan["rows"]]
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(run_dir, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:
        json.dump({"plan_sha256": sha, "written_utc": ts, "rows": plan["rows"]}, fh, default=str)
    conn = connect(readonly=False)
    cur = conn.cursor()
    cur.execute("SELECT to_regclass(%s)", (EXCLUDED_TABLE,))
    if cur.fetchone()[0] is None:
        conn.rollback()
        sys.exit(f"ABORT: {EXCLUDED_TABLE} missing; run migrations/0031_alpha_13w_excluded.sql first. Nothing written.")
    cur.execute(f"SELECT prediction_id, alpha_13w FROM {ALPHA_TABLE} WHERE prediction_id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: float(r[1]) for r in cur.fetchall()}
    drift = [r["prediction_id"] for r in plan["rows"]
             if r["prediction_id"] not in now or round(now[r["prediction_id"]], 4) != round(float(r["alpha_13w"]), 4)]
    if drift:
        conn.rollback()
        sys.exit(f"ABORT: {len(drift)} rows differ from the plan (first: {drift[:10]}). Nothing written.")
    cols = ", ".join(COLS)
    cur.execute(f"INSERT INTO {EXCLUDED_TABLE} ({cols}, reason, plan_sha256) "
                f"SELECT {cols}, %s, %s FROM {ALPHA_TABLE} WHERE prediction_id = ANY(%s)", (REASON, sha, ids))
    if cur.rowcount != len(ids):
        conn.rollback()
        sys.exit(f"ABORT: copied {cur.rowcount} to {EXCLUDED_TABLE}, planned {len(ids)}. Rolled back.")
    cur.execute(f"DELETE FROM {ALPHA_TABLE} WHERE prediction_id = ANY(%s)", (ids,))
    if cur.rowcount != len(ids):
        conn.rollback()
        sys.exit(f"ABORT: moved {cur.rowcount}, planned {len(ids)}. Rolled back.")
    conn.commit()
    print(f"moved {len(ids)} rows to {EXCLUDED_TABLE} (plan {sha[:12]}); backup {bp} (sha256 {sha256_file(bp)})")
    print(f"undo: python scripts/alpha13w_coin_cleanup.py --undo {bp} --confirm-undo")


def undo(backup, really):
    """Move the plan's rows back from the side table (the backup file is the
    fallback if the side table was lost)."""
    from psycopg2.extras import execute_values
    with gzip.open(backup, "rt") as fh:
        b = json.load(fh)
    ids = [r["prediction_id"] for r in b["rows"]]
    conn = connect(readonly=not really)
    cur = conn.cursor()
    cur.execute(f"SELECT COUNT(*) FROM {ALPHA_TABLE} WHERE prediction_id = ANY(%s)", (ids,))
    present = cur.fetchone()[0]
    cur.execute(f"SELECT COUNT(*) FROM {EXCLUDED_TABLE} WHERE prediction_id = ANY(%s) AND plan_sha256 = %s",
                (ids, b["plan_sha256"]))
    in_side = cur.fetchone()[0]
    if not really:
        print(f"dry run: {len(ids) - present} of {len(ids)} rows are missing; {in_side} are in {EXCLUDED_TABLE}. "
              "Add --confirm-undo.")
        return
    if present:
        conn.rollback()
        sys.exit(f"ABORT: {present} of the rows are already back. Nothing written.")
    cols = ", ".join(COLS)
    if in_side == len(ids):
        cur.execute(f"INSERT INTO {ALPHA_TABLE} ({cols}) SELECT {cols} FROM {EXCLUDED_TABLE} "
                    f"WHERE prediction_id = ANY(%s) AND plan_sha256 = %s", (ids, b["plan_sha256"]))
        cur.execute(f"DELETE FROM {EXCLUDED_TABLE} WHERE prediction_id = ANY(%s) AND plan_sha256 = %s",
                    (ids, b["plan_sha256"]))
        src = EXCLUDED_TABLE
    else:
        execute_values(cur, f"INSERT INTO {ALPHA_TABLE} ({cols}) VALUES %s",
                       [tuple(r[c] for c in COLS) for r in b["rows"]],
                       template="(%s, %s, %s::real, %s::real, %s::real, %s::date, %s::date, %s::timestamptz)")
        src = "the backup file"
    conn.commit()
    print(f"put back {len(ids)} rows from {src}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out")
    ap.add_argument("--apply", metavar="RUN_DIR")
    ap.add_argument("--confirm")
    ap.add_argument("--undo", metavar="BACKUP")
    ap.add_argument("--confirm-undo", action="store_true")
    a = ap.parse_args()
    if a.apply:
        apply(a.apply, a.confirm)
    elif a.undo:
        undo(a.undo, a.confirm_undo)
    elif a.out:
        dry_run(a.out)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
