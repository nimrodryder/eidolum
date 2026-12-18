"""Who changes record when the 2026-12-18 rule goes live. Read-only.

Builds every forecaster's whole-record block with the new rule
(services/whole_record.py: repeats merged, more than half of calls to rise
beat the S&P 500, lead survives without the best 5%, a year of results) and
compares it with the old rule (every call counted, average above the S&P 500
by any amount: ``verdict()`` with only its four numbers).

Writes <out_dir>/record_changes.csv (every forecaster whose verdict changes,
plus every new "proven") and <out_dir>/summary.json, and prints the summary.

Usage, from backend/ (DATABASE_URL may be the public URL; nothing is written):
  DATABASE_URL=$DATABASE_PUBLIC_URL python3 scripts/whole_record_diff_2026_12_18.py <out_dir>
"""
from __future__ import annotations

import csv
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

FIELDS = ["id", "name", "platform", "old", "new", "reason", "checked_calls",
          "distinct_checked_calls", "accuracy_pct", "distinct_accuracy_pct",
          "up_calls_measured", "distinct_up_calls", "avg_13_week_return_above_sp500_pct",
          "distinct_avg_above_sp500_pct", "up_calls_beat_sp500_pct",
          "above_sp500_without_best_5pct", "measured_span_days"]


def old_verdict(rec: dict) -> str:
    from services.whole_record import verdict
    return verdict(rec["checked_calls"], rec["accuracy_pct"], rec["up_calls_measured"],
                   rec["avg_13_week_return_above_sp500_pct"])


def compare(records: dict, names: dict) -> tuple[list[dict], dict]:
    rows, moves = [], Counter()
    totals = {"old": Counter(), "new": Counter()}
    for fid, rec in records.items():
        old, new = old_verdict(rec), rec["record"]
        totals["old"][old] += 1
        totals["new"][new] += 1
        if old != new:
            moves[f"{old} -> {new}"] += 1
        if old != new or new == "proven":
            name, platform = names.get(fid, ("?", "?"))
            rows.append({"id": fid, "name": name, "platform": platform, "old": old, "new": new,
                         "reason": rec.get("record_reason") or "",
                         **{k: rec.get(k) for k in FIELDS[6:]}})
    rows.sort(key=lambda r: (r["old"] == r["new"], r["old"], r["new"], -(r["checked_calls"] or 0)))
    summary = {"forecasters": len(records), "old": dict(totals["old"]), "new": dict(totals["new"]),
               "changes": dict(moves),
               "new_reasons_for_lost_proven": dict(Counter(
                   r["reason"] for r in rows if r["old"] == "proven" and r["new"] != "proven"))}
    return rows, summary


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    out = argv[0]
    os.makedirs(out, exist_ok=True)
    from sqlalchemy import text as sql_text
    from database import BgSessionLocal
    from services import whole_record as wr

    db = BgSessionLocal()
    try:
        db.execute(sql_text("SET statement_timeout = '600000'"))   # read-only, off the app
        records = wr._build(db)
        names = {int(r[0]): (r[1], r[2]) for r in db.execute(sql_text(
            "SELECT id, name, platform FROM forecasters")).fetchall()}
    finally:
        db.rollback()
        db.close()
    rows, summary = compare(records, names)
    with open(os.path.join(out, "record_changes.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
