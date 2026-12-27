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
(54 re-scored, all as estimated). This script writes only those six fields.

The scorer, when it scores the call again, also writes entry_price (it
replaces an entry more than 2% from the call day's close, "Bug 8") and
direction (an explicit direction is kept). So the plan keeps only calls where
the scorer would keep both as stored, the backup holds both, "after" checks
both, and undo puts both back.

  plan  --ids FILE --out OUT [--max-minutes M]   READ ONLY (each statement limited
        to 60 s, the whole plan to M minutes, default 30; a plan stopped early
        is written with "partial": true and apply refuses it). For each id it records the fields
        above, the scorer's bar day, the close stored for that day (it must
        exist on that exact day, and it must not be a 'live' row) and the
        expected outcome and return under the live rule (services.verdict_rule.verdict
        with the stored entry, return capped by services.eval_caps.bounded_return
        as the scorer does). An id is LEFT OUT, with its reason, when it:
          is not found or not scored (hit/near/miss); is deferred; is an X call;
          is an earnings event; is a sector call, a position disclosure or any
          category other than a plain ticker call (the scorer uses other rules);
          is a crypto ticker (priced from another source); has a ticker form
          the scorer skips; is not due for the scorer; has a split in
          fmp_splits dated after its call (splits missing from that table are
          not seen); has no close stored on the scorer's exit bar day, or that
          close is a 'live' row; has no close stored on the call's bar day, or
          its stored entry is more than 2% from it (the scorer would replace
          the entry); has a bar stored on its exit or call date when that date
          is not a trading day (the scorer takes an exact date match first); has no entry above 0 or a direction other than bullish,
          bearish or neutral; would get a different direction from the scorer;
          or is already right (same verdict and a stored return within 2
          points of the expected one; a call with no stored return is kept).
        OUT/plan.json and OUT/plan_summary.json (plan_sha256, planned, left,
        expected changes).
  apply --out OUT --confirm SHA --max-rows N --approved-by MSG_ID
        Writes nothing if the plan sha differs, the plan is over N rows, or any
        of the eight recorded fields (the six above + entry_price, direction)
        changed on any row since the plan. Otherwise locks the rows, writes a
        backup of all eight, then one transaction.
  after --out OUT                  READ ONLY. Compares each row now with the plan:
        outcome, return (within 0.5 points), entry_price and direction.
        Kinds: as_expected, other (lists what differs, incl. no_data), pending.
  undo  BACKUP --confirm-undo --approved-by MSG_ID [--ids ID,ID] [--include-rescored]
        Puts back all eight fields on rows that are still pending with the
        fields apply cleared. --ids limits it to those ids. --include-rescored
        (only together with --ids) also puts back rows the scorer, or the daily
        sweep for calls 7+ days overdue, has scored again (or set to no_data),
        overwriting what is there now. Neither apply nor undo refreshes the
        forecasters' stored totals: the scorer does that when it scores; after
        an undo they wait for the server's regular refresh.

The scorer can also give no_data, or leave a row pending; for calls 7 or more
days overdue the daily sweep (jobs/evaluator.sweep_stuck_predictions) may
score it instead. A row scored differently from the plan's expectation is not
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

