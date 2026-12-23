#!/usr/bin/env python3
"""Refill the stored S&P 500 figure of each call from real SPY closes.

Until 2026-12 the evaluators stored predictions.sp500_return (and alpha, which
is computed from it) with a fixed ~10%/year estimate. This puts the real SPY
return over the same dates in its place, and the alpha that follows from it
(services/call_alpha.call_alpha, the evaluators' own function). The SPY return
itself comes from jobs.historical_evaluator._calc_spy_return, fed with the
SPY closes in price_bars, so the numbers are the ones the evaluator now writes.

DRY RUN BY DEFAULT: a read-only session, SELECT only, and files. Nothing
changes in the database without ``--apply``, and ``--apply`` needs the owner's
typed approval for this exact plan file (skill eidolum-db-change-safely).

Which rows: calls with a stored return, both dates, and a stored S&P figure or
alpha. Window = prediction_date to evaluation_date (the call's deadline; rows
scored a few days late by the live evaluator differ by those days only).
A row changes when sp500_return or alpha moves by 0.005 or more. A row with no
SPY close near either date gets NULL for both (no index figure rather than an
invented one); these are counted apart in the summary.

Columns written: sp500_return, alpha. Neither is in the seal fingerprint
(services/record_lock.FINGERPRINT_COLUMNS), so sealed rows still check.

Order with the Wall St fix (scripts/wallst_fix_2026_12_25.py, PR 191): that
fix writes alpha from the stored sp500_return and checks alpha before it
writes, so run its stage A FIRST, then a fresh dry run of this script, then
this apply. Undo in the reverse order (this one first).

Usage, from backend/:
  # 1. dry run (read-only): plan + reports in OUT
  DATABASE_URL=... python scripts/spy_return_refill.py --out ~/spy-refill/run1
  # 2. apply, only after his typed approval of run1/plan.json.gz
  DATABASE_URL=... python scripts/spy_return_refill.py --apply ~/spy-refill/run1 --confirm <plan sha256>
  # 3. undo from the backup the apply wrote
  DATABASE_URL=... python scripts/spy_return_refill.py --undo ~/spy-refill/run1/backup_<ts>.json.gz [--confirm-undo]

After an apply: forecasters.alpha follows at the next stats refresh
(refresh_all_forecaster_stats, every 30 minutes); API caches clear on restart.
Environment: DATABASE_PUBLIC_URL, else DATABASE_URL (never printed).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import random
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SCRIPT_VERSION = "2026-12-23.1"
MIN_CHANGE = 0.005
SEED = 20261223
COLUMNS = {"sp500_return": "double precision", "alpha": "double precision"}

ROWS_SQL = """
SELECT p.id, p.forecaster_id, p.ticker, p.direction, p.prediction_date, p.evaluation_date,
       p.actual_return, p.sp500_return, p.alpha, p.outcome, COALESCE(p.source_type, '') AS source_type
FROM predictions p
WHERE p.actual_return IS NOT NULL
  AND p.prediction_date IS NOT NULL AND p.evaluation_date IS NOT NULL
  AND (p.sp500_return IS NOT NULL OR p.alpha IS NOT NULL)
