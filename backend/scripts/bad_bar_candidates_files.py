"""Which price jumps are bad rows, and which scored calls took their entry or
exit on such a day. FILES ONLY: reads the two CSVs written by
price_scale_breaks_readonly.py and never connects to a database.

    python3 scripts/bad_bar_candidates_files.py IN_DIR OUT_DIR

IN_DIR holds breaks.csv and crossing_calls.csv. Writes OUT_DIR/summary.txt
(small, safe to paste), OUT_DIR/bad_bars.csv and OUT_DIR/affected_calls.csv.

Bad-row candidates
  spike   one bar out of line, the next bar back within 15% of the bar before
          (class "one-day spike" in breaks.csv, the first of its two rows).
  run     2 to 5 bars out of line: a break, then within 5 bars a break back to
          within 15% of the level before the first one.
Strength of each candidate
  source  the bad bar(s) come from another source than the bars around them
          (e.g. a 'live' quote between two feed closes): strong
  extreme same source, jump >= 3x or <= 1/3 and back: strong
  moderate same source, smaller jump and back: needs a second price source
A call is affected when the bar its entry or its exit was taken from is a bad
bar. The scorer takes the stored bar on the target day, else the nearest one
(ties go to the earlier day), so with the neighbours P < D < N of a bad bar D
the target day T maps to D when T is in [P, N] and D is the nearest of the
three. Entry target = prediction_date, exit target = evaluation_date. This is
the old rule (before PR 238); it is a close estimate, not the stored value.
"""
import csv
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import date

TOL = 0.15
RUN_MAX = 5
PAGE = {"NVDA", "MU", "GOOGL", "AVGO", "AMD", "MSFT", "TSLA", "ORCL", "META", "AMZN", "PLTR"}
BCOLS = ["ticker", "prev_date", "bar_date", "prev_close", "close", "next_close", "ratio", "source",
         "prev_source", "class"]
CCOLS = ["id", "ticker", "break_date", "class", "outcome", "source_type", "prediction_date",
         "evaluation_date"]


def d(s):
    return date.fromisoformat(s[:10])


def f(s):
    return float(s) if s not in ("", "None", None) else None


def read(path, cols):
    with open(path, newline="") as fh:
        r = csv.DictReader(fh)
        if r.fieldnames != cols:
            sys.exit(f"STOP: {os.path.basename(path)} columns {r.fieldnames} != {cols}")
        return list(r)


def nearest(t, days):
    """The day the scorer would pick among sorted candidate days (ties: earlier)."""
    best, bd = None, None
    for x in days:
        diff = abs((x - t).days)
        if bd is None or diff < bd:
            best, bd = x, diff
    return best