SCRIPT_VERSION = "rescore_reset_2026_12_27 v3"
SCORED = ("hit", "near", "miss")
FIELDS = ("outcome", "actual_return", "sp500_return", "alpha", "evaluated_at", "evaluation_summary")
CLEARED = ("actual_return", "sp500_return", "alpha", "evaluated_at", "evaluation_summary")
# the scorer also writes these two when it scores again: recorded, backed up, checked, restored
SCORER_ALSO = ("entry_price", "direction")
WATCHED = FIELDS + SCORER_ALSO
ENTRY_RELOCK = 0.02          # the scorer's Bug-8 rule: entry replaced when >2% from the call day's close
AFTER_RETURN_GAP = 0.5       # points: "after" calls a return as expected within this
MIN_RETURN_GAP = 2.0        # points: a stored return this close to the bar-day one is already right
ROW_COLS = ["id", "ticker", "direction", "prediction_type", "prediction_category", "evaluation_date",
            "evaluated_at", "bar_day", "bar_close", "bar_source", "call_bar_day", "call_bar_close",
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
    from services.eval_caps import bounded_return
    out, raw, _ = verdict(row["direction"], float(entry), float(close),
                          float(row["target_price"]) if row["target_price"] is not None else None,
                          row["window_days"])
    ret = -raw if row["direction"] == "bearish" else raw
    return out, bounded_return(ret, row["window_days"])


def _is_crypto(ticker):
    from crypto_prices import is_crypto
    return is_crypto(ticker or "")


def _scorer_direction(row):
    from services.direction_classifier import classify
    from services.target_sanity import sanity_check_target
    entry = float(row["entry_price"])
    target = float(row["target_price"]) if row["target_price"] is not None else None
    target = sanity_check_target(entry, target, row["window_days"], direction=row["direction"])
    return classify(row["direction"], entry_price=entry, target_price=target) or "bullish"


def judge(row, close, close_source, split_after, now_cutoff, call_close=None, odd_day_bar=None):
    """(planned_dict, None) or (None, reason) for one row (pure apart from the rule imports)."""
    if row["outcome"] not in SCORED:
        return None, f"not scored ({row['outcome']})"
    if row["evaluation_deferred"]:
        return None, "deferred"
    if (row.get("source_type") or "").lower() == "x":
        return None, "X call (the scorer may skip X; left out)"
    if row["event_type"] == "earnings":
        return None, "earnings event (scorer skips it)"
    ptype = row.get("prediction_type") or "price_target"
    pcat = row.get("prediction_category") or "ticker_call"
    if ptype in ("sector_call", "position_disclosure") or pcat != "ticker_call":
        return None, f"not a plain ticker call ({ptype}/{pcat}; the scorer uses other rules)"
    if _is_crypto(row["ticker"]):
        return None, "crypto ticker (the scorer prices it from another source)"
    if not TICKER_OK.match(row["ticker"] or ""):
        return None, "ticker form the scorer skips"
    ed = row["evaluation_date"]
    if ed is None or ed >= now_cutoff:
        return None, "evaluation date not due for the scorer"
    if split_after:
        return None, f"split listed after the call ({split_after})"
    if odd_day_bar:
        return None, f"a bar is stored on a non-trading {odd_day_bar} date (the scorer would take it)"
    if close is None:
        return None, "no close stored on the scorer's bar day"
    if close_source == "live":
        return None, "the bar-day close is a 'live' row"
    entry = row["entry_price"]
    if not entry or float(entry) <= 0 or row["direction"] not in ("bullish", "bearish", "neutral"):
        return None, "no entry above 0, or direction not bullish/bearish/neutral"
    if call_close is None or float(call_close) <= 0:
        return None, "no close stored on the call's bar day (the scorer's entry check can't be repeated)"
    if abs(float(entry) - float(call_close)) / float(call_close) > ENTRY_RELOCK:
        return None, "stored entry more than 2% from the call day's close (the scorer would replace the entry)"
    if _scorer_direction(row) != row["direction"]:
        return None, "the scorer would change the direction"
    out, ret = _expected(row, close)
    stored = row.get("actual_return")
    if out == row["outcome"] and stored is not None and abs(float(stored) - ret) <= MIN_RETURN_GAP:
        return None, "already right (same verdict, return within 2 points of the expected one)"
    return {"expected_outcome": out, "expected_return": ret}, None


def _bar(cur, ticker, day, no_live=False):
    q = "SELECT close, source FROM price_bars WHERE ticker = %s AND bar_date = %s"
    if no_live:
        q += " AND COALESCE(source, '') <> 'live'"
    cur.execute(q, (ticker, day))
    got = cur.fetchone()
    return (got[0], got[1]) if got else (None, None)


def plan(ids_file, out, max_minutes=30):
    import time
    from jobs.historical_evaluator import due_cutoff
    deadline = time.monotonic() + max_minutes * 60
    if os.path.exists(os.path.join(out, "plan.json")):
        sys.exit("OUT already holds a plan.json; use a new folder")
    os.makedirs(out, exist_ok=True)
    ids = sorted({int(x) for x in open(ids_file).read().split() if x.strip().isdigit()})
    if not ids:
        sys.exit("no ids")
    now_cutoff = due_cutoff(dt.datetime.utcnow())
    conn = _connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SET statement_timeout = 60000")
    cur.execute(f"""SELECT id, UPPER(ticker), direction, target_price, entry_price, prediction_date,
                           evaluation_date, window_days, COALESCE(evaluation_deferred, FALSE), event_type,
                           source_type, prediction_type, prediction_category, {', '.join(FIELDS)}
                      FROM predictions WHERE id = ANY(%s)""", (ids,))
    head = ["id", "ticker", "direction", "target_price", "entry_price", "prediction_date", "evaluation_date",
            "window_days", "evaluation_deferred", "event_type", "source_type", "prediction_type",
            "prediction_category"]
    rows = {r[0]: dict(zip(head + list(FIELDS), r)) for r in cur.fetchall()}
    planned, left, detail = [], [], []
    partial = None
    for i in ids:
        if time.monotonic() > deadline:
            partial = f"time limit {max_minutes} min reached before id {i}"
            break
        try:
            item = _plan_one(cur, i, rows.get(i), now_cutoff)
        except Exception as e:      # statement timeout or similar: stop, keep what was read
            partial = f"stopped at id {i}: {type(e).__name__}"
            break
        d, why, pl = item
        detail.append(d)
        if why:
            left.append({"id": i, "ticker": d.get("ticker"), "why": why})
        else:
            planned.append(pl)
    conn.rollback()
    conn.close()
    return _write_plan(out, ids, planned, left, detail, partial)


def _plan_one(cur, i, r, now_cutoff):
    """(rows.csv dict, reason or None, planned dict or None) for one id."""
    if r is None:
        return {"id": i, "kept": False, "reason": "not found"}, "not found", None
    ed = _day(r["evaluation_date"])
    bar_day = scored_bar_day(ed) if ed else None
    close = src = None
    odd = None
    if bar_day:
        close, src = _bar(cur, r["ticker"], bar_day)
        if ed != bar_day and _bar(cur, r["ticker"], ed)[0] is not None:
            odd = "exit"
    cur.execute("SELECT string_agg(date::text, ',') FROM fmp_splits WHERE UPPER(symbol) = %s AND date > %s",
                (r["ticker"], _day(r["prediction_date"])))
    split_after = cur.fetchone()[0]
    pd_ = _day(r["prediction_date"])
    call_day = scored_bar_day(pd_) if pd_ else None
    call_close = None
    if call_day:
        call_close = _bar(cur, r["ticker"], call_day, no_live=True)[0]
        if not odd and pd_ != call_day and _bar(cur, r["ticker"], pd_)[0] is not None:
            odd = "call"
    p, why = judge(r, close, src, split_after, now_cutoff, call_close, odd)
    try:
        e = _expected(r, close)
    except Exception:
        e = None
    d = {"id": i, "ticker": r["ticker"], "direction": r["direction"],
         "prediction_type": r["prediction_type"], "prediction_category": r["prediction_category"],
         "evaluation_date": _j(ed), "evaluated_at": _j(r["evaluated_at"]),
         "bar_day": str(bar_day) if bar_day else None,
         "bar_close": float(close) if close is not None else None, "bar_source": src,
         "call_bar_day": str(call_day) if call_day else None,
         "call_bar_close": float(call_close) if call_close is not None else None,
         "entry": _j(r["entry_price"]), "target": _j(r["target_price"]),
         "stored_outcome": r["outcome"], "stored_return": _j(r["actual_return"]),
         "bar_day_outcome": e[0] if e else None, "bar_day_return": e[1] if e else None,
         "kept": why is None, "reason": why or "kept"}
    if why:
        return d, why, None
    return d, None, {"id": i, "ticker": r["ticker"], "bar_day": str(bar_day), "bar_close": float(close),
                     "before": {k: _j(r[k]) for k in WATCHED}, **p}


def _write_plan(out, ids, planned, left, detail, partial):
    with open(os.path.join(out, "plan.json"), "w") as fh:
        json.dump({"script": SCRIPT_VERSION, "ids": ids, "planned": planned, "left": left,
                   "partial": partial or False}, fh, indent=1)
    with open(os.path.join(out, "rows.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ROW_COLS, extrasaction="ignore")
        w.writeheader()
        for d in detail:
            w.writerow(d)
    changes = sum(1 for p in planned if p["expected_outcome"] != p["before"]["outcome"])
    res = {"planned": len(planned), "left": left, "expected_verdict_changes": changes,
           "ids_read": len(detail), "ids_listed": len(ids), "partial": partial or False,
           "plan_sha256": _sha(os.path.join(out, "plan.json"))}
    json.dump(res, open(os.path.join(out, "plan_summary.json"), "w"), indent=1)
    return res


def apply(out, confirm, max_rows, approved_by):
    p = os.path.join(out, "plan.json")
    if _sha(p) != confirm:
        sys.exit("plan sha does not match --confirm; stopping")
    pj = json.load(open(p))
    if pj.get("partial"):
        sys.exit(f"the plan is partial ({pj['partial']}); nothing written")
    planned = pj["planned"]
    if not planned or len(planned) > max_rows:
        sys.exit(f"{len(planned)} planned rows, --max-rows {max_rows}; stopping")
    ids = [x["id"] for x in planned]
    conn = _connect(readonly=False)
    cur = conn.cursor()
    cur.execute(f"SELECT id, {', '.join(WATCHED)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: {k: _j(v) for k, v in zip(WATCHED, r[1:])} for r in cur.fetchall()}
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


def compare_after(x, now):
    """(kind, what differs) for one planned row against its row now (pure)."""
    if now is None:
        return "other", ["row missing"]
    o, ret, entry, direction = now
    if o in (None, "", "pending"):
        return "pending", []
    d = []
    if o != x["expected_outcome"]:
        d.append(f"outcome {o} (expected {x['expected_outcome']})")
    if ret is None or abs(float(ret) - float(x["expected_return"])) > AFTER_RETURN_GAP:
        d.append(f"return {_j(ret)} (expected {x['expected_return']})")
    b = x["before"]
    if (entry is None) != (b.get("entry_price") is None) or (
            entry is not None and abs(float(entry) - float(b["entry_price"])) > 1e-6):
        d.append(f"entry {_j(entry)} (was {b.get('entry_price')})")
    if direction != b.get("direction"):
        d.append(f"direction {direction} (was {b.get('direction')})")
    return ("other" if d else "as_expected"), d


def after(out):
    planned = json.load(open(os.path.join(out, "plan.json")))["planned"]
    conn = _connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SELECT id, outcome, actual_return, entry_price, direction FROM predictions WHERE id = ANY(%s)",
                ([x["id"] for x in planned],))
    now = {r[0]: (r[1], r[2], r[3], r[4]) for r in cur.fetchall()}
    conn.rollback()
    conn.close()
    rows, c = [], {"as_expected": 0, "other": 0, "pending": 0}
    for x in planned:
        k, diffs = compare_after(x, now.get(x["id"]))
        c[k] += 1
        o = now.get(x["id"], (None,) * 4)
        rows.append({"id": x["id"], "ticker": x["ticker"], "before": x["before"]["outcome"],
                     "expected": x["expected_outcome"], "now": o[0], "expected_return": x["expected_return"],
                     "return_now": _j(o[1]), "entry_now": _j(o[2]), "direction_now": o[3], "kind": k,
                     "differs": diffs})
    res = {"counts": c, "rows": rows}
    json.dump(res, open(os.path.join(out, "after.json"), "w"), indent=1)
    return res


def undo(backup, approved_by, include_rescored=False, only_ids=None):
    if include_rescored and not only_ids:
        sys.exit("--include-rescored needs --ids (it overwrites rows the scorer has scored again)")
    data = json.load(gzip.open(backup, "rt"))
    if only_ids:
        missing = set(only_ids) - {r["id"] for r in data["rows"]}
        if missing:
            sys.exit(f"ids not in the backup: {sorted(missing)}; nothing written")
        data["rows"] = [r for r in data["rows"] if r["id"] in set(only_ids)]
    conn = _connect(readonly=False)
    cur = conn.cursor()
    ids = [r["id"] for r in data["rows"]]
    cur.execute(f"SELECT id, {', '.join(WATCHED)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: dict(zip(WATCHED, r[1:])) for r in cur.fetchall()}
    restored, skipped = 0, []
    for r in data["rows"]:
        n = now.get(r["id"])
        still_pending = n and n["outcome"] == "pending" and all(n[k] is None for k in CLEARED)
        if not n or not (still_pending or include_rescored):
            skipped.append(r["id"])          # scored again (or changed) since: left as it is
            continue
        b = r["before"]
        cols = [k for k in WATCHED if k in b]        # a v1 backup holds only the six FIELDS
        cur.execute(f"UPDATE predictions SET {', '.join(f'{k} = %s' for k in cols)} WHERE id = %s",
                    tuple(b[k] for k in cols) + (r["id"],))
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
    p.add_argument("--max-minutes", type=float, default=30)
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
                   help="also put back rows the live scorer has already scored again (needs --ids)")
    u.add_argument("--ids", default=None, help="comma-separated ids from the backup to put back")
    args = ap.parse_args()
    x = os.path.expanduser
    if args.cmd == "plan":
        r = plan(x(args.ids), x(args.out), args.max_minutes)
    elif args.cmd == "apply":
        r = apply(x(args.out), args.confirm, args.max_rows, args.approved_by)
    elif args.cmd == "after":
        r = after(x(args.out))
    else:
        only = [int(v) for v in args.ids.split(",") if v.strip()] if args.ids else None
        r = undo(x(args.backup), args.approved_by, args.include_rescored, only)
    print(json.dumps(r, indent=1, default=str))


if __name__ == "__main__":
    main()
