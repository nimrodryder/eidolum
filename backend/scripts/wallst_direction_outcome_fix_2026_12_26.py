"""Fix calls whose direction was changed without their result (2026-12-26).

After the run7 write, two Wall St calls show the rating's direction next to a
result scored under another one:
  126919 SAND: run7 set neutral -> bullish (direction only); the stored "miss"
               was scored as neutral; the stock rose 133%.
  134822 KLAC: the 17:49 Yahoo fix re-scored it as neutral (miss, +196%); run7
               left it out on purpose. Its rating is a Buy.

For each id: the new direction comes from run7/plan.csv.gz (the rating's
direction); entry and exit come from the row's own sentence ("entry $X, ended
at $Y"), checked against its stored return; the live rule (verdict_rule.verdict)
gives the result; the return is re-signed for the new direction; the sentence
keeps its words and gets the mark of the new result. The 13-week row is filled
for the call afterwards (insert only).

  railway run --service Postgres -- python3 scripts/wallst_direction_outcome_fix_2026_12_26.py plan \\
      --ids 126919,134822 --plan-csv RUN7/plan.csv.gz --out OUT          # read-only
  railway run --service Postgres -- python3 scripts/wallst_direction_outcome_fix_2026_12_26.py apply \\
      --out OUT --confirm <plan sha> --max-rows 2 --approved-by <id>
  railway run --service Postgres -- python3 scripts/wallst_direction_outcome_fix_2026_12_26.py undo OUT/backup_<ts>.json.gz \\
      --confirm-undo --approved-by <id>
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import wallst_fix_2026_12_25 as wf  # noqa: E402
from wallst_scale_check_2026_12_26 import summary_prices  # noqa: E402

SCRIPT_VERSION = "2026-12-26.1"
FIX = "wallst-direction-outcome-fix"
MARK = {"hit": "✓", "near": "~", "miss": "✗"}
wf.COLUMNS.setdefault("direction", "text")


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def new_values(r, new_dir):
    """(after dict, None) or (None, reason to hold)."""
    from services.eval_caps import bounded_return
    from services.summary_mark import summary_mark
    from services.verdict_rule import verdict
    entry, exit_ = summary_prices(r["evaluation_summary"])
    if not entry or not exit_:
        return None, "no entry/exit in the sentence"
    raw = (exit_ - entry) / entry * 100
    stored = wf.f(r["actual_return"])
    stored_raw = -stored if r["direction"] == "bearish" else stored
    if stored is None or abs(stored_raw - raw) > 0.5:
        return None, f"sentence move {raw:.2f} does not match the stored return {stored}"
    out, raw_move, _ = verdict(new_dir, entry, exit_, wf.f(r["target_price"]), r["window_days"])
    ret = round(bounded_return(-raw_move if new_dir == "bearish" else raw_move, r["window_days"]), 2)
    after = {"direction": new_dir, "outcome": out}
    if wf._norm(ret) != wf._norm(stored):
        after["actual_return"] = ret
        if r["sp500_return"] is not None:
            after["alpha"] = round(ret - float(r["sp500_return"]), 2)
    text = r["evaluation_summary"].rstrip()
    m = summary_mark(text)
    want = MARK.get(out)
    if m and want and m != want:
        after["evaluation_summary"] = text[:-1] + want
    return after, None


def plan(ids, plan_csv, out):
    out = os.path.expanduser(out)
    os.makedirs(out, exist_ok=True)
    with gzip.open(os.path.expanduser(plan_csv), "rt", newline="") as fh:
        rating = {int(r["id"]): r["new_direction"] for r in csv.DictReader(fh)}
    conn = wf.connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0] != "on":
        sys.exit("session is not read-only; stopping")
    rows = wf.fetch_dicts(cur, """
        SELECT id, UPPER(ticker) AS ticker, direction, outcome, target_price, window_days, actual_return, alpha,
               sp500_return, evaluation_summary FROM predictions WHERE id = ANY(%(ids)s) ORDER BY id""", {"ids": ids})
    conn.rollback()
    conn.close()
    changes, held = [], []
    for r in rows:
        nd = rating.get(r["id"])
        if nd not in ("bullish", "bearish", "neutral"):
            held.append([r["id"], "no rating direction in the plan csv"])
            continue
        after, why = new_values(r, nd)
        if why:
            held.append([r["id"], why])
            continue
        before = {k: (wf.f(r[k]) if k in ("actual_return", "alpha") else r[k]) for k in after}
        changes.append({"id": r["id"], "ticker": r["ticker"], "before": before, "after": after})
    missing = sorted(set(ids) - {r["id"] for r in rows})
    held += [[i, "row missing"] for i in missing]
    pp = os.path.join(out, "plan.json")
    json.dump({"script": SCRIPT_VERSION, "changes": changes, "held": held}, open(pp, "w"), indent=1, default=str)
    res = {"plan_file": pp, "plan_sha256": wf.sha256_file(pp), "changes": changes, "held": held}
    return res


def apply(out, confirm, max_rows, approved_by):
    if not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval message> is required.")
    out = os.path.expanduser(out)
    pp = os.path.join(out, "plan.json")
    sha = wf.sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}); it is what Nimrod approved.")
    p = json.load(open(pp))
    changes = p["changes"]
    if not changes:
        sys.exit("0 rows in the plan; nothing written")
    if len(changes) > max_rows:
        sys.exit(f"{len(changes)} rows, more than the approved --max-rows {max_rows}; nothing written")
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(out, f"backup_{ts}.json.gz")
    conn = wf.connect(readonly=False)
    cur = conn.cursor()
    cur.execute("SELECT prediction_id FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)",
                ([c["id"] for c in changes],))
    had13 = sorted(r[0] for r in cur.fetchall())
    with gzip.open(bp, "wt") as fh:
        json.dump({"plan_sha256": sha, "written_utc": ts, "changes": changes, "had_13w_row": had13}, fh, default=str)
    try:
        n = wf._write(conn, changes, "after")   # checks old values and the sentence mark, after-checks
    except SystemExit:
        conn.rollback()
        raise
    d = os.path.join(out, "change-log")
    os.makedirs(d, exist_ok=True)
    clp = os.path.join(d, f"{FIX}.jsonl")
    at = _now()
    lines = [{"at": at, "fix": FIX, "table": "predictions", "id": c["id"], "field": k, "old": c["before"].get(k),
              "new": v, "reason": "direction set to the rating's without its result; result scored again for "
                                  "the new direction from the call's own entry and exit",
              "script": "backend/scripts/wallst_direction_outcome_fix_2026_12_26.py " + SCRIPT_VERSION,
              "approved_by": approved_by}
             for c in changes for k, v in c["after"].items() if wf._norm(c["before"].get(k)) != wf._norm(v)]
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applying", at, approved_by),
                     lines)
    conn.commit()
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applied", _now(),
                                               approved_by), [])
    fill = None
    ids = [c["id"] for c in changes if c["after"].get("direction") in ("bullish", "bearish")]
    if ids:
        try:
            from wallst_direction_check_2026_12_25 import fill_alpha_13w_for_ids
            fill = fill_alpha_13w_for_ids(ids, commit=True)
        except Exception as e:      # the write is committed; say so
            fill = f"FAILED ({e})"
    wf.log(f"fixed {n} rows; 13-week fill {fill}; backup {bp} (sha256 {wf.sha256_file(bp)}); change log {clp}")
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
        added = [c["id"] for c in b["changes"] if c["id"] not in set(b["had_13w_row"])]
        if added:
            cur.execute("DELETE FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)", (added,))
    except SystemExit:
        conn.rollback()
        raise
    conn.commit()
    wf.log(f"undo: restored {n} rows from {backup}; removed the 13-week rows the fix added ({len(added)})")
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--ids", required=True)
    p.add_argument("--plan-csv", required=True)
    p.add_argument("--out", required=True)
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
        print(json.dumps(plan([int(i) for i in x.ids.split(",")], x.plan_csv, x.out), indent=1, default=str))
    elif x.cmd == "apply":
        apply(x.out, x.confirm, x.max_rows, x.approved_by)
    else:
        undo(x.backup, x.confirm_undo, x.approved_by)


if __name__ == "__main__":
    main()
