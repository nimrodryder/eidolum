"""Why do some stored Wall St verdicts not rebuild from our prices? (read-only)

Dry run 6 of wallst_direction_check (2026-12-26, plan c2c7f949) held 1,739
rows as ``rebuild_old_differs_from_stored``: rebuilding the STORED verdict
with the STORED direction and the old target rule, from price_bars, gives
another outcome than the one stored. Before any of them is changed we need
to know why. This script tests the candidate causes row by row; it writes
nothing to the database (read-only session) and only reads the ids the run
held.

Per row it records:
  replay_stored   - verdict from the row's OWN stored entry and return
                    (verdict_rule.replay_from_stored). Equal to the stored
                    outcome = the verdict is consistent with what the row
                    stores, so the difference is in the PRICES (entry/exit).
  entry_gap_pct   - stored entry_price vs our call-date close (call scale).
  summary_entry   - the entry written in evaluation_summary at scoring time,
                    and its gap to our close (the March hypothesis: the
                    evaluator scored with the prior target as the entry).
  return_gap_pts  - stored actual_return vs our rebuilt move (signed the
                    stored way).
  exit_day_gap    - days between evaluation_date and the bar we used.
  verdict_with_stored_entry - our exit, the stored entry: does that alone
                    give the stored outcome?
and a cause bucket (first that fits):
  entry_differs_and_explains  - stored entry is >2% from our close AND our
                                exit with the stored entry gives the stored
                                outcome
  summary_entry_explains      - same with the summary's entry
  return_differs              - stored return >1 pt from our move, entry fine
  rule_or_threshold           - entry and return match within tolerance (the
                                rule itself, e.g. tolerance bands, differs)
  no_bars / needs_review      - our rebuild could not run

Usage (from backend/, on the PC, read-only launcher):
  python3 scripts/wallst_rebuild_differs_check_2026_12_26.py --plan RUN6/plan.csv.gz --out DIR
  python3 scripts/wallst_rebuild_differs_check_2026_12_26.py --plan RUN6/plan.csv.gz --files-only
Outputs DIR/summary.json and DIR/sample.csv (40 random held rows, seed 20261226).
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import gzip
import json
import os
import random
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import wallst_fix_2026_12_25 as wf          # noqa: E402
from services import verdict_rule as vr      # noqa: E402

SCRIPT_VERSION = "2026-12-26.1"
HOLD = "rebuild_old_differs_from_stored"
ENTRY_IN_SUMMARY = re.compile(r"entry \$([\d,]+(?:\.\d+)?)")
ENTRY_TOL = 0.02        # 2%
RETURN_TOL = 1.0        # 1 percentage point
SAMPLE_N = 40
SEED = 20261226


@contextlib.contextmanager
def old_target_rule():
    prev = os.environ.get("WRONG_SIDE_TARGET_RULE")
    os.environ["WRONG_SIDE_TARGET_RULE"] = "far"
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop("WRONG_SIDE_TARGET_RULE", None)
        else:
            os.environ["WRONG_SIDE_TARGET_RULE"] = prev


def read_held_ids(plan_path: str) -> list[int]:
    with gzip.open(plan_path, "rt", newline="") as fh:
        rd = csv.DictReader(fh)
        if "hold" not in (rd.fieldnames or []) or "id" not in rd.fieldnames:
            sys.exit(f"{plan_path}: not a wallst_direction_check plan.csv.gz (no id/hold columns)")
        ids = [int(r["id"]) for r in rd if r["hold"] == HOLD]
    if not ids:
        sys.exit(f"{plan_path}: no rows held as {HOLD}")
    return sorted(set(ids))


def gap(a, b):
    if a is None or b is None or not b:
        return None
    return round((a / b - 1) * 100, 2)


def classify(row: dict, series, splits: dict) -> dict:
    """Test the causes for one held row. ``series``/``splits`` as rescore_from_bars."""
    d, tg, w = row["direction"], wf.f(row["target_price"]), row["window_days"]
    stored_entry, stored_ret, stored_out = wf.f(row["entry_price"]), wf.f(row["actual_return"]), row["outcome"]
    m = ENTRY_IN_SUMMARY.search(row.get("evaluation_summary") or "")
    summ_entry = float(m.group(1).replace(",", "")) if m else None
    out = {"id": row["id"], "ticker": row["ticker"], "direction": d, "stored_outcome": stored_out,
           "target": tg, "stored_entry": stored_entry, "summary_entry": summ_entry, "stored_return": stored_ret,
           "prediction_date": str(row["prediction_date"])[:10], "evaluation_date": str(row["evaluation_date"])[:10],
           "evaluated_at": str(row.get("evaluated_at"))[:10]}
    with old_target_rule():
        if stored_entry and stored_ret is not None:
            out["replay_stored"] = vr.replay_from_stored(d, stored_entry, stored_ret, tg, w)
        if series is None:
            out["bucket"] = "no_bars"
            return out
        res = vr.rescore_from_bars(direction=d, call_date=row["prediction_date"].date()
                                   if hasattr(row["prediction_date"], "date") else row["prediction_date"],
                                   eval_date=row["evaluation_date"].date()
                                   if hasattr(row["evaluation_date"], "date") else row["evaluation_date"],
                                   target=tg, window_days=w, series=series, splits=splits)
        if res["status"] != "ok":
            out["bucket"] = "needs_review:" + res["reason"].split(":")[0]
            return out
        out["rebuilt_outcome"], out["our_entry"], out["our_exit"] = res["outcome"], res["entry"], res["exit"]
        our_ret = -res["raw_move"] if d == "bearish" else res["raw_move"]
        out["our_return"] = our_ret
        out["entry_gap_pct"] = gap(stored_entry, res["entry"])
        out["summary_entry_gap_pct"] = gap(summ_entry, res["entry"])
        out["return_gap_pts"] = None if stored_ret is None else round(stored_ret - our_ret, 2)
        e1 = series.closest(out_eval := (row["evaluation_date"].date() if hasattr(row["evaluation_date"], "date")
                                         else row["evaluation_date"]))
        out["exit_day_gap"] = (e1[0] - out_eval).days if e1 else None
        if stored_entry:
            out["verdict_with_stored_entry"] = vr.verdict(d, stored_entry, res["exit"], tg, w)[0]
        if summ_entry:
            out["verdict_with_summary_entry"] = vr.verdict(d, summ_entry, res["exit"], tg, w)[0]
    eg, rg = out["entry_gap_pct"], out["return_gap_pts"]
    if eg is not None and abs(eg) > ENTRY_TOL * 100 and out.get("verdict_with_stored_entry") == stored_out:
        out["bucket"] = "entry_differs_and_explains"
    elif (out["summary_entry_gap_pct"] is not None and abs(out["summary_entry_gap_pct"]) > ENTRY_TOL * 100
          and out.get("verdict_with_summary_entry") == stored_out):
        out["bucket"] = "summary_entry_explains"
    elif rg is not None and abs(rg) > RETURN_TOL:
        out["bucket"] = "return_differs"
    else:
        out["bucket"] = "rule_or_threshold"
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan", required=True, help="plan.csv.gz of the wallst_direction_check run")
    ap.add_argument("--out", help="output folder")
    ap.add_argument("--files-only", action="store_true", help="check the plan file only, no database")
    a = ap.parse_args()
    ids = read_held_ids(a.plan)
    wf.log(f"{len(ids)} held ids read from {a.plan} (sha256 {wf.sha256_file(a.plan)[:16]})")
    if a.files_only:
        print(json.dumps({"files_only": True, "held_ids": len(ids), "plan_sha256": wf.sha256_file(a.plan)}))
        return
    if not a.out:
        sys.exit("--out is required")
    os.makedirs(a.out, exist_ok=True)
    conn = wf.connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SHOW transaction_read_only")
    ro = cur.fetchone()[0]
    if ro != "on":
        sys.exit("session is not read-only; stopping")
    rows = wf.fetch_dicts(cur, """
        SELECT id, UPPER(ticker) AS ticker, direction, outcome, target_price, entry_price, actual_return,
               window_days, prediction_date, evaluation_date, evaluated_at, evaluation_summary
        FROM predictions WHERE id = ANY(%(ids)s)""", {"ids": ids})
    series = wf.load_bars(cur, {r["ticker"] for r in rows})
    splits = wf.load_splits(cur)
    conn.rollback()
    conn.close()
    res = [classify(r, series.get(r["ticker"]), splits.get(r["ticker"], {})) for r in rows]
    by_bucket = Counter(x["bucket"] for x in res)
    summary = {
        "script": SCRIPT_VERSION, "read_only_session": ro, "plan_sha256": wf.sha256_file(a.plan),
        "held_ids": len(ids), "rows_found": len(rows),
        "buckets": dict(by_bucket),
        "replay_stored_matches_stored": f'{sum(1 for x in res if x.get("replay_stored") == x["stored_outcome"])}'
                                        f'/{sum(1 for x in res if "replay_stored" in x)}',
        "stored_to_rebuilt": dict(Counter(f'{x["stored_outcome"]}->{x.get("rebuilt_outcome")}' for x in res
                                          if x.get("rebuilt_outcome"))),
        "has_summary_entry": sum(1 for x in res if x["summary_entry"] is not None),
        "summary_entry_equals_stored_entry": sum(1 for x in res if x["summary_entry"] and x["stored_entry"]
                                                 and abs(x["summary_entry"] / x["stored_entry"] - 1) <= 0.005),
        "entry_gap_over_2pct": sum(1 for x in res if x.get("entry_gap_pct") is not None
                                   and abs(x["entry_gap_pct"]) > 2),
        "return_gap_over_1pt": sum(1 for x in res if x.get("return_gap_pts") is not None
                                   and abs(x["return_gap_pts"]) > 1),
        "exit_day_gap": dict(Counter(str(x.get("exit_day_gap")) for x in res if "exit_day_gap" in x)),
        "evaluated_at_month": dict(sorted(Counter(x["evaluated_at"][:7] for x in res).items())),
    }
    with open(os.path.join(a.out, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    keys = ["id", "ticker", "direction", "stored_outcome", "rebuilt_outcome", "replay_stored", "bucket", "target",
            "stored_entry", "summary_entry", "our_entry", "our_exit", "entry_gap_pct", "summary_entry_gap_pct",
            "stored_return", "our_return", "return_gap_pts", "exit_day_gap", "verdict_with_stored_entry",
            "verdict_with_summary_entry", "prediction_date", "evaluation_date", "evaluated_at"]
    pick = random.Random(SEED).sample(res, min(SAMPLE_N, len(res)))
    with open(os.path.join(a.out, "sample.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(pick, key=lambda x: x["id"]))
    with gzip.open(os.path.join(a.out, "all_rows.csv.gz"), "wt", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(res)
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
