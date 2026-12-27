"""Send listed calls back to the live scorer. plan | apply | after | undo.

Why (27 Dec 2026): read v9.1 (3e4c315b) and a PC files-only check found
scored calls whose stored score did not come from the close the scorer
itself uses (services.price_bars_check.scored_bar_day: the exit day, else the
nearest trading day, the earlier one on a tie). For example, XEL 151548 has a
Saturday 12 Dec exit. It was scored at 00:28Z, before Friday's bar was
stored, so it got an older close. The right close is in price_bars now.

The fix writes no score of its own. It sets outcome back to 'pending' and
clears the fields the scorer fills (actual_return, sp500_return, alpha,
evaluated_at, evaluation_summary), so the live scorer
(jobs/historical_evaluator) scores the call again on its next run with
today's table. The same route was used by the 17:50Z target/date write
(54 re-scored, all as estimated). Ticker, direction, target, dates, entry and
text are not written.

  plan  --ids FILE --out OUT       READ ONLY. For each id it records the fields
        above, the scorer's bar day, the close stored for that day (it must
        exist on that exact day, and it must not be a 'live' row) and the
        expected outcome under the live rule (services.verdict_rule.verdict, stored entry). An id is LEFT OUT, with
        its reason, when it is not scored, is an X call, is deferred, has no close for that
        day, is already right (same verdict and a stored return within 2
        points of the bar-day one), has a split listed after its call date (the stored entry's scale
        may differ), or would not be picked up by the scorer (ticker form,
        earnings event, evaluation date not yet due). OUT/plan.json and
        OUT/plan_summary.json (plan_sha256, planned, left, expected changes).
  apply --out OUT --confirm SHA --max-rows N --approved-by MSG_ID
        Locks the rows, refuses if any recorded field changed since the plan,
        writes a backup, then one transaction.
  after --out OUT                  READ ONLY. Compares each row now with its expected
        outcome (pending = not scored again yet).
  undo  BACKUP --confirm-undo --approved-by MSG_ID [--include-rescored]
        Puts back rows that are still pending with the fields apply cleared;
        with --include-rescored also rows the scorer has scored again.

A row the live scorer scores differently from the plan's expectation is not
changed by this script: "after" lists it (kind "other") for a hand check, and
undo --include-rescored can put its old score back.

Plan alone is a read: OUT/rows.csv lists EVERY id with its stored result, the
result at the scorer's bar day, and whether it is kept or why it is dropped.

The database address is read from DATABASE_URL and never printed; a
connection error prints only its type.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from services.price_bars_check import scored_bar_day  # noqa: E402
from services.verdict_rule import verdict  # noqa: E402

SCRIPT_VERSION = "rescore_reset_2026_12_27 v1"
SCORED = ("hit", "near", "miss")
FIELDS = ("outcome", "actual_return", "sp500_return", "alpha", "evaluated_at", "evaluation_summary")
CLEARED = ("actual_return", "sp500_return", "alpha", "evaluated_at", "evaluation_summary")
MIN_RETURN_GAP = 2.0        # points: a stored return this close to the bar-day one is already right
ROW_COLS = ["id", "ticker", "direction", "evaluation_date", "evaluated_at", "bar_day", "bar_close", "bar_source",
            "entry", "target", "stored_outcome", "stored_return", "bar_day_outcome", "bar_day_return", "kept",
            "reason"]
TICKER_OK = re.compile(r"^[A-Z]{1,5}$|^[A-Z]{1,3}\.[A-Z]$")   # same as the scorer's query


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def _j(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if v is None or isinstance(v, (str, int, bool)):
        return v
    return float(v)


def _connect(readonly):
    import psycopg2
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    try:
        conn = psycopg2.connect(url, connect_timeout=20)
    except Exception as e:  # never print the address
        sys.exit(f"connection failed: {type(e).__name__}")
    conn.autocommit = False
    if readonly:
        conn.set_session(readonly=True)
    return conn


def _day(v):
    return v.date() if isinstance(v, dt.datetime) else v


def _expected(row, close):
    """(outcome, stored-sign return) at ``close`` under the live rule, or None."""
    entry = row["entry_price"]
    if close is None or not entry or float(entry) <= 0 or row["direction"] not in ("bullish", "bearish", "neutral"):
        return None
    out, raw, _ = verdict(row["direction"], float(entry), float(close),
                          float(row["target_price"]) if row["target_price"] is not None else None,
                          row["window_days"])
    return out, (-raw if row["direction"] == "bearish" else raw)


def judge(row, close, close_source, split_after, now_cutoff):
    """(planned_dict, None) or (None, reason) for one row (pure)."""
    if row["outcome"] not in SCORED:
        return None, f"not scored ({row['outcome']})"
    if row["evaluation_deferred"]:
        return None, "deferred"
    if (row.get("source_type") or "").lower() == "x":
        return None, "X call (the scorer may skip X; left out)"
    if row["event_type"] == "earnings":
        return None, "earnings event (scorer skips it)"
    if not TICKER_OK.match(row["ticker"] or ""):
        return None, "ticker form the scorer skips"
    ed = row["evaluation_date"]
    if ed is None or ed >= now_cutoff:
        return None, "evaluation date not due for the scorer"
    if split_after:
        return None, f"split listed after the call ({split_after})"
    if close is None:
        return None, "no close stored on the scorer's bar day"
    if close_source == "live":
        return None, "the bar-day close is a 'live' row"
    e = _expected(row, close)
    if e is None:
        return None, "no entry price"
    out, ret = e
    stored = row.get("actual_return")
    if out == row["outcome"] and stored is not None and abs(float(stored) - ret) <= MIN_RETURN_GAP:
        return None, "already right (same verdict, return within 2 points of the bar-day close)"
    return {"expected_outcome": out, "expected_return": ret}, None


def plan(ids_file, out):
    from jobs.historical_evaluator import due_cutoff
    if os.path.exists(os.path.join(out, "plan.json")):
        sys.exit("OUT already holds a plan.json; use a new folder")
    os.makedirs(out, exist_ok=True)
    ids = sorted({int(x) for x in open(ids_file).read().split() if x.strip().isdigit()})
    if not ids:
        sys.exit("no ids")
    now_cutoff = due_cutoff(dt.datetime.utcnow())
    conn = _connect(readonly=True)
    cur = conn.cursor()
    cur.execute(f"""SELECT id, UPPER(ticker), direction, target_price, entry_price, prediction_date,
                           evaluation_date, window_days, COALESCE(evaluation_deferred, FALSE), event_type,
                           source_type, {', '.join(FIELDS)}
                      FROM predictions WHERE id = ANY(%s)""", (ids,))
    head = ["id", "ticker", "direction", "target_price", "entry_price", "prediction_date", "evaluation_date",
            "window_days", "evaluation_deferred", "event_type", "source_type"]
    rows = {r[0]: dict(zip(head + list(FIELDS), r)) for r in cur.fetchall()}
    planned, left, detail = [], [], []
    for i in ids:
        r = rows.get(i)
        if r is None:
            left.append({"id": i, "why": "not found"})
            detail.append({"id": i, "kept": False, "reason": "not found"})
            continue
        ed = _day(r["evaluation_date"])
        bar_day = scored_bar_day(ed) if ed else None
        close = src = None
        if bar_day:
            cur.execute("SELECT close, source FROM price_bars WHERE UPPER(ticker) = %s AND bar_date = %s",
                        (r["ticker"], bar_day))
            got = cur.fetchone()
            close, src = (got[0], got[1]) if got else (None, None)
        cur.execute("SELECT string_agg(date::text, ',') FROM fmp_splits WHERE UPPER(symbol) = %s AND date > %s",
                    (r["ticker"], _day(r["prediction_date"])))
        split_after = cur.fetchone()[0]
        p, why = judge(r, close, src, split_after, now_cutoff)
        e = _expected(r, close)
        detail.append({"id": i, "ticker": r["ticker"], "direction": r["direction"],
                       "evaluation_date": _j(ed), "evaluated_at": _j(r["evaluated_at"]),
                       "bar_day": str(bar_day) if bar_day else None,
                       "bar_close": float(close) if close is not None else None, "bar_source": src,
                       "entry": _j(r["entry_price"]), "target": _j(r["target_price"]),
                       "stored_outcome": r["outcome"], "stored_return": _j(r["actual_return"]),
                       "bar_day_outcome": e[0] if e else None, "bar_day_return": e[1] if e else None,
                       "kept": why is None, "reason": why or "kept"})
        if why:
            left.append({"id": i, "ticker": r["ticker"], "why": why})
            continue
        planned.append({"id": i, "ticker": r["ticker"], "bar_day": str(bar_day), "bar_close": float(close),
                        "before": {k: _j(r[k]) for k in FIELDS}, **p})
    conn.rollback()
    conn.close()
    with open(os.path.join(out, "plan.json"), "w") as fh:
        json.dump({"script": SCRIPT_VERSION, "ids": ids, "planned": planned, "left": left}, fh, indent=1)
    with open(os.path.join(out, "rows.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ROW_COLS, extrasaction="ignore")
        w.writeheader()
        for d in detail:
            w.writerow(d)
    changes = sum(1 for p in planned if p["expected_outcome"] != p["before"]["outcome"])
    res = {"planned": len(planned), "left": left, "expected_verdict_changes": changes,
           "plan_sha256": _sha(os.path.join(out, "plan.json"))}
    json.dump(res, open(os.path.join(out, "plan_summary.json"), "w"), indent=1)
    return res


def apply(out, confirm, max_rows, approved_by):
    p = os.path.join(out, "plan.json")
    if _sha(p) != confirm:
        sys.exit("plan sha does not match --confirm; stopping")
    planned = json.load(open(p))["planned"]
    if not planned or len(planned) > max_rows:
        sys.exit(f"{len(planned)} planned rows, --max-rows {max_rows}; stopping")
    ids = [x["id"] for x in planned]
    conn = _connect(readonly=False)
    cur = conn.cursor()
    cur.execute(f"SELECT id, {', '.join(FIELDS)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: {k: _j(v) for k, v in zip(FIELDS, r[1:])} for r in cur.fetchall()}
    drift = [x["id"] for x in planned if now.get(x["id"]) != x["before"]]
    if drift:
        conn.rollback()
        sys.exit(f"rows changed since the plan or missing: {drift}; nothing written")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(out, f"backup_{stamp}.json.gz")
    with gzip.open(backup, "wt") as fh:
        json.dump({"script": SCRIPT_VERSION, "plan_sha256": confirm, "approved_by": approved_by,
                   "rows": [{"id": x["id"], "before": x["before"]} for x in planned]}, fh)
    sets = "outcome = 'pending', " + ", ".join(f"{k} = NULL" for k in CLEARED)
    for i in ids:
        cur.execute(f"UPDATE predictions SET {sets} WHERE id = %s", (i,))
        if cur.rowcount != 1:
            conn.rollback()
            sys.exit(f"update of {i} touched {cur.rowcount} rows; nothing written")
    conn.commit()
    conn.close()
    res = {"written": len(ids), "backup": backup, "backup_sha256": _sha(backup), "at": stamp,
           "approved_by": approved_by}
    json.dump(res, open(os.path.join(out, f"apply_{stamp}.json"), "w"), indent=1)
    return res


def after(out):
    planned = json.load(open(os.path.join(out, "plan.json")))["planned"]
    conn = _connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SELECT id, outcome, actual_return FROM predictions WHERE id = ANY(%s)", ([x["id"] for x in planned],))
    now = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    conn.rollback()
    conn.close()
    rows, c = [], {"as_expected": 0, "other": 0, "pending": 0}
    for x in planned:
        o, ret = now.get(x["id"], (None, None))
        k = "pending" if o in (None, "", "pending") else ("as_expected" if o == x["expected_outcome"] else "other")
        c[k] += 1
        rows.append({"id": x["id"], "ticker": x["ticker"], "before": x["before"]["outcome"],
                     "expected": x["expected_outcome"], "now": o, "return_now": _j(ret), "kind": k})
    res = {"counts": c, "rows": rows}
    json.dump(res, open(os.path.join(out, "after.json"), "w"), indent=1)
    return res


def undo(backup, approved_by, include_rescored=False):
    data = json.load(gzip.open(backup, "rt"))
    conn = _connect(readonly=False)
    cur = conn.cursor()
    ids = [r["id"] for r in data["rows"]]
    cur.execute(f"SELECT id, {', '.join(FIELDS)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: dict(zip(FIELDS, r[1:])) for r in cur.fetchall()}
    restored, skipped = 0, []
    for r in data["rows"]:
        n = now.get(r["id"])
        still_pending = n and n["outcome"] == "pending" and all(n[k] is None for k in CLEARED)
        if not n or not (still_pending or include_rescored):
            skipped.append(r["id"])          # scored again (or changed) since: left as it is
            continue
        b = r["before"]
        cur.execute(f"UPDATE predictions SET {', '.join(f'{k} = %s' for k in FIELDS)} WHERE id = %s",
                    tuple(b[k] for k in FIELDS) + (r["id"],))
        restored += 1
    conn.commit()
    conn.close()
    return {"restored": restored, "skipped_scored_or_changed_since": skipped, "approved_by": approved_by}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--ids", required=True)
    p.add_argument("--out", required=True)
    a = sub.add_parser("apply")
    a.add_argument("--out", required=True)
    a.add_argument("--confirm", required=True)
    a.add_argument("--max-rows", type=int, required=True)
    a.add_argument("--approved-by", required=True)
    f = sub.add_parser("after")
    f.add_argument("--out", required=True)
    u = sub.add_parser("undo")
    u.add_argument("backup")
    u.add_argument("--confirm-undo", action="store_true", required=True)
    u.add_argument("--approved-by", required=True)
    u.add_argument("--include-rescored", action="store_true",
                   help="also put back rows the live scorer has already scored again")
    args = ap.parse_args()
    x = os.path.expanduser
    if args.cmd == "plan":
        r = plan(x(args.ids), x(args.out))
    elif args.cmd == "apply":
        r = apply(x(args.out), args.confirm, args.max_rows, args.approved_by)
    elif args.cmd == "after":
        r = after(x(args.out))
    else:
        r = undo(x(args.backup), args.approved_by, args.include_rescored)
    print(json.dumps(r, indent=1, default=str))


if __name__ == "__main__":
    main()
