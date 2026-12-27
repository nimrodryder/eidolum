"""Label Wall St calls we cannot rebuild as "being re-checked" (2026-12-26).

Nimrod (12-26 16:49Z): keep fixing until it is right; for rows that cannot be
fixed reliably, show what is known instead of guessing.

Which rows (files only, from the read-only run7 and the scale checks):
  * run7/plan.csv.gz rows held as "cannot_rebuild:*" (split unclear in the
    bars, a jump no split explains, no price, no bars): their stored verdict
    cannot be checked, and most show a direction that contradicts the rating;
  * --extra rows: "id" lines from a scale-check skip list (the rebuilt price
    scale disagrees with the call's own target), with the plan.csv that holds
    their current values.

What a label does (the site's existing "being re-checked" state, see
services/prediction_visibility.not_rechecking_sql and PredictionBadge.jsx):
  evaluation_deferred = TRUE, evaluation_deferred_reason = 'rechecking:wallst_<why>',
  outcome = 'unresolved' (accuracy counts hit/near/miss only), direction = the
  call's own rating (his pick 12-26 11:18Z: rating wins), evaluation_summary =
  a plain sentence with no right/wrong mark. Its 13-week alpha rows are removed
  (refresh_alpha_13w does not build rows for re-checked calls). Every old value
  is in the backup; undo puts them back.

Usage (WSL, from backend/):
  # files only: the targets file whose sha256 Nimrod approves
  python3 scripts/wallst_recheck_label_2026_12_26.py plan --run7 ~/eidolum-ops/wallst-direction/run7 \\
      --extra ~/eidolum-ops/wallst-direction/run7/scale_check/skip_ids.txt:~/eidolum-ops/wallst-direction/run7/plan.csv.gz \\
      --extra ~/eidolum-ops/wallst-direction/run6/scale_check/skip_ids.txt:~/eidolum-ops/wallst-direction/run6/plan.csv.gz:new \\
      --out ~/eidolum-ops/wallst-direction/label1
  # read-only check against the database (counts, drift, site accuracy before/after)
  railway run --service Postgres -- python3 scripts/wallst_recheck_label_2026_12_26.py check --out OUT
  # write (one approval): checks again inside the write transaction, backup first
  railway run --service Postgres -- python3 scripts/wallst_recheck_label_2026_12_26.py apply --out OUT \\
      --confirm <targets sha256> --max-rows N --approved-by <message id>
  railway run --service Postgres -- python3 scripts/wallst_recheck_label_2026_12_26.py undo OUT/backup_<ts>.json.gz \\
      --confirm-undo --approved-by <message id>
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import wallst_fix_2026_12_25 as wf  # noqa: E402

SCRIPT_VERSION = "2026-12-26.1"
FIX = "wallst-recheck-label"
SCORED = ("hit", "near", "miss", "correct", "incorrect")
wf.COLUMNS.setdefault("direction", "text")
wf.COLUMNS.setdefault("evaluation_deferred", "boolean")
wf.COLUMNS.setdefault("evaluation_deferred_reason", "text")
REASON_TEXT = {
    "split_unclear_in_bars": "a stock split after the call does not show clearly in our price history",
    "unexplained_jump": "our price history has a jump no stock split explains",
    "no_price": "our price history has no price near the call or check date",
    "no_bars": "we hold no price history for this symbol",
    "price_scale": "the call's own target does not fit the price we rebuilt",
}
TARGET_KEYS = ["id", "reason", "expect_direction", "expect_outcome", "new_direction"]


def _read_csv(path):
    with gzip.open(os.path.expanduser(path), "rt", newline="") as fh:
        return {int(r["id"]): r for r in csv.DictReader(fh)}


def build_targets(run7, extras):
    """[(id, reason, expected direction now, expected outcome now, new direction)], files only.
    An extra is SKIP_IDS:PLAN_CSV[:new]; ':new' = the row was already written by
    that plan, so its current values are the plan's new ones."""
    rows = _read_csv(os.path.join(os.path.expanduser(run7), "plan.csv.gz"))
    out = {}
    for i, r in rows.items():
        h = r.get("hold") or ""
        if h.startswith("cannot_rebuild:"):
            out[i] = (i, h.split(":", 1)[1], r["old_direction"], r["old_outcome"], r["new_direction"])
    for spec in extras or []:
        parts = spec.split(":")
        ids_path, csv_path, written = parts[0], parts[1], len(parts) > 2 and parts[2] == "new"
        src = _read_csv(csv_path)
        with open(os.path.expanduser(ids_path)) as fh:
            ids = [int(x) for x in fh.read().split() if x.strip()]
        for i in ids:
            r = src.get(i)
            if r is None:
                sys.exit(f"id {i} from {ids_path} is not in {csv_path}; stopping")
            if i in out:
                continue
            cur_d, cur_o = ((r["new_direction"], r["new_outcome"]) if written
                            else (r["old_direction"], r["old_outcome"]))
            out[i] = (i, "price_scale", cur_d, cur_o, r["new_direction"])
    return [out[k] for k in sorted(out)]


