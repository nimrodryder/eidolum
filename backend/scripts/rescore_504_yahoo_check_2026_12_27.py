"""Pre-registered Yahoo check of the 504-call rescore plan. Files + Yahoo only.

The rules come from PREREG_rescore_504_yahoo.md (sha a4cf3e47…, written
before the plan ran) and are not changed here:

  Check A, every kept verdict change (no sample): passes when
    |bar_close / Yahoo Close - 1| <= 1.0%  AND  the live rule
    (services.verdict_rule.verdict, stored entry, stored target, window) with
    Yahoo's Close gives the plan's bar_day_outcome. Judged row by row.
  Check B, kept return-only rows: a sample of 40 (or all if fewer) drawn with
    random.Random(20261227).sample over the ids sorted ascending; a row passes
    at 1.0%. Bar: at least 95% pass (38 of 40). If the bar fails, no
    return-only row goes into a write. If it passes, failing sample rows still
    leave the write list.
  Yahoo: daily Close (split-adjusted, not dividend-adjusted) on bar_day
    exactly; no value on that day = FAIL.

Version 2 (--all, PREREG2_rescore_504_yahoo_all.md, sha 5437729f…): check B
covers EVERY kept return-only row, judged one by one with no bar, and
--exclude drops ids decided by hand before the run (70621 AME).

Input: the plan's rows.csv (rescore_reset_2026_12_27.py plan, v3 at PC HEAD
f58fcc08; same columns the prereg names, plus a few) and read2's differs.csv
(only for window_days, which rows.csv does not hold).

  python3 scripts/rescore_504_yahoo_check_2026_12_27.py --rows P504/rows.csv \\
      --differs READ2/differs.csv --out DIR

Writes DIR/results.json (per checked id: check, pass, percent difference,
outcomes; no prices), DIR/summary.json (counts, failing ids, B bar,
write_list ids) and DIR/write_ids.txt. No database, no write.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from services.verdict_rule import verdict  # noqa: E402

SEED = 20261227
SAMPLE_N = 40
PCT = 1.0          # percent
B_SHARE = 0.95
UA = "Mozilla/5.0 (X11; Linux x86_64) research-script"


def yahoo_symbol(ticker):
    t = (ticker or "").upper()
    return t.replace(".", "-") if re.fullmatch(r"[A-Z]{1,3}\.[A-Z]", t) else t


def yahoo_close(ticker, day, _cache={}):
    """Yahoo daily Close on ``day`` exactly, or None."""
    sym = yahoo_symbol(ticker)
    key = (sym, day.isoformat()[:7])
    if key not in _cache:
        start = day.replace(day=1) - dt.timedelta(days=3)
        end = (day.replace(day=28) + dt.timedelta(days=8))
        p1 = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
        p2 = int(dt.datetime.combine(end, dt.time(), dt.timezone.utc).timestamp())
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}"
               f"?period1={p1}&period2={p2}&interval=1d&includeAdjustedClose=false")
        out = {}
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    js = json.loads(resp.read().decode())
                r = js["chart"]["result"][0]
                off = int(r["meta"].get("gmtoffset") or 0)
                for ts, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []):
                    if c:
                        out[dt.datetime.fromtimestamp(int(ts) + off, dt.timezone.utc).date().isoformat()] = float(c)
                break
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, TypeError, IndexError):
                if attempt == 3:
                    break
                time.sleep(5 * (attempt + 1))
        _cache[key] = out
        time.sleep(0.5)
    return _cache[key].get(day.isoformat())


def _f(v):
    return float(v) if v not in (None, "") else None


def pct_diff(bar_close, yclose):
    return abs(bar_close / yclose - 1) * 100


def check_a(row, window, yclose):
    """(pass, reason, pct) for one verdict-change row (pure)."""
    if yclose is None or yclose <= 0:
        return False, "no Yahoo Close on bar_day", None
    p = pct_diff(_f(row["bar_close"]), yclose)
    if p > PCT:
        return False, f"bar_close {p:.2f}% from Yahoo", p
    out, _, _ = verdict(row["direction"], _f(row["entry"]), yclose, _f(row["target"]), window)
    if out != row["bar_day_outcome"]:
        return False, f"Yahoo Close gives {out}, plan {row['bar_day_outcome']}", p
    return True, "pass", p


def check_b(row, yclose):
    if yclose is None or yclose <= 0:
        return False, "no Yahoo Close on bar_day", None
    p = pct_diff(_f(row["bar_close"]), yclose)
    return (p <= PCT), ("pass" if p <= PCT else f"bar_close {p:.2f}% from Yahoo"), p


def sample_ids(ids):
    ids = sorted(ids)
    return sorted(random.Random(SEED).sample(ids, min(SAMPLE_N, len(ids))))


def run(rows_csv, differs_csv, out, fetch=yahoo_close, all_b=False, exclude=()):
    rows = [r for r in csv.DictReader(open(rows_csv)) if r["kept"] == "True"]
    win = {}
    for d in csv.DictReader(open(differs_csv)):
        win[int(d["id"])] = int(d["window_days"]) if d.get("window_days") not in (None, "") else None
    by_id = {int(r["id"]): r for r in rows}
    a_ids = sorted(i for i, r in by_id.items() if r["bar_day_outcome"] != r["stored_outcome"])
    b_all = sorted(i for i, r in by_id.items() if r["bar_day_outcome"] == r["stored_outcome"])
    b_ids = list(b_all) if all_b else sample_ids(b_all)
    res = []
    for i in a_ids:
        r = by_id[i]
        y = fetch(r["ticker"], dt.date.fromisoformat(r["bar_day"]))
        ok, why, p = check_a(r, win.get(i), y)
        res.append({"id": i, "ticker": r["ticker"], "check": "A", "pass": ok, "why": why,
                    "pct": round(p, 3) if p is not None else None, "stored": r["stored_outcome"],
                    "plan": r["bar_day_outcome"], "window_days": win.get(i)})
    for i in b_ids:
        r = by_id[i]
        y = fetch(r["ticker"], dt.date.fromisoformat(r["bar_day"]))
        ok, why, p = check_b(r, y)
        res.append({"id": i, "ticker": r["ticker"], "check": "B", "pass": ok, "why": why,
                    "pct": round(p, 3) if p is not None else None})
    a_pass = [x["id"] for x in res if x["check"] == "A" and x["pass"]]
    b_res = [x for x in res if x["check"] == "B"]
    b_passed = sum(1 for x in b_res if x["pass"])
    b_need = math.ceil(B_SHARE * len(b_res)) if b_res else 0
    if all_b:                      # every row judged on its own; no bar
        b_need, b_bar = None, None
        b_keep = [x["id"] for x in b_res if x["pass"]]
    else:
        b_bar = bool(b_res) and b_passed >= b_need
        b_fail = {x["id"] for x in b_res if not x["pass"]}
        b_keep = [i for i in b_all if i not in b_fail] if b_bar else []
    excl = set(exclude)
    write = sorted(i for i in a_pass + b_keep if i not in excl)
    summary = {"kept_rows": len(rows), "A_rows": len(a_ids), "A_pass": len(a_pass),
               "A_fail": [x for x in res if x["check"] == "A" and not x["pass"]],
               "B_population": len(b_all), "B_sample": len(b_res), "B_pass": b_passed, "B_needed": b_need,
               "B_bar_passed": b_bar, "B_fail": [x for x in b_res if not x["pass"]],
               "write_list_count": len(write), "excluded_by_hand": sorted(excl), "mode": "all" if all_b else
               "sample", "seed": SEED, "label": "tool-run"}
    os.makedirs(out, exist_ok=True)
    json.dump(res, open(os.path.join(out, "results.json"), "w"), indent=1)
    json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=1)
    with open(os.path.join(out, "write_ids.txt"), "w") as fh:
        fh.write("".join(f"{i}\n" for i in write))
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rows", required=True)
    ap.add_argument("--differs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--all", action="store_true", help="version 2: check every return-only row, no sample")
    ap.add_argument("--exclude", default="", help="comma-separated ids left out by hand (decided before the run)")
    a = ap.parse_args()
    x = os.path.expanduser
    if os.path.exists(os.path.join(x(a.out), "summary.json")):
        sys.exit("OUT already holds a summary.json; use a new folder")
    excl = [int(v) for v in a.exclude.split(",") if v.strip()]
    print(json.dumps(run(x(a.rows), x(a.differs), x(a.out), all_b=a.all, exclude=excl), indent=1, default=str))


if __name__ == "__main__":
    main()