ORDER BY p.id
"""


def connect(readonly: bool):
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL / DATABASE_PUBLIC_URL not set")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=readonly, autocommit=False)
    conn.cursor().execute("SET statement_timeout = '30min'")
    return conn


def f(x):
    return None if x is None else float(x)


def _d(x):
    return x.date() if hasattr(x, "date") else x


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fixed_estimate(days: int) -> float:
    """The old constant, here only to recognise rows that still carry it."""
    return round(((1 + 0.00038) ** max(days, 0) - 1) * 100, 2)


def _norm(v):
    return None if v is None else round(float(v), 4)


def plan_changes(rows, spy_series):
    """Pure: rows (dicts) + SPY closes {YYYY-MM-DD: close} -> (changes, counts)."""
    import jobs.historical_evaluator as he
    from services.call_alpha import call_alpha
    he._history_cache["SPY"] = spy_series   # _calc_spy_return reads SPY through this cache
    c = Counter()
    changes = []
    spy_by_window = {}   # many calls share (call date, check date): one lookup each
    for r in rows:
        c["rows_read"] += 1
        d1, d2 = _d(r["prediction_date"]), _d(r["evaluation_date"])
        old_s, old_a = f(r["sp500_return"]), f(r["alpha"])
        if old_s is not None and abs(old_s - fixed_estimate((d2 - d1).days)) < 0.011:
            c["stored_is_fixed_estimate"] += 1
        if (d1, d2) not in spy_by_window:
            spy_by_window[(d1, d2)] = he._calc_spy_return(d1, d2)
        new_s = spy_by_window[(d1, d2)]
        new_a = call_alpha(r["direction"], f(r["actual_return"]), new_s) if new_s is not None else None
        same_s = (old_s is None and new_s is None) or (old_s is not None and new_s is not None and abs(old_s - new_s) < MIN_CHANGE)
        same_a = (old_a is None and new_a is None) or (old_a is not None and new_a is not None and abs(old_a - new_a) < MIN_CHANGE)
        if same_s and same_a:
            c["unchanged"] += 1
            continue
        kind = "no_spy_price" if new_s is None else "refill"
        c[kind] += 1
        if old_a is not None and new_a is not None and (old_a > 0) != (new_a > 0):
            c["beat_trail_flips"] += 1
        changes.append({"id": r["id"], "kind": kind, "forecaster_id": r["forecaster_id"],
                        "before": {"sp500_return": old_s, "alpha": old_a},
                        "after": {"sp500_return": new_s, "alpha": new_a}})
    return changes, c


def changed_by_source(rows, changes):
    """Count changed rows by source. The id set is built ONCE (building it
    inside the generator made the 475k-row dry run take ~15 hours)."""
    ids = {x["id"] for x in changes}
    return Counter(r["source_type"] for r in rows if r["id"] in ids)


HAND_CHECK_COLS = ["id", "kind", "ticker", "direction", "call_date", "check_date", "actual_return",
                   "sp500_before", "sp500_after", "alpha_before", "alpha_after"]


def write_hand_check(path, sample, rows):
    """The 20 random changed rows, with the dates a person needs to look the
    S&P move up on a public chart (call date -> check date)."""
    by_id = {r["id"]: r for r in rows if r["id"] in {x["id"] for x in sample}}
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HAND_CHECK_COLS)
        for x in sample:
            r = by_id[x["id"]]
            w.writerow([x["id"], x["kind"], r["ticker"], r["direction"], _d(r["prediction_date"]).isoformat(),
                        _d(r["evaluation_date"]).isoformat(), f(r["actual_return"]),
                        x["before"]["sp500_return"], x["after"]["sp500_return"],
                        x["before"]["alpha"], x["after"]["alpha"]])


FIX_NAME = "spy_return_refill"
CHANGE_REASON = {
    "refill": "S&P 500 return for the call's window recomputed from real SPY closes (was a fixed ~10%/yr "
              "estimate or a stale value); alpha recomputed from it.",
    "no_spy_price": "No SPY close covers the call's window, so the S&P 500 return and alpha are set empty "
                    "instead of a fixed estimate.",
}


def _commit():
    try:
        import subprocess
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=os.path.dirname(os.path.abspath(__file__)), timeout=5).stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def change_log_lines(changes, at=None, approved_by="not applied", commit=None):
    """One line per changed field, in the shared change-log format
    (/mnt/project-files/data-collection/keep_gaps_2026-12-23/CHANGE_LOG_FORMAT.md)."""
    for x in changes:
        for field, key in (("sp500_return", "sp500_return"), ("alpha", "alpha")):
            old, new = x["before"][key], x["after"][key]
            if old == new:
                continue
            yield {"at": at, "fix": FIX_NAME, "table": "predictions", "id": x["id"], "field": field,
                   "old": old, "new": new, "reason": CHANGE_REASON[x["kind"]],
                   "script": "backend/scripts/spy_return_refill.py", "commit": commit,
                   "approved_by": approved_by}


def append_change_log(path, lines):
    with open(path, "a") as fh:
        for ln in lines:
            fh.write(json.dumps(ln, default=str) + "\n")


def count_change_log(path):
    """The numbers shown to the owner, counted from the change-log file itself."""
    ids, fields, flips = set(), Counter(), 0
    for ln in open(path):
        r = json.loads(ln)
        if r["approved_by"] != "not applied":
            continue
        ids.add(r["id"])
        fields[r["field"]] += 1
        if r["field"] == "alpha" and r["old"] is not None and r["new"] is not None and (r["old"] > 0) != (r["new"] > 0):
            flips += 1
    return {"calls_changed": len(ids), "fields_changed": dict(fields), "beat_trail_flips": flips}


def load_spy(cur):
    cur.execute("SELECT bar_date, close FROM price_bars WHERE ticker = 'SPY' AND close IS NOT NULL")
    return {r[0].strftime("%Y-%m-%d"): float(r[1]) for r in cur.fetchall()}


def dry_run(out):
    os.makedirs(out, exist_ok=True)
    conn = connect(readonly=True)
    cur = conn.cursor()
    spy = load_spy(cur)
    if len(spy) < 250:
        sys.exit(f"Only {len(spy)} SPY bars in price_bars: refusing to plan on a thin series.")
    cur.execute(ROWS_SQL)
    cols = [d.name for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    conn.rollback()
    conn.close()

    changes, c = plan_changes(rows, spy)
    by_src = changed_by_source(rows, changes)
    # forecasters.alpha = mean of per-call alpha (utils refresh); before/after per person
    per = defaultdict(lambda: [[], []])
    chg = {x["id"]: x for x in changes}
    for r in rows:
        a0 = f(r["alpha"])
        a1 = chg[r["id"]]["after"]["alpha"] if r["id"] in chg else a0
        if a0 is not None:
            per[r["forecaster_id"]][0].append(a0)
        if a1 is not None:
            per[r["forecaster_id"]][1].append(a1)
    avg = {k: (sum(v[0]) / len(v[0]) if v[0] else None, sum(v[1]) / len(v[1]) if v[1] else None) for k, v in per.items()}
    flips_person = sum(1 for a, b in avg.values() if a is not None and b is not None and (a > 0) != (b > 0))

    plan = {"script_version": SCRIPT_VERSION, "made_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "spy_bars": len(spy), "spy_first": min(spy), "spy_last": max(spy), "changes": changes}
    pp = os.path.join(out, "plan.json.gz")
    with gzip.open(pp, "wt") as fh:
        json.dump(plan, fh, default=str)
    summary = dict(c)
    summary.update({"plan_sha256": sha256_file(pp), "changes": len(changes), "changed_by_source": dict(by_src),
                    "forecasters_with_alpha": len(avg), "forecasters_whose_avg_alpha_changes_sign": flips_person,
                    "spy_bars": len(spy), "spy_first": plan["spy_first"], "spy_last": plan["spy_last"]})
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    rnd = random.Random(SEED)
    sample = rnd.sample(changes, min(20, len(changes)))
    write_hand_check(os.path.join(out, "check_by_hand_20.csv"), sample, rows)
    # written BEFORE any apply; the numbers for the owner come from this file
    day = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    clp = os.path.join(out, f"{day}_{FIX_NAME}.jsonl")
    if os.path.exists(clp):
        os.remove(clp)          # a re-run of the dry run in the same folder replaces its own draft
    append_change_log(clp, change_log_lines(changes, commit=_commit()))
    counted = count_change_log(clp)
    summary["counted_from_change_log"] = counted
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    print(f"change log (draft, copy to /mnt/project-files/change-log/): {clp}")
    print(json.dumps(counted))
    print(json.dumps(summary, indent=1, default=str))
    print(f"plan: {pp}\napply only after approval: --apply {out} --confirm {summary['plan_sha256']}")


def _write(conn, changes, side):
    """Check every row still holds the other side's values, then write ``side``
    ('after' to apply, 'before' to undo) in one transaction, then check again."""
    from psycopg2.extras import execute_values
    other = "before" if side == "after" else "after"
    cur = conn.cursor()
    ids = [x["id"] for x in changes]
    cols = sorted(COLUMNS)
    cur.execute(f"SELECT id, {', '.join(cols)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: dict(zip(cols, r[1:])) for r in cur.fetchall()}
    drift = [x["id"] for x in changes if x["id"] not in now or any(
        _norm(now[x["id"]][k]) != _norm(v) for k, v in x[other].items())]
    if drift:
        conn.rollback()
        sys.exit(f"ABORT: {len(drift)} rows no longer hold the expected values (first: {drift[:10]}). Nothing written.")
    vals = [(x["id"], x[side]["sp500_return"], x[side]["alpha"]) for x in changes]
    execute_values(cur, "UPDATE predictions p SET sp500_return = v.s::double precision, alpha = v.a::double precision "
                        "FROM (VALUES %s) AS v(id, s, a) WHERE p.id = v.id::bigint", vals, page_size=5000)
    cur.execute(f"SELECT id, {', '.join(cols)} FROM predictions WHERE id = ANY(%s)", (ids,))
    now = {r[0]: dict(zip(cols, r[1:])) for r in cur.fetchall()}
    bad = [x["id"] for x in changes if any(_norm(now[x["id"]][k]) != _norm(v) for k, v in x[side].items())]
    if bad:
        conn.rollback()
        sys.exit(f"ABORT: after-check failed on {len(bad)} rows (first: {bad[:10]}). Rolled back, nothing written.")
    return len(changes)


def apply(run_dir, confirm, approved_by=None):
    pp = os.path.join(run_dir, "plan.json.gz")
    sha = sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}); it is what the owner approved.")
    if not approved_by:
        sys.exit("--approved-by must name the owner's approval message (it goes into the change log).")
    logs = sorted(f for f in os.listdir(run_dir) if f.endswith(f"_{FIX_NAME}.jsonl"))
    if not logs:
        sys.exit("No change log in the run folder: re-run the dry run first. Nothing written.")
    with gzip.open(pp, "rt") as fh:
        plan = json.load(fh)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(run_dir, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:   # backup BEFORE the write; the drift check proves it holds today's values
        json.dump({"plan_sha256": sha, "written_utc": ts, "changes": plan["changes"]}, fh, default=str)
    conn = connect(readonly=False)
    n = _write(conn, plan["changes"], "after")
    conn.commit()
    at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    append_change_log(os.path.join(run_dir, logs[-1]),
                      change_log_lines(plan["changes"], at=at, approved_by=approved_by, commit=_commit()))
    print(f"applied {n} row updates from plan {sha[:12]}; backup {bp} (sha256 {sha256_file(bp)})")
    print(f"undo: python scripts/spy_return_refill.py --undo {bp} --confirm-undo")


def undo(backup, really):
    with gzip.open(backup, "rt") as fh:
        b = json.load(fh)
    print(f"backup holds {len(b['changes'])} changes from plan {b['plan_sha256'][:12]}")
    conn = connect(readonly=not really)
    if not really:
        cur = conn.cursor()
        ids = [x["id"] for x in b["changes"]]
        cur.execute("SELECT id, sp500_return, alpha FROM predictions WHERE id = ANY(%s)", (ids,))
        now = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
        ok = sum(1 for x in b["changes"] if now.get(x["id"]) is not None and
                 (_norm(now[x["id"]][0]), _norm(now[x["id"]][1])) == (_norm(x["after"]["sp500_return"]), _norm(x["after"]["alpha"])))
        print(f"dry run: {ok} of {len(ids)} rows hold the applied values and would be put back. Add --confirm-undo.")
        return
    n = _write(conn, b["changes"], "before")
    conn.commit()
    print(f"undone: {n} row updates put back")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="dry run: folder for the plan and reports")
    ap.add_argument("--apply", metavar="RUN_DIR")
    ap.add_argument("--confirm")
    ap.add_argument("--approved-by", help="id of the owner's approval message, for the change log")
    ap.add_argument("--undo", metavar="BACKUP")
    ap.add_argument("--confirm-undo", action="store_true")
    a = ap.parse_args()
    if a.apply:
        apply(a.apply, a.confirm, a.approved_by)
    elif a.undo:
        undo(a.undo, a.confirm_undo)
    elif a.out:
        dry_run(a.out)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