def plan(run7, extras, out):
    out = os.path.expanduser(out)
    os.makedirs(out, exist_ok=True)
    t = build_targets(run7, extras)
    tp = os.path.join(out, "label_targets.csv")
    with open(tp, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(TARGET_KEYS)
        w.writerows(t)
    res = {"script": SCRIPT_VERSION, "targets": len(t), "targets_file": tp, "targets_sha256": wf.sha256_file(tp),
           "by_reason": dict(Counter(x[1] for x in t).most_common()),
           "direction_changes": sum(1 for x in t if x[2] != x[4]),
           "counted_now": sum(1 for x in t if x[3] in SCORED),
           "counted_now_by_outcome": dict(Counter(x[3] for x in t if x[3] in SCORED))}
    json.dump(res, open(os.path.join(out, "plan_summary.json"), "w"), indent=1)
    return res


def load_targets(out, confirm=None):
    tp = os.path.join(os.path.expanduser(out), "label_targets.csv")
    sha = wf.sha256_file(tp)
    if confirm is not None and confirm != sha:
        sys.exit(f"--confirm must be the targets file's sha256 ({sha}); it is what Nimrod approved.")
    with open(tp, newline="") as fh:
        return sha, [dict(r, id=int(r["id"])) for r in csv.DictReader(fh)]


def changes_for(cur, targets):
    """Current values vs the expected ones; returns (changes, held)."""
    ids = [t["id"] for t in targets]
    now = {r["id"]: r for r in wf.fetch_dicts(cur, """
        SELECT id, UPPER(ticker) AS ticker, direction, outcome, evaluation_deferred, evaluation_deferred_reason,
               evaluation_summary FROM predictions WHERE id = ANY(%(ids)s)""", {"ids": ids})}
    changes, held = [], []
    for t in targets:
        r = now.get(t["id"])
        if r is None:
            held.append((t["id"], "row_missing"))
            continue
        if r["direction"] != t["expect_direction"] or r["outcome"] != t["expect_outcome"]:
            held.append((t["id"], "changed_since_plan"))
            continue
        if r["evaluation_deferred"] and (r["evaluation_deferred_reason"] or "").startswith("rechecking"):
            held.append((t["id"], "already_labelled"))
            continue
        why = REASON_TEXT.get(t["reason"], t["reason"])
        changes.append({"id": t["id"], "kind": "recheck_label", "reason": t["reason"],
                        "before": {"direction": r["direction"], "outcome": r["outcome"],
                                   "evaluation_deferred": r["evaluation_deferred"],
                                   "evaluation_deferred_reason": r["evaluation_deferred_reason"],
                                   "evaluation_summary": r["evaluation_summary"]},
                        "after": {"direction": t["new_direction"], "outcome": "unresolved",
                                  "evaluation_deferred": True,
                                  "evaluation_deferred_reason": "rechecking:wallst_" + t["reason"],
                                  "evaluation_summary": f"Being re-checked: {why}, so this call is not scored "
                                                        f"for now."}})
    return changes, held


def impact(cur, changes):
    """Site accuracy and the 30+ accuracy top 20, before and after (visible rows only)."""
    from routers._prediction_filters import hedged_filter_sql
    nocopy = (" AND NOT COALESCE(p.is_duplicate_copy, FALSE)"
              if wf.has_column(cur, "predictions", "is_duplicate_copy") else "")
    rows = wf.fetch_dicts(cur, "SELECT p.id, p.forecaster_id, p.outcome FROM predictions p WHERE TRUE"
                          + hedged_filter_sql("p") + nocopy)
    lab = {c["id"] for c in changes}
    by_f_before, by_f_after = {}, {}
    for r in rows:
        by_f_before.setdefault(r["forecaster_id"], []).append(r["outcome"])
        by_f_after.setdefault(r["forecaster_id"], []).append("unresolved" if r["id"] in lab else r["outcome"])

    def top20(byf):
        sc = [(wf.acc_of(o)[0], f) for f, o in byf.items() if wf.acc_of(o)[1] >= 30]
        return [f for _, f in sorted(sc, key=lambda x: (-x[0], x[1]))[:20]]

    b, a = top20(by_f_before), top20(by_f_after)
    return {"site_accuracy_before": round(wf.acc_of(r["outcome"] for r in rows)[0], 2),
            "site_accuracy_after": round(wf.acc_of("unresolved" if r["id"] in lab else r["outcome"]
                                                   for r in rows)[0], 2),
            "labelled_visible": sum(1 for r in rows if r["id"] in lab),
            "accuracy_top20_kept": len(set(a) & set(b)), "top20_left": sorted(set(b) - set(a)),
            "top20_new": sorted(set(a) - set(b)),
            "forecasters_30plus_before": sum(1 for o in by_f_before.values() if wf.acc_of(o)[1] >= 30),
            "forecasters_30plus_after": sum(1 for o in by_f_after.values() if wf.acc_of(o)[1] >= 30)}


def alpha_rows(cur, ids):
    if not wf.has_column(cur, "prediction_alpha_13w", "prediction_id"):
        return []
    return wf.fetch_dicts(cur, "SELECT * FROM prediction_alpha_13w WHERE prediction_id = ANY(%(ids)s)",
                          {"ids": list(ids)})


def check(out):
    sha, targets = load_targets(out)
    conn = wf.connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0] != "on":
        sys.exit("session is not read-only; stopping")
    changes, held = changes_for(cur, targets)
    res = {"script": SCRIPT_VERSION, "targets_sha256": sha, "targets": len(targets), "would_label": len(changes),
           "held": dict(Counter(h for _, h in held)), "held_ids_first": [i for i, _ in held][:20],
           "direction_changes": sum(1 for c in changes if c["before"]["direction"] != c["after"]["direction"]),
           "counted_now": sum(1 for c in changes if c["before"]["outcome"] in SCORED),
           "alpha13w_rows_to_remove": len(alpha_rows(cur, [c["id"] for c in changes])),
           "impact": impact(cur, changes)}
    conn.rollback()
    conn.close()
    json.dump(res, open(os.path.join(os.path.expanduser(out), "check.json"), "w"), indent=1, default=str)
    return res


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _log_lines(changes, at, approved_by, undo=False):
    for c in changes:
        for k, new in (c["before"] if undo else c["after"]).items():
            old = (c["after"] if undo else c["before"]).get(k)
            if wf._norm(old) != wf._norm(new):
                yield {"at": at, "fix": FIX + ("-undo" if undo else ""), "table": "predictions", "id": c["id"],
                       "field": k, "old": old, "new": new,
                       "reason": "Being re-checked: " + REASON_TEXT.get(c["reason"], c["reason"]),
                       "script": "backend/scripts/wallst_recheck_label_2026_12_26.py " + SCRIPT_VERSION,
                       "approved_by": approved_by}


