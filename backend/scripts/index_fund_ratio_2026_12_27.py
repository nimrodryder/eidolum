"""Monthly fund/index price ratios, for scoring calls stated as an index level
(his decision 2026-12-27: convert the level to the fund's price with the
ratio on the call's date). Files only: reads Yahoo daily closes, writes only
derived ratios (no price series leave the machine).

  python3 scripts/index_fund_ratio_2026_12_27.py --out DIR [--start 2019-01-01]

Writes DIR/ratios.json  {fund: {"index": sym, "months": {"YYYY-MM": [mean, min, max, days]}}}
       DIR/ratios_py.txt  a dict literal for services/index_level.py
       DIR/summary.json   per pair: months, worst in-month spread, gaps
"""
import argparse
import datetime as dt
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

PAIRS = {"SPY": "^GSPC", "QQQ": "^NDX", "IWM": "^RUT", "DIA": "^DJI"}
EXTRA = {"COMP_over_NDX": ("^IXIC", "^NDX")}     # how far apart the two "Nasdaq" levels are
UA = "Mozilla/5.0 (X11; Linux x86_64) research-script"


def closes(sym, start, end):
    p1 = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
    p2 = int(dt.datetime.combine(end, dt.time(), dt.timezone.utc).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}"
           f"?period1={p1}&period2={p2}&interval=1d&includeAdjustedClose=false")
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                js = json.loads(resp.read().decode())
            break
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    r = js["chart"]["result"][0]
    off = int(r["meta"].get("gmtoffset") or 0)
    out = {}
    for ts, c in zip(r.get("timestamp") or [], r["indicators"]["quote"][0].get("close") or []):
        if c:
            out[dt.datetime.fromtimestamp(int(ts) + off, dt.timezone.utc).date().isoformat()] = float(c)
    time.sleep(0.5)
    return out


def monthly(num, den):
    months = {}
    for d, a in num.items():
        b = den.get(d)
        if b:
            months.setdefault(d[:7], []).append(a / b)
    return {m: [round(sum(v) / len(v), 6), round(min(v), 6), round(max(v), 6), len(v)]
            for m, v in sorted(months.items())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--start", default="2019-01-01")
    a = ap.parse_args()
    out = os.path.expanduser(a.out)
    os.makedirs(out, exist_ok=True)
    start = dt.date.fromisoformat(a.start)
    end = dt.date.today() + dt.timedelta(days=1)
    cache = {}

    def get(sym):
        if sym not in cache:
            cache[sym] = closes(sym, start, end)
        return cache[sym]

    ratios, summary = {}, {}
    for fund, idx in PAIRS.items():
        m = monthly(get(fund), get(idx))
        ratios[fund] = {"index": idx, "months": m}
        spreads = [(v[2] - v[1]) / v[0] for v in m.values()]
        summary[fund] = {"index": idx, "months": len(m), "first": min(m), "last": max(m),
                         "worst_in_month_spread_pct": round(100 * max(spreads), 3),
                         "median_in_month_spread_pct": round(100 * sorted(spreads)[len(spreads) // 2], 3),
                         "days_matched": sum(v[3] for v in m.values())}
    for name, (s1, s2) in EXTRA.items():
        m = monthly(get(s1), get(s2))
        summary[name] = {"last_months": {k: m[k][0] for k in list(m)[-6:]},
                         "min": min(v[1] for v in m.values()), "max": max(v[2] for v in m.values())}
    json.dump(ratios, open(os.path.join(out, "ratios.json"), "w"), indent=1)
    with open(os.path.join(out, "ratios_py.txt"), "w") as fh:
        fh.write("FUND_INDEX_RATIO = {\n")
        for fund, rec in ratios.items():
            fh.write(f"    {fund!r}: {{\n")
            for mth, v in rec["months"].items():
                fh.write(f"        {mth!r}: {v[0]},\n")
            fh.write("    },\n")
        fh.write("}\n")
    json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
