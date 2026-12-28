#!/usr/bin/env python3
"""What did the night checks of 27 Dec find? (open items A6c, A26, A2 baselines)

READ ONLY. Three things promised for 27 Dec were never read:
  A6c  the 02:40 UTC price check of 27 Dec must count 0 calls scored before
       their exit-day close (scored_early); its stored result keeps only 20
       rows and is overwritten every night;
  A26  the night check 5 (04:40 UTC) found 3 rows more than its baseline;
  A2   new baselines for the night check need today's counts.

Part 1, night_config.json: the stored results as they are now
  (config price_bars_check_last, replay_check_last, replay_check_baseline).
Part 2, scored_early.csv: scored_early computed again with the check's own
  rule (services.price_bars_check.find_scored_early) for EVERY call scored in
  the 48 hours before 27 Dec 02:40 UTC (the window that run saw), and for the
  48 hours before now; every row, no cap.
Part 3, check 5 over every shown call, twice:
  check5_live_rule.csv  with the label pattern that runs live tonight (a label
                        standing alone; no label read from the context), so
                        its counts compare with replay_check_last and the
                        baseline;
  check5_new_rule.csv   with the pattern of the next bundle (labels carrying a
                        target, label at the head of the context);
  every flagged row in both, no cap; result.json holds the counts per reason
  and per group for both, beside the stored baseline.

Usage (from backend/):
  railway run --service Postgres -- bash -c 'export DATABASE_URL="$DATABASE_PUBLIC_URL"; exec python3 \\
      scripts/night_check_read_2026_12_27.py read --out OUT [--max-minutes 20]'
The address is taken from DATABASE_URL in the environment only, never printed;
a connection error prints only its type. Every statement runs in a read-only
transaction. OUT must not hold a result.json already.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

SCRIPT_VERSION = "night_check_read_2026_12_27 v1"
RUN_0240 = dt.datetime(2026, 12, 27, 2, 40)
WINDOW_H = 48
KEYS = ("price_bars_check_last", "replay_check_last", "replay_check_baseline")
ROW_COLS = ("id", "source", "ticker", "direction", "target", "entry", "outcome", "reasons", "quote")
# The label pattern live on 27 Dec (services/row_text_check before 2300368b).
LIVE_LABEL = re.compile(r"^\s*(?:[^:\n]{1,80}:\s*)?(bullish|bearish|neutral)\s+on\s+\$?([A-Za-z0-9.\-^=]{1,15})\s*\.?\s*$",
                        re.I)
NEVER = re.compile(r"(?!x)x")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def _atomic_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1, default=str)
    os.replace(tmp, path)


def _session(max_minutes):
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set in the environment")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    ms = int(max_minutes * 60 * 1000 / 3)
    try:
        eng = create_engine(url, connect_args={
            "options": f"-c default_transaction_read_only=on -c statement_timeout={ms}"})
        db = Session(eng)
        ro = db.execute(text("SHOW transaction_read_only")).scalar()
    except Exception as e:
        sys.exit(f"database connection failed ({type(e).__name__})")
    if ro != "on":
        sys.exit("session is not read-only; stopping")
    return db, eng


def part_config(db, out):
    from sqlalchemy import text
    got = {}
    for k in KEYS:
        row = db.execute(text("SELECT value FROM config WHERE key = :k"), {"k": k}).first()
        if row is None:
            got[k] = None
            continue
        try:
            got[k] = json.loads(row[0])
        except Exception:
            got[k] = {"unparsed": str(row[0])[:2000]}
    db.rollback()
    _atomic_json(os.path.join(out, "night_config.json"), got)
    return got


def part_scored_early(db, out, now):
    from sqlalchemy import text
    from services.price_bars_check import find_scored_early
    res = {}
    tmp = os.path.join(out, "scored_early.csv.tmp")
    with open(tmp, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(("window", "id", "ticker", "evaluation_date", "evaluated_at"))
        for name, end in (("27dec_0240", RUN_0240), ("now", now)):
            rows = db.execute(text("""
                SELECT id, ticker, evaluation_date, evaluated_at FROM predictions
                 WHERE outcome IN ('hit', 'near', 'miss', 'correct', 'incorrect')
                   AND evaluated_at >= :s AND evaluated_at < :e AND evaluation_date IS NOT NULL
                   AND COALESCE(prediction_category, 'ticker_call') IN ('ticker_call', 'sector_call')
            """), {"s": end - dt.timedelta(hours=WINDOW_H), "e": end}).fetchall()
            db.rollback()
            early = find_scored_early(rows)
            for pid, tk, ed, ev in early:
                w.writerow((name, pid, tk, ed, ev))
            res[name] = {"window_end": end.isoformat() + "Z", "checked": len(rows), "scored_early": len(early)}
    os.replace(tmp, os.path.join(out, "scored_early.csv"))
    return res


def _check5(db, out, name):
    from jobs.replay_check import check_row_text
    rows = []
    res = check_row_text(db, collect=rows)
    db.rollback()
    tmp = os.path.join(out, f"{name}.csv.tmp")
    with open(tmp, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ROW_COLS)
        w.writeheader()
        for x in sorted(rows, key=lambda x: x["id"]):
            x = dict(x)
            x["quote"] = (x.get("quote") or "").replace("\n", " ")[:300]
            w.writerow({k: x.get(k) for k in ROW_COLS})
    os.replace(tmp, os.path.join(out, f"{name}.csv"))
    return {k: res[k] for k in ("rows_checked", "by_reason", "by_reason_scored", "groups")} | {"rows": len(rows)}


def part_check5(db, out):
    from services import row_text_check as rtc
    new_label, new_head = rtc.LABEL, getattr(rtc, "LABEL_HEAD", None)
    try:
        rtc.LABEL = LIVE_LABEL
        if new_head is not None:
            rtc.LABEL_HEAD = NEVER
        live = _check5(db, out, "check5_live_rule")
    finally:
        rtc.LABEL = new_label
        if new_head is not None:
            rtc.LABEL_HEAD = new_head
    new = _check5(db, out, "check5_new_rule") if new_head is not None else "new_rule_not_in_this_checkout"
    return {"live_rule": live, "new_rule": new}


def read(out, max_minutes):
    if os.path.exists(os.path.join(out, "result.json")):
        sys.exit("OUT already holds a result.json from another run; give a new folder")
    os.makedirs(out, exist_ok=True)
    started = dt.datetime.utcnow()
    db, eng = _session(max_minutes)
    res = {"script": SCRIPT_VERSION, "started": started.isoformat() + "Z", "partial_reason": []}
    try:
        for name, fn in (("config", lambda: part_config(db, out)),
                         ("scored_early", lambda: part_scored_early(db, out, started)),
                         ("check5", lambda: part_check5(db, out))):
            if (dt.datetime.utcnow() - started).total_seconds() > max_minutes * 60 * 0.85:
                res["partial_reason"].append(f"deadline_{name}")
                res[name] = "skipped"
                continue
            try:
                r = fn()
                res[name] = ({"keys_found": [k for k, v in r.items() if v is not None]} if name == "config" else r)
            except Exception as e:
                db.rollback()
                res[name] = "failed"
                res["partial_reason"].append(f"{name}_failed:{type(e).__name__}")
            _atomic_json(os.path.join(out, "result.json"), res | {"partial": True})
    finally:
        for f in (db.rollback, db.close, eng.dispose):
            try:
                f()
            except Exception as e:
                print(f"cleanup: {type(e).__name__}", file=sys.stderr)
    res["seconds"] = round((dt.datetime.utcnow() - started).total_seconds(), 1)
    res["partial"] = bool(res["partial_reason"])
    res["files"] = {f: (_sha(os.path.join(out, f)) if os.path.exists(os.path.join(out, f)) else None)
                    for f in ("night_config.json", "scored_early.csv", "check5_live_rule.csv", "check5_new_rule.csv")}
    _atomic_json(os.path.join(out, "result.json"), res)
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("read")
    r.add_argument("--out", required=True)
    r.add_argument("--max-minutes", type=float, default=20)
    a = ap.parse_args()
    res = read(os.path.expanduser(a.out), a.max_minutes)
    print(json.dumps({k: res.get(k) for k in ("seconds", "partial", "partial_reason")}, indent=1))
    if res["partial"]:
        sys.exit(3)


if __name__ == "__main__":
    main()
