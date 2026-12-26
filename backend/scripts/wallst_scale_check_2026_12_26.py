"""Files-only check of a wallst_direction_check plan (run7, 2026-12-26).

No database. Reads RUN/plan.csv.gz and RUN/plan_direction.json.gz and asks,
for every planned row that rebuilt a verdict:

  Does the call's own target agree with OUR rebuilt entry price, or with the
  entry price the row already stores?

The rebuild converts stored bars to the call date's price scale with the split
table. A split the table lists but the bars never show (a wrong record, or a
ticker later used by another company) puts our entry off by the split factor,
and the verdict is then rebuilt at the wrong scale. Example from run7: COL
217726, stored entry 80.48 (Rockwell Collins, 2016), target 103, our entry
8.05: the target is dropped as 12x away and the call scored on direction only.

A row is held (written to the skip list) when our entry and the stored entry
differ by more than 1.5x AND the target sits more than 2x closer (in log
distance) to the stored entry than to ours. Rows without a target are left in:
their verdict depends only on the move, which is the same at either scale.

Also counts the rows the plan cannot rebuild (holds "cannot_rebuild:*"), so a
proposal for them can say how many show a direction that contradicts the
rating and how many carry a counted verdict.

Usage:
  python3 scripts/wallst_scale_check_2026_12_26.py --run ~/eidolum-ops/wallst-direction/run7 --out OUTDIR
Writes OUTDIR/skip_ids.txt, OUTDIR/scale_check.json, OUTDIR/flagged.csv,
OUTDIR/planned_sample.csv (12 planned rows per group, seed 7).
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import os
import random
import re
from collections import Counter, defaultdict

SCRIPT_VERSION = "2026-12-26.6"
SIDE_TOL = 0.03         # a target within 3% of the entry counts as on either side
SCALE_GAP = 1.2          # our entry vs stored entry, either way (.6: was 1.5; WCN 262915 at 1.39x was off scale)
FIT_FACTOR = 2.0         # the target must fit the stored entry this much better
SCORED = ("hit", "near", "miss", "correct", "incorrect")
_MONEY = r"\$([0-9][0-9,]*\.?[0-9]*)"
_TARGET_FORM = re.compile(r"entry " + _MONEY + r", ended at " + _MONEY)
_DIRECTION_FORM = re.compile(r" at " + _MONEY + r", stock moved to " + _MONEY)


def _num(x):
    try:
        v = float(str(x).replace(",", ""))
        return v if v > 0 and math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def summary_prices(text):
    """(entry, exit) from a sentence built by historical_evaluator._build_summary."""
    if not text:
        return None, None
    m = _TARGET_FORM.search(text) or _DIRECTION_FORM.search(text)
    return (_num(m.group(1)), _num(m.group(2))) if m else (None, None)


def _side_ok(target, entry, direction):
    """Is the target on the side of the entry that the call's direction implies?"""
    if direction == "bullish":
        return target >= entry * (1 - SIDE_TOL)
    if direction == "bearish":
        return target <= entry * (1 + SIDE_TOL)
    return None