def apply(out, confirm, max_rows, approved_by):
    if not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval message> is required.")
    out = os.path.expanduser(out)
    sha, targets = load_targets(out, confirm)
    conn = wf.connect(readonly=False)
    cur = conn.cursor()
    changes, held = changes_for(cur, targets)
    if not changes:
        sys.exit("0 rows to label; nothing written")
    if max_rows is None or len(changes) > max_rows:
        conn.rollback()
        sys.exit(f"{len(changes)} rows to label, more than the approved --max-rows {max_rows}; nothing written")
    a13 = alpha_rows(cur, [c["id"] for c in changes])
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(out, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:
        json.dump({"targets_sha256": sha, "written_utc": ts, "held": held, "changes": changes, "alpha13w": a13},
                  fh, default=str)
    try:
        n = wf._write(conn, changes, "after")
        if a13:
            cur.execute("DELETE FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)",
                        ([c["id"] for c in changes],))
            if cur.rowcount != len(a13):
                conn.rollback()
                sys.exit(f"ABORT: deleted {cur.rowcount} 13-week rows, expected {len(a13)}. Rolled back.")
    except SystemExit:
        conn.rollback()
        raise
    d = os.path.join(out, "change-log")
    os.makedirs(d, exist_ok=True)
    clp = os.path.join(d, f"{FIX}.jsonl")
    at = _now()
    lines = list(_log_lines(changes, at, approved_by))
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applying", at, approved_by),
                     lines)
    conn.commit()
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applied", _now(),
                                               approved_by), [])
    wf.log(f"labelled {n} rows, removed {len(a13)} 13-week rows, held {len(held)} "
           f"({dict(Counter(h for _, h in held))}); backup {bp} (sha256 {wf.sha256_file(bp)}); change log {clp}")
    return n


