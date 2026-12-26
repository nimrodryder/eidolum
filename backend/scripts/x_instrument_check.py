"""Read-only: which stored X calls would the instrument gate hold?

Runs services/x_instrument_gate.check_x_instrument over an EXPORT FILE of X
rows (one JSON object per line, the shape of the 2026-12-23 export
x-forecast-check/export/x_rows.jsonl: id, ticker, target_price,
entry_price, outcome, source_verbatim_quote/exact_quote, ...). The stored
entry_price is the price the evaluator used, so it stands in for the stock
price. No database connection, no writes.

    python3 scripts/x_instrument_check.py x_rows.jsonl --csv held.csv

Prints counts; the CSV lists every held row with its signals. Changing the
rows themselves (hide + unscore the old ones) is a separate, approved step.
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from services.x_instrument_gate import check_x_instrument  # noqa: E402

SCORED = ("hit", "near", "miss")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export", help="JSONL export of X rows")
    ap.add_argument("--csv", help="write held rows here")
    a = ap.parse_args(argv)

    rows = [json.loads(line) for line in open(a.export, encoding="utf-8") if line.strip()]
    held = []
    for r in rows:
        body = r.get("source_verbatim_quote") or r.get("exact_quote") or ""
        g = check_x_instrument(r.get("ticker"), body, r.get("target_price"),
                               r.get("entry_price"))
        if g.hold:
            held.append((r, g))

    priced = [(r, g) for r, g in held if r.get("entry_price")]
    scored = [(r, g) for r, g in priced if r.get("outcome") in SCORED]
    print(f"rows read:                      {len(rows)}")
    print(f"held by the gate:               {len(held)}")
    print(f"  priced as the stock:          {len(priced)}")
    print(f"    scored (hit/near/miss):     {len(scored)}  "
          f"{dict(collections.Counter(r['outcome'] for r, _ in scored))}")
    print(f"    already hidden by symbol:   {sum(1 for r, _ in scored if r.get('is_ambiguous_symbol'))}")
    print(f"  no stock price (not scored):  {len(held) - len(priced)}")
    print("top tickers priced as stock:   "
          + ", ".join(f"{t} {n}" for t, n in
                      collections.Counter(r["ticker"] for r, _ in priced).most_common(12)))

    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["id", "ticker", "stock_price_stored", "target_price", "outcome",
                        "is_ambiguous_symbol", "evaluation_deferred", "priced_as_stock",
                        "signals", "detail", "post_start"])
            for r, g in held:
                body = r.get("source_verbatim_quote") or r.get("exact_quote") or ""
                w.writerow([r.get("id"), r.get("ticker"), r.get("entry_price"),
                            r.get("target_price"), r.get("outcome"),
                            r.get("is_ambiguous_symbol"), r.get("evaluation_deferred"),
                            bool(r.get("entry_price")), ";".join(g.signals), g.detail,
                            body[:200].replace("\n", " ")])
        print(f"wrote {a.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
