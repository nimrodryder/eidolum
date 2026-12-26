"""Files only: how many scored calls span a stock split that price_bars holds
unadjusted (a split-sized jump in the stored closes), so that a return
recomputed from raw price_bars closes shows the wrong size or sign.

    python3 split_cross_count_files.py OUT --breaks breaks.csv \
        --crossing crossing_calls.csv [--yahoo-dir DIR]

Inputs are the outputs of price_scale_breaks_readonly.py (breaks.csv,
crossing_calls.csv) and, optionally, a folder of cached Yahoo chart answers
(<TICKER>.json, as kept by bad_bar_yahoo_check.py) used as a second source.

A break is "split-like" when the jump close/prev_close is within 3% of a
split factor (2..50, 1.5, 2.5, or the inverse) AND the next bar stays at the
new level (within 20%), so a one-day glitch is not counted.
With Yahoo data for the ticker: "yahoo split" if Yahoo lists a split within
4 days whose factor is within 3% of the jump, "yahoo no split" if Yahoo has
both days and its own ratio is within 25% of 1 (no jump in Yahoo either way
would mean a real move), else "no yahoo data".

No database, no network. Prints counts only; ids go to OUT/split_cross_calls.csv.
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

FACTORS = [float(n) for n in range(2, 51)] + [1.5, 2.5]


def split_factor(prev_close, close):
    """Split factor k (>1: forward split, close falls by k; <1: reverse split)."""
    if prev_close <= 0 or close <= 0:
        return None
    r = close / prev_close
    j = 1.0 / r if r < 1 else r
    for f in FACTORS:
        if abs(j / f - 1) <= 0.03:
            return f if r < 1 else 1.0 / f
    return None


def persistent(close, next_close):
    if next_close is None or next_close <= 0:
        return True  # last bar: nothing says it reverts
    return 0.8 <= next_close / close <= 1.25


def fnum(s):
    try:
        v = float(s)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def yahoo_view(ydir, tk, d0, d1, k):
    p = os.path.join(ydir, f"{tk.replace('/', '_')}.json")
    if not os.path.exists(p):
        return "no yahoo data"
    try:
        js = json.load(open(p))
        r = ((js.get("chart") or {}).get("result") or [None])[0]
    except Exception:
        return "no yahoo data"
    if not r:
        return "no yahoo data"
    off = int((r.get("meta") or {}).get("gmtoffset") or 0)
    for s in ((r.get("events") or {}).get("splits") or {}).values():
        num, den = float(s.get("numerator") or 0), float(s.get("denominator") or 0)
        if num > 0 and den > 0:
            sd = datetime.fromtimestamp(int(s["date"]) + off, timezone.utc).date()
            if abs((sd - d1).days) <= 4 and abs((num / den) / k - 1) <= 0.03:
                return "yahoo split"
    ts = r.get("timestamp") or []
    cl = (((r.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    days = {}
    for t, c in zip(ts, cl):
        if c:
            days[datetime.fromtimestamp(t + off, timezone.utc).date()] = float(c)
    a, b = days.get(d0), days.get(d1)
    if a and b and 0.8 <= b / a <= 1.25:
        return "yahoo no split"
    return "no yahoo data" if not (a and b) else "yahoo jump, no split listed"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--breaks", required=True)
    ap.add_argument("--crossing", required=True)
    ap.add_argument("--yahoo-dir")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    need_b = {"ticker", "prev_date", "bar_date", "prev_close", "close", "next_close", "class"}
    need_c = {"id", "ticker", "break_date", "outcome", "source_type", "prediction_date"}
    rb, rc = csv.DictReader(open(a.breaks)), csv.DictReader(open(a.crossing))
    for name, rd, need in (("breaks", rb, need_b), ("crossing", rc, need_c)):
        miss = need - set(rd.fieldnames or [])
        if miss:
            sys.exit(f"STOP: {name} lacks columns {sorted(miss)}")

    splitlike = {}  # (ticker, bar_date) -> (factor, yahoo view, class)
    n_breaks = 0
    for b in rb:
        n_breaks += 1
        pc, c, nc = fnum(b["prev_close"]), fnum(b["close"]), fnum(b["next_close"])
        if pc is None or c is None:
            continue
        k = split_factor(pc, c)
        if not k or not persistent(c, nc):
            continue
        d0, d1 = date.fromisoformat(b["prev_date"]), date.fromisoformat(b["bar_date"])
        view = yahoo_view(a.yahoo_dir, b["ticker"], d0, d1, k) if a.yahoo_dir else "no yahoo data"
        splitlike[(b["ticker"], b["bar_date"])] = (k, view, b["class"])
    if n_breaks == 0:
        sys.exit("STOP: breaks file is empty")

    views = Counter(v[1] for v in splitlike.values())
    calls = {}
    for r in rc:
        key = (r["ticker"], r["break_date"])
        if key not in splitlike:
            continue
        k, view, cls = splitlike[key]
        prev = calls.get(r["id"])
        rank = {"yahoo split": 0, "no yahoo data": 1, "yahoo jump, no split listed": 2, "yahoo no split": 3}
        if prev is None or rank[view] < rank[prev["view"]]:
            calls[r["id"]] = {"id": r["id"], "ticker": r["ticker"], "break_date": r["break_date"],
                              "factor": round(k, 4), "view": view, "class": cls,
                              "outcome": r["outcome"], "source_type": r["source_type"],
                              "year": (r["prediction_date"] or "")[:4]}

    with open(os.path.join(a.out, "split_cross_calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "ticker", "break_date", "factor", "view", "class",
                                          "outcome", "source_type", "year"], lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(calls.values(), key=lambda x: int(x["id"])))

    excl = {"yahoo no split"}
    real = [c for c in calls.values() if c["view"] not in excl]
    lines = [
        "split_cross_count_files (files only, tool-run)",
        f"breaks read {n_breaks}; split-like and lasting {len(splitlike)} on "
        f"{len({t for t, _ in splitlike})} tickers",
        f"  by second source: {dict(views)}",
        f"scored calls spanning one (any view): {len(calls)}",
        f"  without 'yahoo no split': {len(real)}",
        f"  by view: {dict(Counter(c['view'] for c in calls.values()))}",
        f"  by outcome: {dict(Counter(c['outcome'] for c in real))}",
        f"  by source: {dict(Counter(c['source_type'] for c in real))}",
        f"  forward vs reverse split: {dict(Counter('forward' if c['factor'] > 1 else 'reverse' for c in real))}",
        f"  by year: {dict(sorted(Counter(c['year'] for c in real).items()))}",
        f"  top tickers: {Counter(c['ticker'] for c in real).most_common(15)}",
    ]
    txt = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "summary.txt"), "w").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