def undo(backup, confirm_undo, approved_by):
    if not confirm_undo or not approved_by:
        sys.exit("undo needs --confirm-undo and --approved-by <id of Nimrod's typed message>")
    with gzip.open(os.path.expanduser(backup), "rt") as fh:
        b = json.load(fh)
    conn = wf.connect(readonly=False)
    cur = conn.cursor()
    try:
        n = wf._write(conn, b["changes"], "before")
        if b["alpha13w"]:
            from psycopg2.extras import execute_values
            cols = list(b["alpha13w"][0].keys())
            execute_values(cur, f"INSERT INTO prediction_alpha_13w ({', '.join(cols)}) VALUES %s",
                           [tuple(r[c] for c in cols) for r in b["alpha13w"]])
    except SystemExit:
        conn.rollback()
        raise
    clp = os.path.join(os.path.dirname(os.path.expanduser(backup)), "change-log", f"{FIX}.jsonl")
    at = _now()
    lines = list(_log_lines(b["changes"], at, approved_by, undo=True))
    wf._append_block(clp, wf.change_log_header(FIX + "-undo", b["targets_sha256"], os.path.basename(backup), lines,
                                               "undone", at, approved_by), lines)
    conn.commit()
    wf.log(f"undo: restored {n} rows and {len(b['alpha13w'])} 13-week rows from {backup}")
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--run7", required=True)
    p.add_argument("--extra", action="append", help="SKIP_IDS:PLAN_CSV[:new]")
    p.add_argument("--out", required=True)
    c = sub.add_parser("check")
    c.add_argument("--out", required=True)
    a = sub.add_parser("apply")
    a.add_argument("--out", required=True)
    a.add_argument("--confirm", required=True)
    a.add_argument("--max-rows", type=int, required=True)
    a.add_argument("--approved-by", required=True)
    u = sub.add_parser("undo")
    u.add_argument("backup")
    u.add_argument("--confirm-undo", action="store_true")
    u.add_argument("--approved-by")
    x = ap.parse_args()
    if x.cmd == "plan":
        print(json.dumps(plan(x.run7, x.extra, x.out), indent=1))
    elif x.cmd == "check":
        print(json.dumps(check(x.out), indent=1, default=str))
    elif x.cmd == "apply":
        apply(x.out, x.confirm, x.max_rows, x.approved_by)
    else:
        undo(x.backup, x.confirm_undo, x.approved_by)


if __name__ == "__main__":
    main()
