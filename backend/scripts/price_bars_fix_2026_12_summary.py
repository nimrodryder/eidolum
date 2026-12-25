#!/usr/bin/env python3
"""Small text summary of a price_bars_fix_2026_12 plan dir (files only, no DB).
Usage: python3 price_bars_fix_2026_12_summary.py PLAN_DIR > summary.txt"""
import csv, json, os, sys
from collections import Counter, defaultdict

d = sys.argv[1]
TONIGHT_FIRST_ID = 785290
print("== bars by date x action ==")
by = defaultdict(Counter); src = Counter()
with open(os.path.join(d, "bars_plan.csv")) as f:
    for r in csv.DictReader(f):
        by[r["bar_date"]][r["action"]] += 1
        if r["action"] in ("update", "move"):
            src[json.loads(r["old"])[5]] += 1
for k in sorted(by):
    print(k, dict(by[k]))
print("old source of updated/moved:", dict(src))

rows = list(csv.DictReader(open(os.path.join(d, "rescore_plan.csv"))))
print("\n== rescore rows by kind ==", dict(Counter(r["kind"] for r in rows)))
for kind in ("scored", "held_not_reproduced", "held_hand_check", "held_ticker"):
    rs = [r for r in rows if r["kind"] == kind]
    print(f"\n-- {kind}: {len(rs)}")
    print(" by source_type:", dict(Counter(r["source_type"] or "?" for r in rs)))
    print(" flips by source:", dict(Counter(f"{r['source_type']}:{r['old_outcome']}->{r['new_outcome']}"
                                          for r in rs if r["old_outcome"] != r["new_outcome"])))
    print(" exit date old->new:", dict(Counter(f"{r['old_exit_date']}" for r in rs).most_common(12)))
    print(" tonight's inserts (id>=785290):", sum(1 for r in rs if int(r["id"]) >= TONIGHT_FIRST_ID))
    ch = [abs(float(r["new_return"]) - float(r["old_return"])) for r in rs if r["new_return"] and r["old_return"]]
    if ch:
        ch.sort(); print(f" |return change| median {ch[len(ch)//2]:.2f} pts, p90 {ch[int(len(ch)*.9)]:.2f}, max {ch[-1]:.2f}")
    print(" evaluated_at month:", dict(Counter(r["evaluated_at"][:7] for r in rs)))
    if kind == "held_ticker":
        print(" was:", dict(Counter(r.get("hold_reason") or "?" for r in rs)))
    if kind == "held_not_reproduced":
        why = Counter()
        for r in rs:
            same_out = r["old_calc_outcome"] == r["old_outcome"]
            why["outcome same, return differs" if same_out else "outcome differs"] += 1
        print(" why:", dict(why))
        for r in rs[:15]:
            print("  ", {k: r[k] for k in ("id", "ticker", "source_type", "status", "old_calc_outcome", "old_calc_return",
                                           "old_return", "old_entry", "old_calc_entry", "old_calc_exit", "old_exit_date", "evaluated_at")})
print("\n== held for a hand check (all) ==")
for r in rows:
    if r["kind"] == "held_hand_check":
        print(" ", r["id"], r["ticker"], r["source_type"], r.get("hold_reason"), f"{r['old_outcome']}->{r['new_outcome']}",
              f"ret {r['old_return']}->{r['new_return']}", f"entry {r['old_entry']}->{r['new_entry']}",
              f"exit {r['old_exit']}->{r['new_exit']} on {r['old_exit_date']}")
hb = list(csv.DictReader(open(os.path.join(d, "held_bars.csv"))))
print(f"\n== held bars: {len(hb)} on {len({r['ticker'] for r in hb})} tickers; first 30 ==")
for r in hb[:30]:
    print(" ", r)
print("\n== flipped scored rows (all) ==")
for r in rows:
    if r["kind"] == "scored" and r["old_outcome"] != r["new_outcome"]:
        print(" ", r["id"], r["ticker"], r["source_type"], r["direction"], f"{r['old_outcome']}->{r['new_outcome']}",
              f"ret {r['old_return']}->{r['new_return']}", f"exit {r['old_exit']}->{r['new_exit']} on {r['old_exit_date']}")
pe = [r for r in rows if r["kind"] == "pending_entry"]
print(f"\n== pending entries fixed: {len(pe)} ==", [(r["id"], r["ticker"], r["old_entry"], r["new_entry"]) for r in pe])
a = list(csv.DictReader(open(os.path.join(d, "alpha13w_plan.csv"))))
diffs = [json.loads(r["new"])[0] - json.loads(r["stored"])[0] for r in a]
if diffs:
    print(f"\n== 13w rows: {len(a)}; alpha change mean {sum(diffs)/len(diffs):+.2f}, max |{max(abs(x) for x in diffs):.2f}| pts")
print("\nsummary.json:", open(os.path.join(d, "summary.json")).read())