def judge(target, stored, ours, direction=None):
    """'held' / 'ours_fits' / 'same_scale' / 'unclear_both' / 'no_target' / 'no_price' for one row.

    Two signs, in this order (run7 lesson, 12-26):
    1. side: a Buy whose target is above OUR entry but below the stored one
       points to our scale (and the other way round points to the stored one);
    2. distance: when the side says nothing (both or neither side right), the
       target must sit more than 2x closer (log) to one entry.
    """
    if not stored or not ours:
        return "no_price"
    if max(ours / stored, stored / ours) <= SCALE_GAP:
        return "same_scale"
    if not target:
        return "no_target"
    so, ss = _side_ok(target, ours, direction), _side_ok(target, stored, direction)
    if so is not None and so != ss:
        return "ours_fits" if so else "held"
    d_ours, d_stored = abs(math.log(target / ours)), abs(math.log(target / stored))
    if d_ours - d_stored > math.log(FIT_FACTOR):
        return "held"
    return "ours_fits" if d_stored - d_ours > math.log(FIT_FACTOR) else "unclear_both"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def run(run_dir, out, plan_path=None, csv_path=None):
    """plan_path: a plan whose 'after' carries the rebuilt sentence (default
    RUN/plan_direction.json.gz; for the written plan c2c7f949 that is
    run6-summary/summary_plan.json.gz). csv_path: default RUN/plan.csv.gz."""
    run_dir = os.path.expanduser(run_dir)
    os.makedirs(out, exist_ok=True)
    pp = os.path.expanduser(plan_path) if plan_path else os.path.join(run_dir, "plan_direction.json.gz")
    with gzip.open(pp, "rt") as fh:
        plan = json.load(fh)
    cp = os.path.expanduser(csv_path) if csv_path else os.path.join(run_dir, "plan.csv.gz")
    with gzip.open(cp, "rt", newline="") as fh:
        rows = {int(r["id"]): r for r in csv.DictReader(fh)}

    verdicts, by_group, flagged, planned = Counter(), defaultdict(Counter), [], defaultdict(list)
    direction_from_csv = 0
    unclear = []
    for c in plan["changes"]:
        r = rows.get(int(c["id"]), {})
        g = c.get("group", "main")
        if "outcome" not in c["after"]:                      # direction-only change: no rebuilt prices
            by_group[g]["direction_only"] += 1
            continue
        ours, ours_exit = summary_prices(c["after"].get("evaluation_summary"))
        # The written plan's summary file (run6-summary) carries no direction:
        # take the plan.csv's new_direction then, and stop if neither has one,
        # so the side rule can never be skipped silently (12-26 .4 lesson).
        direction = c["after"].get("direction") or r.get("new_direction") or c["before"].get("direction")
        if not c["after"].get("direction"):
            direction_from_csv += 1
        if direction not in ("bullish", "bearish", "neutral"):
            raise SystemExit(f"row {c['id']}: no direction in the plan or the csv ({direction!r}); "
                             "the side rule cannot run. Stopped, nothing written.")
        v = judge(_num(r.get("target")), _num(r.get("entry")), ours, direction)
        verdicts[v] += 1
        by_group[g][v] += 1
        line = {"id": c["id"], "ticker": r.get("ticker"), "group": g,
                "dir": f"{c['before'].get('direction') or r.get('old_direction')}>{direction}",
                "outcome": (f"{r['old_outcome']}>{r.get('new_outcome')}" if r.get("new_outcome")
                            else f"{c['before'].get('outcome')}>{c['after'].get('outcome')}"),
                "target": r.get("target"), "stored_entry": r.get("entry"), "our_entry": ours, "our_exit": ours_exit,
                "return": f"{c['before'].get('actual_return')}>{c['after'].get('actual_return')}",
                "check": v, "context": (r.get("context") or "")[:110]}
        if v == "held":
            flagged.append(line)
        elif v in ("no_target", "unclear_both"):
            # the two entries differ >1.5x and nothing tells which scale is right
            # (Yahoo sample 12-26: CECO no target, MG/WCN unclear were off scale)
            unclear.append(c["id"])
        planned[g].append(line)

    skip = sorted(x["id"] for x in flagged)
    skip_set = set(skip)
    up = os.path.join(out, "unclear_scale_ids.txt")
    with open(up, "w") as fh:
        fh.write("".join(f"{i}\n" for i in sorted(unclear)))
    sp = os.path.join(out, "skip_ids.txt")
    with open(sp, "w") as fh:
        fh.write("".join(f"{i}\n" for i in skip))

    # rows the plan cannot rebuild
    cb = [r for r in rows.values() if (r.get("hold") or "").startswith("cannot_rebuild")]
    cannot = {"rows": len(cb),
              "by_reason": dict(Counter(r["hold"] for r in cb).most_common()),
              "direction_contradicts_rating": sum(1 for r in cb if r["old_direction"] != r["new_direction"]),
              "direction_matches_rating": sum(1 for r in cb if r["old_direction"] == r["new_direction"]),
              "counted_verdict": sum(1 for r in cb if r["old_outcome"] in SCORED),
              "counted_and_direction_contradicts": sum(1 for r in cb if r["old_outcome"] in SCORED
                                                       and r["old_direction"] != r["new_direction"]),
              "counted_by_outcome": dict(Counter(r["old_outcome"] for r in cb if r["old_outcome"] in SCORED)),
              "by_reason_x_direction": {}}
    byf = defaultdict(Counter)
    for r in cb:
        if r["old_outcome"] in SCORED:
            byf[r.get("forecaster_id")][r["old_outcome"]] += 1
    with open(os.path.join(out, "cannot_rebuild_by_forecaster.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["forecaster_id", "scored", "hit", "near", "miss"])
        for fid, n in sorted(byf.items(), key=lambda x: -sum(x[1].values())):
            w.writerow([fid, sum(n.values()), n["hit"] + n["correct"], n["near"], n["miss"] + n["incorrect"]])
    for r in cb:
        k = f"{r['hold']}|{'contradicts' if r['old_direction'] != r['new_direction'] else 'matches'}" \
            f"|{'counted' if r['old_outcome'] in SCORED else 'not_counted'}"
        cannot["by_reason_x_direction"][k] = cannot["by_reason_x_direction"].get(k, 0) + 1

    flagged_changes = Counter(x["outcome"] for x in flagged)
    res = {"script": SCRIPT_VERSION, "plan_file": pp, "plan_sha256": sha256(pp), "csv_sha256": sha256(cp), "planned_rows": len(plan["changes"]),
           "checked_rebuilt_rows": sum(verdicts.values()), "result": dict(verdicts),
           "direction_not_in_plan_rows": direction_from_csv,
           "held_rows": len(skip), "held_outcome_changes": dict(flagged_changes.most_common()),
           "held_by_group": {g: n["held"] for g, n in by_group.items() if n["held"]},
           "rows_left_to_write": len(plan["changes"]) - len(skip),
           "outcome_changes_left": sum(1 for c in plan["changes"] if c["id"] not in skip_set
                                       and c["after"].get("outcome") not in (None, c["before"].get("outcome"))),
           "by_group": {g: dict(n) for g, n in sorted(by_group.items())},
           "skip_ids_file": sp, "skip_ids_sha256": sha256(sp),
           "unclear_scale_rows": len(unclear), "unclear_scale_file": up, "unclear_scale_sha256": sha256(up),
           "cannot_rebuild": cannot}
    with open(os.path.join(out, "scale_check.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    keys = ["id", "ticker", "group", "dir", "outcome", "target", "stored_entry", "our_entry", "our_exit", "return",
            "check", "context"]
    for name, data in (("flagged.csv", flagged),
                       ("planned_sample.csv", [x for g in sorted(planned)
                                               for x in random.Random(7).sample(planned[g], min(12, len(planned[g])))])):
        with open(os.path.join(out, name), "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(data)
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--plan", help="plan file with the rebuilt sentences (default RUN/plan_direction.json.gz)")
    ap.add_argument("--csv", help="plan.csv.gz with target and stored entry (default RUN/plan.csv.gz)")
    a = ap.parse_args()
    print(json.dumps(run(a.run, os.path.expanduser(a.out), a.plan, a.csv), indent=1))


if __name__ == "__main__":
    main()
