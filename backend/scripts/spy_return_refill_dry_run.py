"""How the stored S&P 500 figures change with real SPY closes. Read-only.

Until 2026-12 the evaluator stored predictions.sp500_return (and alpha from
it) using a fixed ~10%/year estimate. This compares every scored up/down
call's stored figure with the real SPY return over the same dates and
reports how many calls flip between beating and trailing the index, and
how many stored rows carry the fixed estimate. It writes nothing to the
database; a refill is a separate step that needs the owner's approval.

Writes <out_dir>/changes.csv (rows whose beat/trail flips) and
<out_dir>/summary.json, and prints the summary.

Usage, from backend/ (DATABASE_URL may be the public URL):
  DATABASE_URL=$DATABASE_PUBLIC_URL python3 scripts/spy_return_refill_dry_run.py <out_dir>
"""
from __future__ import annotations

import csv
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

QUERY = """
SELECT id, forecaster_id, direction, prediction_date, evaluation_date,
       actual_return, sp500_return, alpha
FROM predictions
WHERE direction IN ('bullish', 'bearish')
  AND outcome IN ('hit', 'near', 'miss', 'correct', 'incorrect')
  AND actual_return IS NOT NULL
  AND prediction_date IS NOT NULL AND evaluation_date IS NOT NULL
"""


def fixed_estimate(days: int) -> float:
    """The old constant, kept here only to recognise rows that carry it."""
    return round(((1 + 0.00038) ** max(days, 0) - 1) * 100, 2)


def main(out_dir: str) -> None:
    from sqlalchemy import text
    from database import BgSessionLocal
    from jobs.historical_evaluator import _calc_spy_return
    from services.call_alpha import call_alpha

    os.makedirs(out_dir, exist_ok=True)
    db = BgSessionLocal()
    try:
        db.execute(text("SET TRANSACTION READ ONLY"))
        rows = db.execute(text(QUERY)).fetchall()
    finally:
        db.close()

    c = Counter()
    changes = []
    for r in rows:
        c["calls"] += 1
        d1 = r.prediction_date.date() if hasattr(r.prediction_date, "date") else r.prediction_date
        d2 = r.evaluation_date.date() if hasattr(r.evaluation_date, "date") else r.evaluation_date
        stored = float(r.sp500_return) if r.sp500_return is not None else None
        if stored is not None and abs(stored - fixed_estimate((d2 - d1).days)) < 0.011:
            c["stored_is_fixed_estimate"] += 1
        real = _calc_spy_return(d1, d2)
        if real is None:
            c["no_real_spy_price"] += 1
            continue
        old_alpha = float(r.alpha) if r.alpha is not None else None
        new_alpha = call_alpha(r.direction, r.actual_return, real)
        if old_alpha is None:
            c["no_stored_alpha"] += 1
            continue
        c["compared"] += 1
        if (old_alpha > 0) != (new_alpha > 0):
            c["flips"] += 1
            c["flips_to_beat" if new_alpha > 0 else "flips_to_trail"] += 1
            changes.append([r.id, r.forecaster_id, r.direction, d1, d2, stored, real, old_alpha, new_alpha])

    with open(os.path.join(out_dir, "changes.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "forecaster_id", "direction", "prediction_date", "evaluation_date",
                    "stored_sp500_return", "real_sp500_return", "stored_alpha", "new_alpha"])
        w.writerows(changes)
    summary = dict(c)
    if c["compared"]:
        summary["flip_pct"] = round(100 * c["flips"] / c["compared"], 1)
    with open(os.path.join(out_dir, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
