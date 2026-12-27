#!/usr/bin/env python3
"""Rewrite the summary sentence of the calls plan c2c7f949 re-scored (12-26).

The write of plan c2c7f949 (scripts/wallst_direction_check_2026_12_25.py,
applied 2026-12-26 15:39Z) gave 698 Wall St calls the direction of their own
rating and changed 660 results, but left each row's evaluation_summary as it
was. The public API (/api/forecaster/{id}, predictions list) returns that
sentence next to the result, so 578 rows showed "✓" beside a miss or "✗"
beside a hit. The site and the plug-in do not show the sentence (the plug-in
drops the key: mcp shape.FORBIDDEN_KEYS).

This script changes ONLY evaluation_summary, never a result. For every
scored call of the applied plan it
  1. checks the row still holds the direction, result and return the plan
     wrote (else: held, changed_since_write);
  2. rebuilds the verdict from price_bars with the stored direction
     (services/verdict_rule.rescore_from_bars, the plan's own path) and
     holds the row unless the rebuilt result and return equal the stored ones;
  3. writes the sentence jobs/historical_evaluator._build_summary makes from
     those numbers, where it differs from the stored one.

Usage (on the PC, from backend/ of a checkout that has this script):
  # dry run, read-only session: summary.json, sample.csv, summary_plan.json.gz
  railway run --service Postgres -- python scripts/wallst_summary_fix_2026_12_26.py plan \\
      --from ~/eidolum-ops/wallst-direction/run6 --out ~/eidolum-ops/wallst-direction/run6-summary
  # write, ONLY with Nimrod's typed approval: the dry run, then the write of
  # exactly that plan, in one go; stops if more rows than --max-rows
  railway run --service Postgres -- python scripts/wallst_summary_fix_2026_12_26.py run \\
      --from RUN6 --out OUT --max-rows 668 --approved-by <id>
  # undo (its own typed approval); without --confirm-undo it only checks
  railway run --service Postgres -- python scripts/wallst_summary_fix_2026_12_26.py undo OUT/backup_<ts>.json.gz \\
      [--confirm-undo --approved-by <id>]

Undo order: undo this fix BEFORE an undo of plan c2c7f949 itself; the shared
writer refuses to put back an old result next to a sentence that contradicts it.

Environment: DATABASE_PUBLIC_URL (else DATABASE_URL; never printed).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import json
import os
import random
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import wallst_fix_2026_12_25 as wf               # noqa: E402
from services import verdict_rule as vr          # noqa: E402
from services.summary_mark import mark_conflicts  # noqa: E402

SCRIPT_VERSION = "2026-12-26.1"
FIX = "wallst-summary"
PLAN_PREFIX = "c2c7f949"            # the applied plan whose rows this fixes
REASON = ("Summary sentence rebuilt from the call's stored numbers after its direction and result were "
          "corrected (plan c2c7f949, 2026-12-26); the result itself is unchanged.")
RET_TOL = 0.011


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def load_written(run_dir):
    """The scored rows the applied plan wrote, with the values it wrote."""
    pp = os.path.join(os.path.expanduser(run_dir), "plan_direction.json.gz")
    sha = wf.sha256_file(pp)
    if not sha.startswith(PLAN_PREFIX):
        sys.exit(f"{pp} has sha {sha[:12]}, not plan {PLAN_PREFIX}; stopping")
    with gzip.open(pp, "rt") as fh:
        plan = json.load(fh)
    return sha, {c["id"]: c["after"] for c in plan["changes"] if c["kind"] == "direction_rating"}


def build(cur, written):
    from jobs.historical_evaluator import _build_summary
    from services.eval_caps import bounded_return
    rows = wf.fetch_dicts(cur, """
        SELECT id, UPPER(ticker) AS ticker, direction, outcome, actual_return, target_price, window_days,
               prediction_date::date AS prediction_date, evaluation_date::date AS evaluation_date,
               evaluation_summary
        FROM predictions WHERE id = ANY(%(ids)s)""", {"ids": list(written)})
    series = wf.load_bars(cur, {r["ticker"] for r in rows})
    splits = wf.load_splits(cur)
    lines = []
    for r in sorted(rows, key=lambda x: x["id"]):
        w = written[r["id"]]
        old = r["evaluation_summary"]
        line = {"id": r["id"], "ticker": r["ticker"], "outcome": r["outcome"], "old": old, "new": None,
                "old_mark_conflicts": mark_conflicts(old, r["outcome"]), "hold": ""}
        if (r["direction"] != w["direction"] or r["outcome"] != w["outcome"]
                or wf._norm(wf.f(r["actual_return"])) != wf._norm(w["actual_return"])):
            line["hold"] = "changed_since_write"
        elif series.get(r["ticker"]) is None:
            line["hold"] = "no_bars"
        else:
            res = vr.rescore_from_bars(direction=r["direction"], call_date=r["prediction_date"],
                                       eval_date=r["evaluation_date"], target=wf.f(r["target_price"]),
                                       window_days=r["window_days"], series=series[r["ticker"]],
                                       splits=splits.get(r["ticker"], {}))
            if res["status"] != "ok":
                line["hold"] = "rebuild:" + res.get("reason", res["status"])
            else:
                ret = bounded_return(-res["raw_move"] if r["direction"] == "bearish" else res["raw_move"],
                                     r["window_days"])
                if res["outcome"] != r["outcome"] or abs(ret - wf.f(r["actual_return"])) > RET_TOL:
                    line["hold"] = "rebuild_differs_from_stored"
                else:
                    line["new"] = _build_summary(r["ticker"], r["direction"], r["outcome"], res["entry"],
                                                 res["exit"], res["target_used"], wf.f(r["actual_return"]))
                    if line["new"] == old:
                        line["hold"] = "already_right"
                    elif mark_conflicts(line["new"], r["outcome"]):      # cannot happen; checked anyway
                        line["hold"] = "new_sentence_conflicts"
        lines.append(line)
    missing = sorted(set(written) - {r["id"] for r in rows})
    lines += [{"id": i, "hold": "row_missing", "old": None, "new": None, "old_mark_conflicts": False}
              for i in missing]
    return lines


def plan(run_from, out):
    out = os.path.expanduser(out)
    os.makedirs(out, exist_ok=True)
    src_sha, written = load_written(run_from)
    conn = wf.connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SHOW transaction_read_only")
    ro = cur.fetchone()[0]
    if ro != "on":
        sys.exit(f"session is not read-only ({ro}); stopping")
    started = _now()
    lines = build(cur, written)
    conn.rollback()
    conn.close()
    changes = [{"id": x["id"], "kind": "summary",
                "before": {"outcome": x["outcome"], "evaluation_summary": x["old"]},
                "after": {"outcome": x["outcome"], "evaluation_summary": x["new"]}}
               for x in lines if not x["hold"]]
    pp = os.path.join(out, "summary_plan.json.gz")
    with gzip.open(pp, "wt") as fh:
        json.dump({"script": SCRIPT_VERSION, "source_plan_sha256": src_sha, "changes": changes}, fh,
                  ensure_ascii=False)
    sha = wf.sha256_file(pp)
    held = Counter(x["hold"] for x in lines if x["hold"])
    summ = {"script": SCRIPT_VERSION, "started": started, "finished": _now(), "read_only_session": ro,
            "source_plan_sha256": src_sha, "scored_rows_of_plan": len(written),
            "old_sentence_contradicts_result": sum(1 for x in lines if x["old_mark_conflicts"]),
            "to_write": len(changes),
            "to_write_that_contradicted": sum(1 for x in lines if not x["hold"] and x["old_mark_conflicts"]),
            "held": dict(held),
            "contradicting_left_after_write": sum(1 for x in lines if x["hold"] and x["old_mark_conflicts"]),
            "plan_file": pp, "plan_sha256": sha}
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(summ, fh, indent=1)
    rnd = random.Random(20261226)
    sample = rnd.sample(changes, min(20, len(changes)))
    with open(os.path.join(out, "sample.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "outcome", "old_sentence", "new_sentence"])
        for c in sample:
            w.writerow([c["id"], c["after"]["outcome"], c["before"]["evaluation_summary"],
                        c["after"]["evaluation_summary"]])
    wf.log(json.dumps(summ))
    return summ


def apply(out, confirm, approved_by, max_rows=None):
    out = os.path.expanduser(out)
    if not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval message> is required.")
    pp = os.path.join(out, "summary_plan.json.gz")
    sha = wf.sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}).")
    with gzip.open(pp, "rt") as fh:
        p = json.load(fh)
    if max_rows is not None and len(p["changes"]) > max_rows:
        sys.exit(f"plan has {len(p['changes'])} rows, more than the approved {max_rows}; nothing written")
    if not p["changes"]:
        wf.log("nothing to write")
        return 0
    conn = wf.connect(readonly=False)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(out, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:                 # backup before the write
        json.dump({"plan_sha256": sha, "written_utc": ts, "changes": p["changes"]}, fh, ensure_ascii=False)
    at = _now()
    try:
        n = wf._write(conn, p["changes"], "after")      # checks old values, writes, checks new values
    except SystemExit:
        conn.rollback()
        raise
    clp = os.path.join(out, "change-log", f"{FIX}.jsonl")
    os.makedirs(os.path.dirname(clp), exist_ok=True)
    lines = list(log_lines(p["changes"], at, approved_by))
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applying", at, approved_by),
                     lines)
    conn.commit()
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applied", _now(),
                                               approved_by), [])
    wf.log(f"applied {n} summary sentences from plan {sha[:12]}; backup {bp} (sha256 {wf.sha256_file(bp)}); "
           f"change log {clp}")
    return n


def log_lines(changes, at, approved_by, undo_of=None):
    commit = wf._git_commit() or ("script-sha256:" + wf.sha256_file(__file__)[:12])
    for c in changes:
        old, new = c["before"]["evaluation_summary"], c["after"]["evaluation_summary"]
        if undo_of:
            old, new = new, old
        yield {"at": at, "fix": FIX if not undo_of else FIX + "-undo", "table": "predictions", "id": c["id"],
               "field": "evaluation_summary", "old": old, "new": new,
               "reason": (f"Undo of plan {undo_of[:12]}: " if undo_of else "") + REASON,
               "script": "backend/scripts/wallst_summary_fix_2026_12_26.py " + SCRIPT_VERSION,
               "commit": commit, "approved_by": approved_by}


def undo(backup, really, approved_by):
    backup = os.path.expanduser(backup)
    with gzip.open(backup, "rt") as fh:
        b = json.load(fh)
    if not really:
        conn = wf.connect(readonly=True)
        cur = conn.cursor()
        ids = [c["id"] for c in b["changes"]]
        cur.execute("SELECT id, evaluation_summary FROM predictions WHERE id = ANY(%s)", (ids,))
        now = dict(cur.fetchall())
        ok = sum(1 for c in b["changes"] if now.get(c["id"]) == c["after"]["evaluation_summary"])
        wf.log(f"undo check: {ok} of {len(ids)} rows still hold the written sentence (read only, nothing changed)")
        conn.close()
        return ok
    if not approved_by:
        sys.exit("--approved-by <id> is required with --confirm-undo.")
    conn = wf.connect(readonly=False)
    at = _now()
    try:
        n = wf._write(conn, b["changes"], "before")
    except SystemExit:
        conn.rollback()
        raise
    clp = os.path.join(os.path.dirname(backup), "change-log", f"{FIX}.jsonl")
    os.makedirs(os.path.dirname(clp), exist_ok=True)
    lines = list(log_lines(b["changes"], at, approved_by, undo_of=b["plan_sha256"]))
    wf._append_block(clp, wf.change_log_header(FIX + "-undo", b["plan_sha256"], os.path.basename(backup), lines,
                                               "undoing", at, approved_by), lines)
    conn.commit()
    wf.log(f"undo: put back {n} summary sentences from {backup}")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("plan")
    a1.add_argument("--from", dest="run_from", required=True, help="run folder of plan c2c7f949")
    a1.add_argument("--out", required=True)
    a2 = sub.add_parser("apply")
    a2.add_argument("--out", required=True)
    a2.add_argument("--confirm", required=True)
    a2.add_argument("--approved-by", required=True)
    a3 = sub.add_parser("run", help="dry run, then write exactly that plan (one approval)")
    a3.add_argument("--from", dest="run_from", required=True)
    a3.add_argument("--out", required=True)
    a3.add_argument("--max-rows", type=int, required=True)
    a3.add_argument("--approved-by", required=True)
    a4 = sub.add_parser("undo")
    a4.add_argument("backup")
    a4.add_argument("--confirm-undo", action="store_true")
    a4.add_argument("--approved-by")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        return plan(a.run_from, a.out)
    if a.cmd == "apply":
        return apply(a.out, a.confirm, a.approved_by)
    if a.cmd == "run":
        s = plan(a.run_from, a.out)
        return apply(a.out, s["plan_sha256"], a.approved_by, max_rows=a.max_rows)
    return undo(a.backup, a.confirm_undo, a.approved_by)


if __name__ == "__main__":
    main()
