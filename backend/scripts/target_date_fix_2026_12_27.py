#!/usr/bin/env python3
"""Set the target or the end date that a YouTube / X call's own words give, on
rows read by Claude, and send each changed row back to be scored again.

Why: the 2026-12-27 read (jobs/replay_check.py --target-date-only, plan of
thread "Fix wrong YouTube and X targets and dates") flagged shown calls whose
stored target or end date does not match what was said: coin targets that lost
their thousands (62.0 for 62k), a target said but not stored, a YouTube end date
more than 14 days from every reading of the time said. Claude read every row
twice (a first read and a blind second read; no person read them); write_input.csv holds only the rows read as real faults,
with the value to store.

DRY RUN BY DEFAULT. Modes:
  check-input  files only, no database: validates write_input.csv and the
               exclusion file (the same checks the plan runs).
  plan         read-only session: reads each row now, refuses rows that moved
               since the read (drift), writes plan.json.gz + lists + summary.
  apply        needs --confirm <plan sha256> --max <rows> --approved-by <id of
               Nimrod's typed approval>; rows locked, re-checked against the plan,
               backup written BEFORE the update, one transaction, after-state
               verified before commit, change log.
  after-check  read-only: every plan row holds the new target / end date
               (pending, or already scored again by the evaluator).
  undo         dry run unless --confirm-undo --approved-by <id>; puts back every
               field from the backup on rows that still hold the applied target,
               end date and window.

What changes, per row (nothing else):
  target_price                 -> new target            (only rows with new_target)
  evaluation_date, window_days -> new end date          (only rows with new_end; same
                                  time of day as prediction_date, window = days from
                                  the call day)
  outcome                      -> 'pending'             (the evaluator scores it again
                                  once the end date has passed; future end = open call)
  actual_return, sp500_return, alpha, evaluated_at, evaluation_summary -> NULL
Not touched: prediction_date, entry_price (the call day does not change), text,
ticker, direction, prediction_alpha_13w (13 weeks from the call day, independent
of target and end date), hide flags, deferral.

Refused rows (listed, never changed): ids in the exclusion file (rows of thread
"Check every forecast against its quote"), rows deferred now, rows whose ticker,
direction, target, end date or outcome differ from the read, a new target on
the wrong side of the entry for the call's direction, a new end on or before
the call day.

Usage (PC, WSL, from backend/ of the checkout; the address comes from Railway at
run time and is never printed or saved):
  python3 scripts/target_date_fix_2026_12_27.py check-input --input IN.csv --exclude IDS.txt
  railway run --service Postgres -- bash -c 'export DATABASE_URL="$DATABASE_PUBLIC_URL"; exec python3 scripts/target_date_fix_2026_12_27.py plan --input IN.csv --exclude IDS.txt --out DIR'
  ... apply DIR --confirm <sha256> --max <rows> --approved-by <id>
  ... after-check DIR
  ... undo DIR/backup_<ts>.json.gz [--confirm-undo --approved-by <id>]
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
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SCRIPT_VERSION = "2026-12-27.2"
FIX = "target-date-fix"
HARD_MAX = 120
SCORED = ("hit", "near", "miss", "correct", "incorrect")
FIELDS = ("target_price", "evaluation_date", "window_days", "outcome", "actual_return",
          "sp500_return", "alpha", "evaluated_at", "evaluation_summary", "evaluation_deferred",
          "evaluation_deferred_reason")
SET_FIELDS = ("target_price", "evaluation_date", "window_days")
RECHECK_FIELDS = ("target_price", "outcome", "evaluation_deferred", "evaluation_deferred_reason")
RECHECK_TEXT = ("Being re-checked: the stored target does not match the number said in the call, "
                "and the call is not scored until it is read again.")
ALPHA_TABLE = "prediction_alpha_13w"
CLEARED = ("actual_return", "sp500_return", "alpha", "evaluated_at", "evaluation_summary")
# "action" is optional: fix (default) sets the values; recheck sets no value and labels the row
# "being re-checked" (deferred, outcome unresolved, 13-week row taken out) because its stored
# target is wrong but the right number is not settled.
INPUT_COLS = ("id", "source", "ticker", "direction", "entry", "call_date", "old_target", "new_target",
              "old_end", "new_end", "old_window_days", "old_outcome", "codes", "notes")
# Optional: ref_price = call-day close from an outside source, used for the side check
# only when the call has no stored entry (unscored calls). Never written to the database.


# ----------------------------------------------------------------- helpers

def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    print(f"[{now()}] {msg}", flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fnum(s):
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip()
    return None if s in ("", "None") else float(s)


def same_num(a, b):
    a, b = fnum(a), fnum(b)
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))


def ts(v):
    """Timestamps go into the plan as text, so the plan file is stable."""
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None).isoformat()
    return str(v)


def norm(v):
    if isinstance(v, dt.datetime):
        return ts(v)
    if hasattr(v, "is_finite") or isinstance(v, float):   # Decimal / float
        return round(float(v), 8)
    return v


def connect(readonly: bool):
    import psycopg2
    url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
    if not url:
        sys.exit("DATABASE_URL / DATABASE_PUBLIC_URL not set")
    if ".railway.internal" in url:
        sys.exit("REFUSED: the database address is Railway's internal one; use DATABASE_PUBLIC_URL "
                 "(railway run --service Postgres ... export DATABASE_URL=\"$DATABASE_PUBLIC_URL\").")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=readonly, autocommit=False)
    cur = conn.cursor()
    cur.execute("SET statement_timeout = '60s'")
    cur.execute("SELECT 1")
    return conn


def read_exclusions(path):
    txt = open(path, encoding="utf-8").read()
    body = "\n".join(l for l in txt.splitlines() if not l.lstrip().startswith("#"))
    return {int(x) for x in re.findall(r"\b\d+\b", body)}


def read_input(path, exclude_path):
    """Returns (rows, problems). Same checks in check-input and plan."""
    excl = read_exclusions(exclude_path)
    rows, problems = [], []
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        missing = [c for c in INPUT_COLS if c not in (rd.fieldnames or [])]
        if missing:
            sys.exit(f"input is missing columns {missing}")
        seen = set()
        for r in rd:
            i = int(r["id"])
            if i in seen:
                problems.append((i, "id twice in the input"))
                continue
            seen.add(i)
            action = (r.get("action") or "fix").strip() or "fix"
            if action not in ("fix", "recheck"):
                problems.append((i, f"unknown action {action!r}"))
                continue
            if i in excl:
                problems.append((i, "in the exclusion file (owned by another thread)"))
                continue
            if action == "recheck":
                if r["new_target"].strip() or r["new_end"].strip():
                    problems.append((i, "a recheck row must not carry a new value"))
                    continue
                rows.append({**r, "id": i, "action": action})
                continue
            nt, e = fnum(r["new_target"]), fnum(r["entry"])
            if e is None:
                # An unscored call has no stored entry yet; the optional ref_price column
                # carries the call-day close from an outside source for the side check only.
                e = fnum(r.get("ref_price") or "")
            ne = r["new_end"].strip() or None
            if nt is None and ne is None:
                problems.append((i, "nothing to change"))
                continue
            if i in excl:
                problems.append((i, "in the exclusion file (owned by another thread)"))
                continue
            if nt is not None:
                if nt <= 0 or e is None:
                    problems.append((i, "new target not positive, or no entry and no ref_price"))
                    continue
                if (r["direction"] == "bullish" and nt <= e) or (r["direction"] == "bearish" and nt >= e):
                    problems.append((i, f"new target {nt:g} on the wrong side of entry {e:g}"))
                    continue
            if ne is not None:
                try:
                    ned = dt.date.fromisoformat(ne)
                except ValueError:
                    problems.append((i, f"new end {ne!r} is not a date"))
                    continue
                if ned <= dt.date.fromisoformat(r["call_date"]):
                    problems.append((i, "new end on or before the call day"))
                    continue
            rows.append({**r, "id": i, "action": "fix"})
    if len(rows) > HARD_MAX:
        sys.exit(f"REFUSED: {len(rows)} rows, more than the hard maximum {HARD_MAX}.")
    return rows, problems, len(excl)


def check_input(a):
    rows, problems, n_excl = read_input(a.input, a.exclude)
    print(json.dumps({"input_sha256": sha256_file(a.input), "exclusion_ids": n_excl,
                      "rows_ok": len(rows), "problems": problems,
                      "recheck_rows": sum(1 for r in rows if r["action"] == "recheck"),
                      "target_changes": sum(1 for r in rows if r["new_target"].strip()),
                      "end_changes": sum(1 for r in rows if r["new_end"].strip())}, indent=1))
    return 0 if not problems else 3


# ----------------------------------------------------------------- plan

SELECT_SQL = """
    SELECT p.id, UPPER(p.ticker), p.direction, p.target_price, p.entry_price, p.prediction_date,
           p.evaluation_date, p.window_days, p.outcome, p.actual_return, p.sp500_return, p.alpha,
           p.evaluated_at, p.evaluation_summary, COALESCE(p.evaluation_deferred, FALSE),
           COALESCE(p.evaluation_deferred_reason, ''), LOWER(COALESCE(p.source_type, '')),
           COALESCE(NULLIF(p.source_verbatim_quote, ''), p.exact_quote, ''), p.forecaster_id,
           p.evaluation_deferred, p.evaluation_deferred_reason
    FROM predictions p WHERE p.id = ANY(%s)
