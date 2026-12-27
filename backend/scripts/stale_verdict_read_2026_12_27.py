#!/usr/bin/env python3
"""Why do some shown calls carry a verdict their own return contradicts? (12-27)

READ ONLY. Found by the 27 Dec "how much shown data is still wrong" sample:
TSLA 785514 bullish, return -7.4%, shown HIT; CPB 785496 bearish, price +9.9%,
shown HIT; APT 633984 bearish, its return reaches the target, shown NEAR.

The outcome is stored when the call is scored, while the return a visitor sees
is recomputed from today's price_bars on every request
(services.return_display). A later change of bars, entry, dates or direction
can therefore leave the two disagreeing without anything scoring the row again.

Part A, for the named ids: every stored scoring field, the evaluation_summary
the scorer wrote (it carries the prices it used), and the stored closes of the
ticker around the call date and the exit date.
Part B, over all shown scored rows: rows whose stored outcome contradicts the
sign of their stored return (hit with return below -0.5%; a no-target miss with
return above +0.5%), by source, with up to 25 ids each.

Usage (from backend/):
  railway run --service Postgres -- bash -c 'export DATABASE_URL="$DATABASE_PUBLIC_URL"; exec python3 \\
      scripts/stale_verdict_read_2026_12_27.py read --ids 785514,785496,633984 --out OUT [--max-minutes 15]'
The address is taken from DATABASE_URL in the environment only, never printed.
Every statement runs inside a READ ONLY transaction.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SCRIPT_VERSION = "stale_verdict_read_2026_12_27 v1"
FIELDS = ("id", "ticker", "direction", "outcome", "entry_price", "target_price", "prediction_date",
          "evaluation_date", "evaluated_at", "window_days", "actual_return", "alpha", "source_type",
          "evaluation_deferred", "evaluation_deferred_reason", "created_at", "evaluation_summary")
SAMPLE = 25


def _j(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if hasattr(v, "is_finite"):
        return float(v)
    return v


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _connect(max_minutes):
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True, autocommit=False)
    cur = conn.cursor()
    cur.execute("SET statement_timeout = %s", (int(max_minutes * 60 * 1000 / 3),))
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0] != "on":
        sys.exit("session is not read-only; stopping")
    return conn, cur


def _shown_sql():
    try:
        from routers._prediction_filters import hedged_filter_sql
        vis = "TRUE" + hedged_filter_sql("p", include_alt_sources=True)
    except Exception as e:                       # pragma: no cover - reported, not hidden
        print(f"visibility filter not loaded ({e}); counting all rows", file=sys.stderr)
        vis = "TRUE"
    return vis


def part_a(cur, ids):
    cur.execute(f"SELECT {', '.join(FIELDS)} FROM predictions WHERE id = ANY(%s) ORDER BY id", (ids,))
    rows = [{k: _j(v) for k, v in zip(FIELDS, r)} for r in cur.fetchall()]
    for r in rows:
        bars = {}
        for label, day in (("call", r["prediction_date"]), ("exit", r["evaluation_date"])):
            if not day:
                bars[label] = []
                continue
            cur.execute("SELECT bar_date, close FROM price_bars WHERE UPPER(ticker) = UPPER(%s) "
                        "AND bar_date BETWEEN %s::date - 5 AND %s::date + 5 ORDER BY bar_date",
                        (r["ticker"], day, day))
            bars[label] = [[_j(a), _j(b)] for a, b in cur.fetchall()]
        r["closes"] = bars
    missing = sorted(set(ids) - {r["id"] for r in rows})
    return rows, missing


def part_b(cur):
    vis = _shown_sql()
    cur.execute(f"""
        SELECT p.id, COALESCE(p.source_type, '?'), p.outcome, p.direction, p.actual_return, p.target_price
        FROM predictions p
        WHERE p.outcome IN ('hit', 'miss') AND p.actual_return IS NOT NULL
          AND COALESCE(p.evaluation_deferred, FALSE) = FALSE AND ({vis})
          AND ((p.outcome = 'hit' AND p.actual_return < -0.5)
               OR (p.outcome = 'miss' AND p.target_price IS NULL AND p.actual_return > 0.5
                   AND p.direction IN ('bullish', 'bearish')))
        ORDER BY p.id""")
    by, sample = {}, {}
    for rid, src, outc, d, ret, tgt in cur.fetchall():
        key = f"{src}|{outc}"
        by[key] = by.get(key, 0) + 1
        sample.setdefault(key, [])
        if len(sample[key]) < SAMPLE:
            sample[key].append([rid, d, float(ret), _j(tgt)])
    cur.execute(f"SELECT COALESCE(p.source_type, '?'), COUNT(*) FROM predictions p "
                f"WHERE p.outcome IN ('hit', 'near', 'miss') AND ({vis}) GROUP BY 1")
    scored = {s: n for s, n in cur.fetchall()}
    return {"contradicting": by, "scored_shown_by_source": scored, "samples": sample}


def read(ids, out, max_minutes):
    os.makedirs(out, exist_ok=True)
    started = dt.datetime.utcnow()
    conn, cur = _connect(max_minutes)
    try:
        rows, missing = part_a(cur, ids)
        with open(os.path.join(out, "part_a.json"), "w") as fh:
            json.dump({"script": SCRIPT_VERSION, "rows": rows, "missing": missing}, fh, indent=1)
        b = part_b(cur)
        with open(os.path.join(out, "part_b.json"), "w") as fh:
            json.dump({"script": SCRIPT_VERSION, **b}, fh, indent=1)
        with open(os.path.join(out, "part_b_counts.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["source|outcome", "contradicting"])
            for k, n in sorted(b["contradicting"].items()):
                w.writerow([k, n])
    finally:
        conn.rollback()
        conn.close()
    res = {"script": SCRIPT_VERSION, "started": started.isoformat() + "Z",
           "seconds": round((dt.datetime.utcnow() - started).total_seconds(), 1),
           "part_a_rows": len(rows), "missing": missing, "contradicting": b["contradicting"],
           "files": {f: _sha(os.path.join(out, f)) for f in ("part_a.json", "part_b.json", "part_b_counts.csv")}}
    json.dump(res, open(os.path.join(out, "result.json"), "w"), indent=1)
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("read")
    r.add_argument("--ids", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--max-minutes", type=float, default=15)
    a = ap.parse_args()
    ids = [int(x) for x in a.ids.split(",") if x.strip()]
    if not ids or len(ids) > 50:
        sys.exit("give 1 to 50 ids")
    print(json.dumps(read(ids, os.path.expanduser(a.out), a.max_minutes), indent=1))


if __name__ == "__main__":
    main()
