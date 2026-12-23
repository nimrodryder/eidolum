"""Fixed checks R1-R8 for the fair forecast score (rule G). Read-only.

Every future change to services/fair_score.py must pass these on a real dump
before it reaches the owner. The run writes evals/fair_score/last_run.json
(aggregate numbers only, no names), which tests/test_fair_score.py checks:
the rule fingerprint must match the code and every check must pass.

Usage (from backend/):
    python scripts/fair_score_checks.py --calls calls.csv [--out-dir DIR]
        [--split-date 2021-01-01] [--no-write]

calls.csv, one row per checked call (prices already measured):
    id          call id
    who         forecaster id
    src         source: article (Wall St) | youtube | yt_judge | x | ...
    ticker
    direction   bullish | bearish | neutral
    said_on     YYYY-MM-DD
    days        window in days
    start       close on the day it was said
    end         close at the deadline
    target_low  named number, split-adjusted (empty = none)
    target_high other end of a range (empty = single number)
    old_points  today's points for the call: 1 hit, 0.5 near, 0 miss
    vol         the stock's weekly log-return std (for R6)
    flags       optional, ';'-separated: split_unresolved, price_series_mismatch
    undated     optional, 1 = the speaker gave no date (held out of the score;
                the one-year check is separate, jobs/no_date_check.py)

The bars are the ones fixed before any real-call number existed
(design note, 2026-12-23 08:01 UTC). Do not loosen a bar to make a change pass.
"""
from __future__ import annotations

import argparse
import csv
import dataclasses
import gzip
import hashlib
import json
import math
import os
import random
import statistics
import sys
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.fair_score import (  # noqa: E402
    DEFAULT_SETTINGS, RULE_VERSION, merge_repeats, rule_fingerprint, score_call, typ_pct,
)

HERE = os.path.dirname(os.path.abspath(__file__))
LAST_RUN = os.path.join(HERE, "..", "evals", "fair_score", "last_run.json")

# The rule settings the checks run with (the code's defaults unless --hold-rule).
SETTINGS = DEFAULT_SETTINGS

WALL_ST = "article"
MIN_CALLS = {WALL_ST: 30}
MIN_CALLS_OTHER = 10

BARS = {
    "R1": "abs(corr(person percent, share of calls with a number)) <= 0.15 (Wall St, 30+ calls)",
    "R2": "no made-up forecaster beats 75% of analysts; best minus 'no number' <= 3 points",
    "R3": "the 5x-typical forecaster is at least 5 points below the typical one",
    "R4": "0 calls with a number have fewer points than the same call without one",
    "R5": "older-half vs newer-half rank corr not worse than today's by more than 0.05",
    "R6": "typical-number forecaster: spread between calmest and wildest third <= 8 points",
    "R7": "rank corr with today's accuracy <= 0.97 on at least one source (else not worth a change)",
    "R8": "abs(corr(person percent, share of hold calls)) <= 0.15",
}


# ── small stats, no numpy needed ───────────────────────────────────────────

def pearson(a, b):
    n = len(a)
    if n < 3:
        return float("nan")
    ma, mb = sum(a) / n, sum(b) / n
    sab = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    saa = sum((x - ma) ** 2 for x in a)
    sbb = sum((y - mb) ** 2 for y in b)
    return sab / math.sqrt(saa * sbb) if saa > 0 and sbb > 0 else float("nan")