def strength(ratio, srcs_bad, srcs_around):
    if srcs_bad - srcs_around:
        return "source"
    if ratio >= 3 or ratio <= 1 / 3:
        return "extreme"
    return "moderate"


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    ind, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    breaks = read(os.path.join(ind, "breaks.csv"), BCOLS)
    calls = read(os.path.join(ind, "crossing_calls.csv"), CCOLS)
    for b in breaks:
        b["prev_date"], b["bar_date"] = d(b["prev_date"]), d(b["bar_date"])
        b["prev_close"], b["close"], b["next_close"] = f(b["prev_close"]), f(b["close"]), f(b["next_close"])
        if not b["prev_close"] or b["close"] is None:
            sys.exit(f"STOP: bad break row {b}")
    by_t = defaultdict(list)
    for b in breaks:
        by_t[b["ticker"]].append(b)
    for t in by_t:
        by_t[t].sort(key=lambda b: b["bar_date"])

    # ---- candidates: (ticker, first_bad, last_bad, before_day, after_day, kind, strength, ratio, sources)
    cands = []
    used = set()
    for t, bl in by_t.items():
        for i, b in enumerate(bl):
            if id(b) in used:
                continue
            if b["class"] == "one-day spike" and b["next_close"] is not None \
                    and abs(b["next_close"] / b["prev_close"] - 1) <= TOL:
                back = bl[i + 1] if i + 1 < len(bl) and bl[i + 1]["prev_date"] == b["bar_date"] else None
                if back is None:
                    continue            # the return is not a break row: leave it
                used.add(id(back))
                ratio = b["close"] / b["prev_close"]
                st = strength(ratio, {b["source"]}, {b["prev_source"], back["source"]})
                cands.append(dict(ticker=t, first_bad=b["bar_date"], last_bad=b["bar_date"],
                                  before=b["prev_date"], after=back["bar_date"], kind="spike",
                                  strength=st, ratio=round(ratio, 4), prev_close=b["prev_close"],
                                  bad_close=b["close"], sources=f"{b['prev_source']}>{b['source']}>{back['source']}"))
                continue
            # run: a later break within the next RUN_MAX bars brings it back
            if b["class"] in ("unexplained", "source change"):
                for j in range(i + 1, len(bl)):
                    c = bl[j]
                    if (c["bar_date"] - b["bar_date"]).days > RUN_MAX * 7 // 5 + 2:
                        break
                    if abs(c["close"] / b["prev_close"] - 1) <= TOL:
                        used.add(id(c))
                        ratio = b["close"] / b["prev_close"]
                        st = strength(ratio, {b["source"], c["prev_source"]}, {b["prev_source"], c["source"]})
                        cands.append(dict(ticker=t, first_bad=b["bar_date"], last_bad=c["prev_date"],
                                          before=b["prev_date"], after=c["bar_date"], kind="run",
                                          strength=st, ratio=round(ratio, 4), prev_close=b["prev_close"],
                                          bad_close=b["close"],
                                          sources=f"{b['prev_source']}>{b['source']}..{c['prev_source']}>{c['source']}"))
                        break

    # ---- affected calls
    cby_t = defaultdict(dict)
    for c in calls:
        cby_t[c["ticker"]][c["id"]] = c
    affected = []
    ncalls = Counter()
    for k in cands:
        for pid, c in cby_t.get(k["ticker"], {}).items():
            for role, tgt in (("entry", c["prediction_date"]), ("exit", c["evaluation_date"])):
                T = d(tgt)
                if not (k["before"] <= T <= k["after"]):
                    continue
                if k["kind"] == "spike":
                    hit = nearest(T, [k["before"], k["first_bad"], k["after"]]) == k["first_bad"]
                else:  # run: any day inside the run; edges by nearest of the two good neighbours
                    hit = k["first_bad"] <= T <= k["last_bad"] or \
                        nearest(T, [k["before"], k["first_bad"], k["last_bad"], k["after"]]) in (k["first_bad"], k["last_bad"])
                if hit:
                    affected.append(dict(id=pid, ticker=k["ticker"], role=role, bad_day=k["first_bad"],
                                         kind=k["kind"], strength=k["strength"], outcome=c["outcome"],
                                         source_type=c["source_type"], prediction_date=c["prediction_date"],
                                         evaluation_date=c["evaluation_date"]))
                    ncalls[(k["ticker"], k["first_bad"])] += 1
    for k in cands:
        k["calls"] = ncalls[(k["ticker"], k["first_bad"])]

    kcols = ["ticker", "first_bad", "last_bad", "before", "after", "kind", "strength", "ratio", "prev_close",
             "bad_close", "sources", "calls"]
    with open(os.path.join(out, "bad_bars.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=kcols, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(cands, key=lambda k: (k["ticker"], k["first_bad"])))
    acols = ["id", "ticker", "role", "bad_day", "kind", "strength", "outcome", "source_type", "prediction_date",
             "evaluation_date"]
    with open(os.path.join(out, "affected_calls.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=acols, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(affected, key=lambda a: (a["ticker"], a["bad_day"], a["id"], a["role"])))

    ids = defaultdict(set)
    for a in affected:
        ids[a["strength"]].add(a["id"])
    allids = {a["id"] for a in affected}
    L = ["bad_bar_candidates_files (tool-run, files only, no database)",
         f"input: breaks {len(breaks)}, crossing pairs {len(calls)}, calls {len({c['id'] for c in calls})}",
         f"candidates: {len(cands)} on {len({k['ticker'] for k in cands})} tickers"]
    for (kind, st), n in sorted(Counter((k["kind"], k["strength"]) for k in cands).items()):
        L.append(f"  {kind} / {st}: {n}")
    L.append(f"  by year: {dict(sorted(Counter(str(k['first_bad'])[:4] for k in cands).items()))}")
    L.append(f"  with 'live' in the sources: {sum('live' in k['sources'] for k in cands)}")
    L.append(f"calls with entry or exit on a bad bar: {len(allids)} (calls; {len(affected)} call x role rows)")
    for st in ("source", "extreme", "moderate"):
        L.append(f"  strength {st}: {len(ids[st])} calls")
    L.append(f"  by role: {dict(Counter(a['role'] for a in affected))}")
    one = {}
    for a in affected:
        one.setdefault(a["id"], a)
    L.append(f"  by source: {dict(Counter(a['source_type'] or '?' for a in one.values()).most_common())}")
    L.append(f"  by verdict: {dict(Counter(a['outcome'] for a in one.values()).most_common())}")
    L.append(f"  on the 11 page tickers: {sum(1 for a in one.values() if a['ticker'] in PAGE)}")
    L.append("top 40 candidates by affected calls:")
    L.append("ticker,first_bad,last_bad,kind,strength,ratio,prev_close,bad_close,sources,calls")
    for k in sorted(cands, key=lambda k: -k["calls"])[:40]:
        L.append(",".join(str(k[c]) for c in ["ticker", "first_bad", "last_bad", "kind", "strength", "ratio",
                                               "prev_close", "bad_close", "sources", "calls"]))
    L.append("10 random moderate spikes with calls (for a hand check):")
    rnd = random.Random(26)
    mod = [k for k in cands if k["strength"] == "moderate" and k["calls"]]
    for k in rnd.sample(mod, min(10, len(mod))):
        L.append(",".join(str(k[c]) for c in ["ticker", "first_bad", "kind", "ratio", "prev_close", "bad_close",
                                               "sources", "calls"]))
    with open(os.path.join(out, "summary.txt"), "w") as fh:
        fh.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