"""


def fetch(cur, ids, lock=False):
    cur.execute(SELECT_SQL + (" FOR UPDATE" if lock else ""), (ids,))
    out = {}
    for r in cur.fetchall():
        out[r[0]] = {"ticker": r[1], "direction": r[2], "entry": norm(r[4]), "prediction_date": r[5],
                     "deferred": r[14], "deferred_reason": r[15], "source": r[16], "quote": r[17],
                     "forecaster_id": r[18],
                     "vals": {"target_price": norm(r[3]), "evaluation_date": ts(r[6]), "window_days": r[7],
                              "outcome": r[8], "actual_return": norm(r[9]), "sp500_return": norm(r[10]),
                              "alpha": norm(r[11]), "evaluated_at": ts(r[12]), "evaluation_summary": r[13],
                              "evaluation_deferred": r[19], "evaluation_deferred_reason": r[20]}}
    return out


def alpha_rows(cur, ids):
    """13-week rows of the given calls (none when the table is missing or ids is empty)."""
    if not ids:
        return []
    cur.execute("SELECT to_regclass(%s)", (ALPHA_TABLE,))
    if cur.fetchone()[0] is None:
        return []
    cur.execute(f"SELECT * FROM {ALPHA_TABLE} WHERE prediction_id = ANY(%s)", (ids,))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, (str(x) if isinstance(x, (dt.date, dt.datetime)) else x for x in r)))
            for r in cur.fetchall()]


def visible_ids(cur, ids):
    from services.prediction_visibility import visible_where_sql
    cur.execute(f"SELECT p.id FROM predictions p WHERE p.id = ANY(%s) AND {visible_where_sql('p')}", (ids,))
    return {r[0] for r in cur.fetchall()}


def plan(a):
    rows, problems, n_excl = read_input(a.input, a.exclude)
    os.makedirs(a.out, exist_ok=True)
    conn = connect(readonly=True)
    cur = conn.cursor()
    ids = [r["id"] for r in rows]
    db = fetch(cur, ids)
    vis = visible_ids(cur, ids) if ids else set()
    rids = [r["id"] for r in rows if r["action"] == "recheck"]
    n_alpha = len(alpha_rows(cur, rids))
    conn.rollback()
    conn.close()

    changes, refused = [], [(i, why) for i, why in problems]
    for r in rows:
        i = r["id"]
        d = db.get(i)
        if d is None:
            refused.append((i, "not in the database"))
            continue
        v = d["vals"]
        drift = []
        if d["ticker"] != r["ticker"].upper():
            drift.append("ticker")
        if (d["direction"] or "") != r["direction"]:
            drift.append("direction")
        if not same_num(v["target_price"], r["old_target"]):
            drift.append("target")
        if (v["evaluation_date"] or "")[:10] != r["old_end"]:
            drift.append("end date")
        if (v["outcome"] or "") != r["old_outcome"]:
            drift.append("outcome")
        if drift:
            refused.append((i, "changed since the read: " + ", ".join(drift)))
            continue
        if d["deferred"]:
            refused.append((i, f"deferred now ({d['deferred_reason']})"))
            continue
        if d["prediction_date"] is None:
            refused.append((i, "no call date"))
            continue
        after = dict(v)
        if r["action"] == "recheck":
            code = (r["codes"] or "target").split("|")[0]
            after.update({"evaluation_deferred": True, "evaluation_deferred_reason": f"rechecking:target_date:{code}",
                          "outcome": "unresolved", "evaluation_summary": RECHECK_TEXT})
            changes.append({"id": i, "action": "recheck", "source": d["source"], "ticker": d["ticker"],
                            "direction": d["direction"], "entry": d["entry"], "visible": i in vis,
                            "codes": r["codes"], "before": v, "after": after})
            continue
        nt = fnum(r["new_target"])
        if nt is not None:
            after["target_price"] = round(nt, 8)
        ne = r["new_end"].strip() or None
        if ne is not None:
            pdt = d["prediction_date"].replace(tzinfo=None)
            ned = dt.date.fromisoformat(ne)
            after["evaluation_date"] = ts(dt.datetime.combine(ned, pdt.time()))
            after["window_days"] = (ned - pdt.date()).days
        after["outcome"] = "pending"
        for c in CLEARED:
            after[c] = None
        changes.append({"id": i, "action": "fix", "source": d["source"], "ticker": d["ticker"],
                        "direction": d["direction"],
                        "entry": d["entry"], "visible": i in vis, "codes": r["codes"],
                        "before": v, "after": after})

    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    summary = {
        "fix": FIX, "script_version": SCRIPT_VERSION,
        "input_sha256": sha256_file(a.input), "exclusion_ids": n_excl,
        "rows_in_input": len(rows) + len(problems), "rows_to_change": len(changes),
        "refused": len(refused),
        "fix_rows": sum(1 for c in changes if c["action"] == "fix"),
        "recheck_rows": sum(1 for c in changes if c["action"] == "recheck"),
        "recheck_13w_rows_to_take_out": n_alpha,
        "target_changes": sum(1 for c in changes if c["before"]["target_price"] != c["after"]["target_price"]),
        "end_changes": sum(1 for c in changes if c["before"]["evaluation_date"] != c["after"]["evaluation_date"]),
        "by_source": dict(Counter(c["source"] for c in changes)),
        "scored_now_by_outcome": dict(Counter(c["before"]["outcome"] for c in changes)),
        "visible_now": sum(1 for c in changes if c["visible"]),
        "scored_again_by_evaluator_when_due": sum(1 for c in changes if c["action"] == "fix"
                                                  and c["after"]["evaluation_date"][:10] < today),
        "open_after_change_end_in_future": sum(1 for c in changes if c["action"] == "fix"
                                               and c["after"]["evaluation_date"][:10] >= today),
        "hard_max": HARD_MAX,
    }
    pl = {"summary": summary, "changes": changes}
    pp = os.path.join(a.out, "plan.json.gz")
    with gzip.GzipFile(pp, "wb", mtime=0) as fh:
        fh.write(json.dumps(pl, sort_keys=True, default=str).encode())
    sha = sha256_file(pp)
    with open(os.path.join(a.out, "plan_rows.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "source", "ticker", "direction", "entry", "visible", "codes", "old_target", "new_target",
                    "old_end", "new_end", "old_window", "new_window", "old_outcome", "quote_chars", "quote"])
        for c in changes:
            q = db[c["id"]]["quote"] or ""
            w.writerow([c["id"], c["source"], c["ticker"], c["direction"], c["entry"], c["visible"], c["codes"],
                        c["before"]["target_price"], c["after"]["target_price"], c["before"]["evaluation_date"],
                        c["after"]["evaluation_date"], c["before"]["window_days"], c["after"]["window_days"],
                        c["before"]["outcome"], len(q), q.replace("\n", " ")])
    with open(os.path.join(a.out, "refused.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "why"])
        w.writerows(sorted(refused))
    with open(os.path.join(a.out, "summary.json"), "w") as fh:
        json.dump({**summary, "plan_sha256": sha, "made": now()}, fh, indent=1)
    print(json.dumps(summary, indent=1))
    log(f"plan {pp} sha256 {sha}")
    print(f"APPLY needs: --confirm {sha} --max {len(changes)}")
    return 0


# ----------------------------------------------------------------- apply / check / undo

def _load_plan(run_dir):
    pp = os.path.join(run_dir, "plan.json.gz")
    with gzip.open(pp, "rt") as fh:
        return json.load(fh), sha256_file(pp)


def _update(cur, items):
    """items: list of dicts with id + FIELDS."""
    from psycopg2.extras import execute_values
    execute_values(cur, """
        UPDATE predictions p SET target_price = v.tp, evaluation_date = v.ed, window_days = v.wd,
               outcome = v.oc, actual_return = v.ar, sp500_return = v.spr, alpha = v.al,
               evaluated_at = v.ea, evaluation_summary = v.es, evaluation_deferred = v.dfr,
               evaluation_deferred_reason = v.rsn
        FROM (VALUES %s) AS v(id, tp, ed, wd, oc, ar, spr, al, ea, es, dfr, rsn) WHERE p.id = v.id
    """, [(x["id"], x["target_price"], x["evaluation_date"], x["window_days"], x["outcome"], x["actual_return"],
           x["sp500_return"], x["alpha"], x["evaluated_at"], x["evaluation_summary"], x["evaluation_deferred"],
           x["evaluation_deferred_reason"]) for x in items],
        template="(%s::int, %s::float, %s::timestamp, %s::int, %s::text, %s::float, %s::float, %s::float, "
                 "%s::timestamp, %s::text, %s::boolean, %s::text)", page_size=200)


def _changelog(run_dir, header, lines):
    p = os.path.join(run_dir, f"change-log_{FIX}.jsonl")
    with open(p, "a") as fh:
        fh.write(json.dumps(header, default=str) + "\n")
        for x in lines:
            fh.write(json.dumps(x, default=str) + "\n")
    return p


def apply(a):
    if not a.approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval> is required.")
    pl, sha = _load_plan(a.run_dir)
    if a.confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}); that is what he approved.")
    changes = pl["changes"]
    if a.max is None or int(a.max) != len(changes) or len(changes) > HARD_MAX:
        sys.exit(f"--max must equal the plan's {len(changes)} rows (hard maximum {HARD_MAX}).")
    ids = [c["id"] for c in changes]
    conn = connect(readonly=False)
    cur = conn.cursor()
    cur.execute("SET statement_timeout = '60s'")
    db = fetch(cur, ids, lock=True)
    bad = [c["id"] for c in changes if c["id"] not in db or db[c["id"]]["vals"] != c["before"]
           or db[c["id"]]["deferred"]]
    if bad:
        conn.rollback()
        sys.exit(f"REFUSED: {len(bad)} rows changed since the plan (first: {bad[:10]}). Nothing written; "
                 "make the plan again.")
    rids = [c["id"] for c in changes if c.get("action") == "recheck"]
    alpha = alpha_rows(cur, rids)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(a.run_dir, f"backup_{stamp}.json.gz")
    log(f"writing plan {sha} ({len(ids)} rows), approved by {a.approved_by}")
    with gzip.open(bp, "wt") as fh:
        json.dump({"fix": FIX, "plan_sha256": sha, "made": now(), "approved_by": a.approved_by,
                   "changes": [{"id": c["id"], "action": c.get("action", "fix"), "before": db[c["id"]]["vals"],
                                "after": c["after"]} for c in changes],
                   "alpha_13w_removed": alpha}, fh, default=str)
    _update(cur, [{"id": c["id"], **c["after"]} for c in changes])
    if alpha:
        cur.execute(f"DELETE FROM {ALPHA_TABLE} WHERE prediction_id = ANY(%s)", (rids,))
    after = fetch(cur, ids)
    wrong = [c["id"] for c in changes if after[c["id"]]["vals"] != c["after"]]
    if wrong:
        conn.rollback()
        sys.exit(f"ROLLED BACK: {len(wrong)} rows not in the planned state after the update (first: {wrong[:10]}). "
                 "Nothing written.")
    conn.commit()
    conn.close()
    at = now()
    lines = [{"at": at, "fix": FIX, "table": "predictions", "id": c["id"], "field": f,
              "old": c["before"][f], "new": c["after"][f], "codes": c["codes"],
              "script": f"backend/scripts/target_date_fix_2026_12_27.py {SCRIPT_VERSION}",
              "approved_by": a.approved_by}
             for c in changes for f in FIELDS if c["before"][f] != c["after"][f]]
    clp = _changelog(a.run_dir, {"header": True, "stage": "applied", "at": at, "plan_sha": sha,
                                 "backup_file": os.path.basename(bp), "rows": len(ids), "lines": len(lines),
                                 "approved_by": a.approved_by}, lines)
    log(f"applied {len(ids)} rows ({len(rids)} labelled being re-checked, {len(alpha)} 13-week rows taken out); backup {bp} sha256 {sha256_file(bp)}; change log {clp}")
    log(f"undo: python3 scripts/target_date_fix_2026_12_27.py undo {bp} --confirm-undo --approved-by <id>")
    return 0


def _holds_applied(vals, after, action="fix"):
    keys = RECHECK_FIELDS if action == "recheck" else SET_FIELDS
    return all(vals[f] == after[f] for f in keys)


def after_check(a):
    pl, sha = _load_plan(a.run_dir)
    ids = [c["id"] for c in pl["changes"]]
    conn = connect(readonly=True)
    cur = conn.cursor()
    db = fetch(cur, ids)
    conn.rollback()
    conn.close()
    pending = rescored = rechecked = other = 0
    other_ids = []
    for c in pl["changes"]:
        v = db.get(c["id"], {}).get("vals")
        if v is None or not _holds_applied(v, c["after"], c.get("action", "fix")):
            other += 1
            other_ids.append(c["id"])
        elif c.get("action") == "recheck":
            rechecked += 1
        elif v["outcome"] == "pending":
            pending += 1
        else:
            rescored += 1
    res = {"plan_sha256": sha, "plan_rows": len(ids), "new_values_pending": pending,
           "new_values_scored_again": rescored, "labelled_being_rechecked": rechecked, "not_in_new_state": other, "not_in_new_state_ids": other_ids[:50]}
    print(json.dumps(res, indent=1))
    return 0 if other == 0 else 4


def undo(a):
    with gzip.open(a.backup, "rt") as fh:
        b = json.load(fh)
    ch = b["changes"]
    ids = [c["id"] for c in ch]
    conn = connect(readonly=not a.confirm_undo)
    cur = conn.cursor()
    db = fetch(cur, ids, lock=bool(a.confirm_undo))
    back = [c for c in ch if c["id"] in db and _holds_applied(db[c["id"]]["vals"], c["after"], c.get("action", "fix"))]
    moved = [c["id"] for c in ch if c not in back]
    if not a.confirm_undo:
        conn.rollback()
        log(f"undo dry run: {len(back)} of {len(ch)} rows hold the applied target/end and would get every field "
            f"back; {len(moved)} changed since (left alone): {moved[:20]}. Add --confirm-undo --approved-by <id>.")
        return 0
    if not a.approved_by:
        conn.rollback()
        sys.exit("--confirm-undo needs --approved-by <id of his typed approval>.")
    _update(cur, [{"id": c["id"], **c["before"]} for c in back])
    back_ids = {c["id"] for c in back}
    alpha = [r for r in b.get("alpha_13w_removed", []) if r["prediction_id"] in back_ids]
    if alpha:
        cols = list(alpha[0].keys())
        from psycopg2.extras import execute_values
        execute_values(cur, f"INSERT INTO {ALPHA_TABLE} ({', '.join(cols)}) VALUES %s ON CONFLICT DO NOTHING",
                       [tuple(r[c] for c in cols) for r in alpha])
    conn.commit()
    conn.close()
    at = now()
    _changelog(os.path.dirname(os.path.abspath(a.backup)),
               {"header": True, "stage": "undone", "at": at, "plan_sha": b["plan_sha256"],
                "backup_file": os.path.basename(a.backup), "rows": len(back), "approved_by": a.approved_by},
               [{"at": at, "fix": FIX + "-undo", "id": c["id"], "field": f, "new": c["before"][f],
                 "approved_by": a.approved_by} for c in back for f in FIELDS])
    log(f"undone: {len(back)} rows put back ({len(alpha)} 13-week rows back); {len(moved)} left alone: {moved[:20]}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="mode", required=True)
    p = sp.add_parser("check-input"); p.add_argument("--input", required=True); p.add_argument("--exclude", required=True)
    p = sp.add_parser("plan"); p.add_argument("--input", required=True); p.add_argument("--exclude", required=True)
    p.add_argument("--out", required=True)
    p = sp.add_parser("apply"); p.add_argument("run_dir"); p.add_argument("--confirm"); p.add_argument("--max", type=int)
    p.add_argument("--approved-by")
    p = sp.add_parser("after-check"); p.add_argument("run_dir")
    p = sp.add_parser("undo"); p.add_argument("backup"); p.add_argument("--confirm-undo", action="store_true")
    p.add_argument("--approved-by")
    a = ap.parse_args(argv)
    return {"check-input": check_input, "plan": plan, "apply": apply, "after-check": after_check,
            "undo": undo}[a.mode](a)


if __name__ == "__main__":
    sys.exit(main())