def ranks(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(a, b):
    return pearson(ranks(a), ranks(b))


def r3(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(x, 3)


def r1(x):
    return round(100 * x, 1)


# ── load + score ───────────────────────────────────────────────────────────

def _f(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def load(path):
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt", newline="") as f:
        for r in csv.DictReader(f):
            yield {
                "id": r.get("id"), "who": f"{r.get('src', '')}:{r.get('who')}",
                "src": r.get("src", ""), "ticker": r.get("ticker", ""),
                "direction": (r.get("direction") or "").lower(), "said_on": r.get("said_on", "")[:10],
                "days": None if str(r.get("undated", "")).strip().lower() in ("1", "true") else _f(r.get("days")), "start": _f(r.get("start")), "end": _f(r.get("end")),
                "lo": _f(r.get("target_low")), "hi": _f(r.get("target_high")),
                "old": _f(r.get("old_points")) or 0.0, "vol": _f(r.get("vol")),
                "flags": [x for x in (r.get("flags") or "").split(";") if x],
            }


def score_rows(rows):
    held = defaultdict(int)
    kept = []
    for r in rows:
        sc = score_call(r["direction"], r["start"], r["end"], r["lo"], r["hi"], r["days"], r["flags"], settings=SETTINGS)
        if not sc.scored:
            held[sc.held_reason] += 1
            continue
        r["sc"] = sc
        r["forecaster"] = r["who"]
        kept.append(r)
    return merge_repeats(kept), dict(held)


def people(rows, min_calls):
    g = defaultdict(list)
    for r in rows:
        g[r["who"]].append(r)
    out = {}
    for who, rs in g.items():
        if len(rs) < min_calls:
            continue
        table = sum(r["sc"].on_table for r in rs)
        won = sum(r["sc"].won for r in rs)
        out[who] = {
            "n": len(rs), "G": won / table, "old": sum(r["old"] for r in rs) / len(rs),
            "share_num": sum(r["sc"].kind == "number" for r in rs) / len(rs),
            "share_hold": sum(r["sc"].kind == "hold" for r in rs) / len(rs),
        }
    return out


# ── made-up forecasters on the real slots ──────────────────────────────────

def synth_target(r, pct):
    up = r["direction"] == "bullish"
    return r["start"] * (1 + pct / 100) if up else r["start"] * (1 - pct / 100)


def synth_percent(slots, pct_fn):
    won = table = 0.0
    for r in slots:
        pct = pct_fn(r)
        tgt = None if pct is None else synth_target(r, pct)
        sc = score_call(r["direction"], r["start"], r["end"], tgt, None, r["days"], settings=SETTINGS)
        if not sc.scored:  # e.g. a 5x-typical down number below 1/20 of the price
            sc = score_call(r["direction"], r["start"], r["end"], None, None, r["days"], settings=SETTINGS)
        won += sc.won
        table += sc.on_table
    return won / table if table else float("nan")


def typ_of(r):
    return typ_pct(r["days"], r["direction"], SETTINGS)


def run(calls_path, split_date="2021-01-01", out_dir=None):
    rows, held = score_rows(load(calls_path))
    by_src = defaultdict(list)
    for r in rows:
        by_src[r["src"]].append(r)
    ws = by_src.get(WALL_ST, [])
    A = people(ws, MIN_CALLS[WALL_ST])
    if len(A) < 50:
        raise SystemExit(f"Only {len(A)} Wall St forecasters with 30+ calls: dump too small for the checks.")
    G = [p["G"] for p in A.values()]
    checks, rep = {}, {}

    # R1 style
    v = pearson(G, [p["share_num"] for p in A.values()])
    checks["R1"] = {"value": r3(v), "pass": abs(v) <= 0.15}

    # R2 / R3 made-up forecasters on the real Wall St direction slots
    slots = [r for r in ws if r["sc"].kind in ("direction", "number")]
    syn = {
        "no number": synth_percent(slots, lambda r: None),
        "+1%": synth_percent(slots, lambda r: 1.0),
        "+5%": synth_percent(slots, lambda r: 5.0),
        "typ": synth_percent(slots, typ_of),
        "2 typ": synth_percent(slots, lambda r: 2 * typ_of(r)),
        "5 typ": synth_percent(slots, lambda r: 5 * typ_of(r)),
    }
    beats = {k: sum(g < s for g in G) / len(G) for k, s in syn.items()}
    best_gain = max(syn.values()) - syn["no number"]
    checks["R2"] = {"value": {k: {"pct": r1(s), "beats_share_of_analysts": r1(beats[k])} for k, s in syn.items()},
                    "best_minus_no_number_pts": r1(best_gain),
                    "pass": max(beats.values()) <= 0.75 and best_gain <= 0.03}
    checks["R3"] = {"value_pts_below_typ": r1(syn["typ"] - syn["5 typ"]),
                    "pass": syn["typ"] - syn["5 typ"] >= 0.05}

    # R4 twins (in points never below; in percent, report)
    below_pts = below_pct = above_pct = n_tw = 0
    for r in ws:
        sc = r["sc"]
        if sc.kind != "number":
            continue
        n_tw += 1
        vague = score_call(r["direction"], r["start"], r["end"], None, None, r["days"], settings=SETTINGS)
        if sc.won < vague.won - 1e-9:
            below_pts += 1
        a, b = sc.won / sc.on_table, vague.won / vague.on_table
        below_pct += a < b - 1e-9
        above_pct += a > b + 1e-9
    checks["R4"] = {"twins": n_tw, "points_below_vague": below_pts,
                    "percent_below_vague_share": r1(below_pct / n_tw) if n_tw else None,
                    "percent_above_vague_share": r1(above_pct / n_tw) if n_tw else None,
                    "pass": below_pts == 0}

    # R5 older vs newer half
    old_h = people([r for r in ws if r["said_on"] < split_date], 30)
    new_h = people([r for r in ws if r["said_on"] >= split_date], 30)
    both = sorted(set(old_h) & set(new_h))

    def halves(metric, sample=None):
        ks = both if sample is None else sample
        if len(both) < 20:
            return float("nan")
        return spearman([old_h[w][metric] for w in ks], [new_h[w][metric] for w in ks])
    h_old, h_g = halves("old"), halves("G")
    # Standard error of G's R5 by resampling the analysts (fixed seed).
    rnd = random.Random(0)
    bs = [halves("G", [rnd.choice(both) for _ in both]) for _ in range(200)] if len(both) >= 20 else []
    se = statistics.pstdev(bs) if bs else float("nan")
    bar5 = h_old - 0.05
    checks["R5"] = {"today": r3(h_old), "G": r3(h_g), "people": len(both),
                    "bar_value": r3(bar5), "margin_to_bar": r3(h_g - bar5), "standard_error": r3(se),
                    "inside_noise": bool(abs(h_g - bar5) < se),
                    "pass": (not math.isnan(h_g)) and h_g >= bar5}

    # R6 typical-number forecaster by volatility third, horizon, up/down, year
    vs = sorted((r for r in slots if r["vol"] is not None), key=lambda r: r["vol"])
    third = len(vs) // 3
    groups = {"calm": vs[:third], "mid": vs[third:2 * third], "wild": vs[2 * third:]}
    vol_pct = {k: synth_percent(g, typ_of) for k, g in groups.items() if g}
    spread = max(vol_pct.values()) - min(vol_pct.values()) if len(vol_pct) == 3 else float("nan")
    checks["R6"] = {"by_volatility_third": {k: r1(v) for k, v in vol_pct.items()}, "spread_pts": r1(spread),
                    "pass": (not math.isnan(spread)) and spread <= 0.08}
    by = defaultdict(list)
    for r in slots:
        by[("dir", r["direction"])].append(r)
        by[("year", r["said_on"][:4])].append(r)
        hz = "<=30d" if r["days"] <= 30 else "31-90d" if r["days"] <= 90 else "91-180d" if r["days"] <= 180 else "181-365d" if r["days"] <= 365 else ">1y"
        by[("horizon", hz)].append(r)
    rep["typ_forecaster_by_group"] = {f"{a}:{b}": r1(synth_percent(g, typ_of)) for (a, b), g in sorted(by.items()) if len(g) >= 500}

    # R7 rank corr with today, per source
    r7 = {}
    for src, rs in sorted(by_src.items()):
        P = people(rs, MIN_CALLS.get(src, MIN_CALLS_OTHER))
        if len(P) < 5:
            continue
        ks = list(P)
        t20 = set(sorted(ks, key=lambda w: (-P[w]["old"], -P[w]["n"]))[:20])
        g20 = set(sorted(ks, key=lambda w: (-P[w]["G"], -P[w]["n"]))[:20])
        r7[src] = {"people": len(P), "rank_corr_today": r3(spearman([P[w]["old"] for w in ks], [P[w]["G"] for w in ks])),
                   "top20_kept": len(t20 & g20),
                   "style_corr": r3(pearson([P[w]["G"] for w in ks], [P[w]["share_num"] for w in ks]))}
    checks["R7"] = {"by_source": r7, "pass": any((v["rank_corr_today"] or 1) <= 0.97 for v in r7.values())}

    # R8 holds
    v8 = pearson(G, [p["share_hold"] for p in A.values()])
    hold_rows = [r for r in ws if r["sc"].kind == "hold"]
    plain_rows = [r for r in ws if r["sc"].kind == "direction"]
    checks["R8"] = {"value": r3(v8),
                    "hold_mean_pct": r1(sum(r["sc"].won / r["sc"].on_table for r in hold_rows) / len(hold_rows)) if hold_rows else None,
                    "plain_direction_mean_pct": r1(sum(r["sc"].won / r["sc"].on_table for r in plain_rows) / len(plain_rows)) if plain_rows else None,
                    "pass": (not math.isnan(v8)) and abs(v8) <= 0.15}

    # reports (not bars)
    up_slots = [r for r in slots if r["direction"] == "bullish"]
    au = synth_percent(up_slots, lambda r: None)
    q = sum(p["old"] >= 0.5 for p in A.values()) / len(A)
    Gs = sorted(G)
    rep.update({
        "wall_st_analysts": len(A),
        "calls_after_merge_by_source": {k: len(v) for k, v in sorted(by_src.items())},
        "held_aside": held,
        "hype_share_of_number_calls": r1(sum(r["sc"].hype for r in ws if r["sc"].kind == "number") / max(1, n_tw)),
        "always_up_no_number_pct": r1(au), "always_up_beats_share": r1(sum(g < au for g in G) / len(G)),
        "proven_50_today": sum(p["old"] >= 0.5 for p in A.values()),
        "proven_50_new": sum(g >= 0.5 for g in G),
        "new_bar_keeping_today_share": r1(Gs[max(0, min(len(Gs) - 1, int(round((1 - q) * len(Gs)))))]),
        "median_new_pct": r1(Gs[len(Gs) // 2]),
    })

    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "wallst_people.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["who", "calls", "new_pct", "today_pct", "share_number", "share_hold"])
            for who, p in sorted(A.items(), key=lambda kv: -kv[1]["G"]):
                w.writerow([who, p["n"], round(100 * p["G"], 2), round(100 * p["old"], 2),
                            round(p["share_num"], 3), round(p["share_hold"], 3)])

    for k in checks:
        checks[k]["bar"] = BARS[k]
    failed = [k for k, c in checks.items() if not c["pass"]]
    with open(calls_path, "rb") as f:
        dump_hash = hashlib.sha256(f.read()).hexdigest()[:16]
    return {
        "rule_version": RULE_VERSION,
        "rule_fingerprint": rule_fingerprint(SETTINGS),
        "settings": asdict(SETTINGS),
        "run_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "dump_sha256_16": dump_hash,
        "split_date": split_date,
        "all_pass": not failed,
        "failed": failed,
        "checks": checks,
        "reports": rep,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--calls", required=True)
    ap.add_argument("--split-date", default="2021-01-01")
    ap.add_argument("--out-dir")
    ap.add_argument("--hold-rule", choices=["today", "smooth"],
                    help="try another hold rule (never writes last_run.json)")
    ap.add_argument("--no-write", action="store_true", help="do not rewrite evals/fair_score/last_run.json")
    a = ap.parse_args()
    global SETTINGS
    if a.hold_rule and a.hold_rule != DEFAULT_SETTINGS.hold_rule:
        SETTINGS = dataclasses.replace(DEFAULT_SETTINGS, hold_rule=a.hold_rule)
        a.no_write = True
    res = run(a.calls, a.split_date, a.out_dir)
    print(json.dumps(res, indent=1))
    if not a.no_write:
        with open(LAST_RUN, "w") as f:
            json.dump(res, f, indent=1)
            f.write("\n")
        print(f"wrote {os.path.relpath(LAST_RUN)}", file=sys.stderr)
    c5 = res["checks"]["R5"]
    print(f"R5: G {c5['G']} vs today {c5['today']}, bar {c5['bar_value']}, margin {c5['margin_to_bar']}, "
          f"standard error {c5['standard_error']}" + (" -> INSIDE NOISE: this pass/fail cannot tell rules apart" if c5["inside_noise"] else ""),
          file=sys.stderr)
    print("ALL PASS" if res["all_pass"] else f"FAILED: {', '.join(res['failed'])}", file=sys.stderr)
    sys.exit(0 if res["all_pass"] else 1)


if __name__ == "__main__":
    main()
