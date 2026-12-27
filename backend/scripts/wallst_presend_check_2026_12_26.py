"""Checks before the run7 Wall St write is put to Nimrod (2026-12-26).

Three writes on 12-26 had faults found only afterwards (4 COR rows, 2 SITM
calls, 578 sentences). The run7 plan flips 2,548 results, so before the write
sentence is asked:

  sample  (files only)   a seeded sample of the plan's outcome flips, spread
                         over the groups, plus a few label targets for a hand
                         look; overlap of the plan and the label list with other
                         threads' id lists.
  read    (read-only DB) for the sampled ids: dates, window, target, quote;
                         drift: does every planned row (and its 13-week row)
                         still hold the plan's old values? (the write aborts
                         on any drift); exact site accuracy and 30+ top 20
                         before / after the plan / after plan + labels.
  yahoo   (no DB)        public Yahoo daily closes at the call date's scale
                         (split-adjusted close x splits after the call date),
                         entry and exit by the evaluator's nearest-day rule,
                         the live verdict rule -> right / wrong / cannot tell.

Usage (WSL, from backend/):
  python3 scripts/wallst_presend_check_2026_12_26.py sample --run7 R7 --skip R7/scale_check/skip_ids.txt \\
      --labels LABEL1/label_targets.csv --overlap NAME=PATH ... --out OUT
  READONLY launcher: railway run --service Postgres -- python3 scripts/wallst_presend_check_2026_12_26.py read \\
      --run7 R7 --skip R7/scale_check/skip_ids.txt --labels LABEL1/label_targets.csv --out OUT
  python3 scripts/wallst_presend_check_2026_12_26.py yahoo --run7 R7 --out OUT
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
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
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

SCRIPT_VERSION = "2026-12-26.2"
SEED = 2612
SCORED = ("hit", "near", "miss", "correct", "incorrect")
UA = "Mozilla/5.0 (X11; Linux x86_64) price-check"
SAME_SCALE = 0.10          # a Yahoo entry within 10% of a stored/rebuilt entry is on the same scale
BOUNDARY = 1.0             # a Yahoo move within 1 point of a rule threshold is "boundary"


# ----------------------------------------------------------------- files
def load_plan(run7):
    with gzip.open(os.path.join(os.path.expanduser(run7), "plan_direction.json.gz"), "rt") as fh:
        return json.load(fh)


def load_csv_rows(run7):
    with gzip.open(os.path.join(os.path.expanduser(run7), "plan.csv.gz"), "rt", newline="") as fh:
        return {int(r["id"]): r for r in csv.DictReader(fh)}


def read_ids(path):
    """One id per line, or a csv with an 'id' column."""
    path = os.path.expanduser(path)
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", newline="") as fh:
        first = fh.readline()
        fh.seek(0)
        if "," in first or first.strip().lower() == "id":
            return {int(r["id"]) for r in csv.DictReader(fh) if (r.get("id") or "").strip().isdigit()}
        return {int(x) for x in (ln.strip() for ln in fh) if x.isdigit()}


def label_rows(path):
    with open(os.path.expanduser(path), newline="") as fh:
        return list(csv.DictReader(fh))


_NUM = r"\$?(-?[\d,]+(?:\.\d+)?)"
_TARGET_FORM = re.compile(r"entry " + _NUM + r", ended at " + _NUM)
_DIRECTION_FORM = re.compile(r" at " + _NUM + r", stock moved to " + _NUM)


def summary_prices(text):
    if not text:
        return None, None
    m = _TARGET_FORM.search(text) or _DIRECTION_FORM.search(text)
    return (float(m.group(1).replace(",", "")), float(m.group(2).replace(",", ""))) if m else (None, None)


def flips(plan, skip):
    out = []
    for c in plan["changes"]:
        if c["id"] in skip or "outcome" not in c["after"]:
            continue
        if c["after"]["outcome"] != c["before"].get("outcome"):
            out.append(c)
    return out


def sample(a):
    out = os.path.expanduser(a.out)
    os.makedirs(out, exist_ok=True)
    plan, skip = load_plan(a.run7), read_ids(a.skip)
    fl = flips(plan, skip)
    by_g = defaultdict(list)
    for c in fl:
        by_g[c.get("group", "main")].append(c)
    rnd = random.Random(SEED)
    n = a.n
    # proportional, at least 3 per group that has 3+ flips, every group with a flip gets one
    alloc = {g: max(min(3, len(cs)), round(n * len(cs) / len(fl))) for g, cs in by_g.items()}
    picked = []
    for g in sorted(by_g):
        cs = sorted(by_g[g], key=lambda c: c["id"])
        picked += [(c["id"], "flip", g) for c in rnd.sample(cs, min(alloc[g], len(cs)))]
    labs = label_rows(a.labels)
    by_r = defaultdict(list)
    for r in labs:
        by_r[r["reason"]].append(int(r["id"]))
    for rsn in sorted(by_r):
        for i in rnd.sample(sorted(by_r[rsn]), min(a.hand_per_reason, len(by_r[rsn]))):
            picked.append((i, "label", rsn))
    with open(os.path.join(out, "sample_ids.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "kind", "group"])
        w.writerows(picked)
    planned_ids = {c["id"] for c in plan["changes"] if c["id"] not in skip}
    label_ids = {int(r["id"]) for r in labs}
    overlaps = {}
    for spec in a.overlap or []:
        name, path = spec.split("=", 1)
        ids = read_ids(path)
        overlaps[name] = {"ids_in_file": len(ids), "in_plan_to_write": sorted(ids & planned_ids)[:50],
                          "in_plan_to_write_n": len(ids & planned_ids),
                          "in_labels": sorted(ids & label_ids)[:50], "in_labels_n": len(ids & label_ids)}
    res = {"script": SCRIPT_VERSION, "flips_in_plan_after_skip": len(fl),
           "flips_by_group": {g: len(cs) for g, cs in sorted(by_g.items())},
           "sampled_flips": sum(1 for p in picked if p[1] == "flip"),
           "sampled_by_group": dict(Counter(p[2] for p in picked if p[1] == "flip")),
           "hand_look_labels": sum(1 for p in picked if p[1] == "label"),
           "plan_and_labels_overlap": len(planned_ids & label_ids), "overlaps": overlaps}
    json.dump(res, open(os.path.join(out, "sample.json"), "w"), indent=1)
    return res


# ----------------------------------------------------------------- read-only DB
def read(a):
    import wallst_fix_2026_12_25 as wf
    out = os.path.expanduser(a.out)
    with open(os.path.join(out, "sample_ids.csv"), newline="") as fh:
        picked = list(csv.DictReader(fh))
    plan, skip = load_plan(a.run7), read_ids(a.skip)
    changes = [c for c in plan["changes"] if c["id"] not in skip]
    ids = sorted({int(p["id"]) for p in picked})
    conn = wf.connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SHOW transaction_read_only")
    if cur.fetchone()[0] != "on":
        sys.exit("session is not read-only; stopping")
    rows = wf.fetch_dicts(cur, """
        SELECT p.id, UPPER(p.ticker) AS ticker, p.direction, p.outcome, p.target_price, p.entry_price,
               p.actual_return, p.window_days, p.prediction_date::date AS prediction_date,
               p.evaluation_date::date AS evaluation_date, LEFT(COALESCE(p.context, ''), 220) AS context,
               LEFT(COALESCE(p.evaluation_summary, ''), 220) AS summary, f.name AS forecaster
        FROM predictions p LEFT JOIN forecasters f ON f.id = p.forecaster_id
        WHERE p.id = ANY(%(ids)s)""", {"ids": ids})
    keys = ["id", "ticker", "direction", "outcome", "target_price", "entry_price", "actual_return", "window_days",
            "prediction_date", "evaluation_date", "forecaster", "context", "summary"]
    with open(os.path.join(out, "rows.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    # drift: the write aborts if any planned row or 13-week row moved since the run7 read
    cols = sorted({k for c in changes for k in c["before"]})
    cur.execute(f"SELECT id, {', '.join(cols)} FROM predictions WHERE id = ANY(%s)", ([c["id"] for c in changes],))
    now = {r[0]: dict(zip(cols, r[1:])) for r in cur.fetchall()}
    drift, drift_fields = [], Counter()
    for c in changes:
        if c["id"] not in now:
            drift.append(c["id"])
            drift_fields["row_missing"] += 1
            continue
        bad = [k for k, v in c["before"].items() if wf._norm(now[c["id"]].get(k)) != wf._norm(v)]
        if bad:
            drift.append(c["id"])
            drift_fields.update(bad)
    a13 = [x for x in plan.get("alpha13w", []) if x["prediction_id"] not in skip]
    cur.execute("SELECT prediction_id, alpha_13w FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)",
                ([x["prediction_id"] for x in a13],))
    a_now = {p: wf.f(v) for p, v in cur.fetchall()}
    a_drift = [x["prediction_id"] for x in a13 if wf._norm(a_now.get(x["prediction_id"])) != wf._norm(x["row"]["alpha_13w"])]
    cur.execute("SELECT MAX(computed_at) FROM prediction_alpha_13w") if wf.has_column(
        cur, "prediction_alpha_13w", "computed_at") else cur.execute("SELECT NULL")
    a_last = cur.fetchone()[0]

    # exact impact: visible, non-copy rows; plan (minus skip) then labels
    from routers._prediction_filters import hedged_filter_sql
    nocopy = (" AND NOT COALESCE(p.is_duplicate_copy, FALSE)"
              if wf.has_column(cur, "predictions", "is_duplicate_copy") else "")
    vis = wf.fetch_dicts(cur, "SELECT p.id, p.forecaster_id, p.outcome FROM predictions p WHERE TRUE"
                         + hedged_filter_sql("p") + nocopy)
    conn.rollback()
    conn.close()
    gone = set(drift) | set(a_drift)
    new_out = {c["id"]: c["after"]["outcome"] for c in changes if "outcome" in c["after"] and c["id"] not in gone}
    lab = {int(r["id"]) for r in label_rows(a.labels)}

    def state(stage):
        byf, allo = defaultdict(list), []
        for r in vis:
            o = r["outcome"]
            if stage >= 1:
                o = new_out.get(r["id"], o)
            if stage >= 2 and r["id"] in lab:
                o = "unresolved"
            byf[r["forecaster_id"]].append(o)
            allo.append(o)
        acc, n = wf.acc_of(allo)
        top = [f for _, f in sorted(((wf.acc_of(o)[0], f) for f, o in byf.items() if wf.acc_of(o)[1] >= 30),
                                    key=lambda x: (-x[0], x[1]))[:20]]
        cross = {f for f, o in byf.items() if wf.acc_of(o)[1] >= 30}
        return {"accuracy": round(acc, 3), "scored": n, "top20": top, "forecasters_30plus": len(cross),
                "by_f": {f: wf.acc_of(o) for f, o in byf.items()}}

    s0, s1, s2 = state(0), state(1), state(2)

    def moves(x, y):
        d = [(y["by_f"][f][0] - x["by_f"][f][0]) for f in x["by_f"]
             if x["by_f"][f][1] >= 30 and y["by_f"].get(f, (None, 0))[1] >= 30
             and x["by_f"][f][0] is not None and y["by_f"][f][0] is not None]
        return {"move_1pt_or_more": sum(1 for v in d if abs(v) >= 1), "move_5pt_or_more": sum(1 for v in d if abs(v) >= 5)}

    impact = {
        "visible_rows": len(vis),
        "before": {k: s0[k] for k in ("accuracy", "scored", "forecasters_30plus")},
        "after_plan": {k: s1[k] for k in ("accuracy", "scored", "forecasters_30plus")},
        "after_plan_and_labels": {k: s2[k] for k in ("accuracy", "scored", "forecasters_30plus")},
        "top20_kept_after_plan": len(set(s0["top20"]) & set(s1["top20"])),
        "top20_kept_after_both": len(set(s0["top20"]) & set(s2["top20"])),
        "top20_left_after_both": sorted(set(s0["top20"]) - set(s2["top20"])),
        "top20_new_after_both": sorted(set(s2["top20"]) - set(s0["top20"])),
        "moves_30plus_after_both": moves(s0, s2)}
    # a skip list that leaves out every drifted row, so the write cannot abort on them
    sp = os.path.join(out, "skip_plus_drift.txt")
    with open(sp, "w") as fh:
        fh.write("".join(f"{i}\n" for i in sorted(skip | set(drift) | set(a_drift))))
    left = len([c for c in changes if c["id"] not in set(drift) | set(a_drift)])
    res = {"script": SCRIPT_VERSION, "sample_rows_read": len(rows),
           "skip_plus_drift_file": sp, "skip_plus_drift_sha256": wf.sha256_file(sp),
           "rows_left_to_write_after_drift": left,
           "planned_rows_checked": len(changes), "drift_rows": len(drift), "drift_first": drift[:20],
           "drift_fields": dict(drift_fields), "alpha13w_checked": len(a13), "alpha13w_drift": len(a_drift),
           "alpha13w_drift_first": a_drift[:20], "alpha13w_last_computed": str(a_last), "impact": impact}
    json.dump(res, open(os.path.join(out, "read.json"), "w"), indent=1, default=str)
    return res


# ----------------------------------------------------------------- Yahoo
def yahoo_symbol(tk):
    if "." in tk:
        base, suf = tk.rsplit(".", 1)
        if suf in ("A", "B", "C", "D", "E") and base.isalpha():
            return f"{base}-{suf}"
    return tk


def parse_chart(js):
    res = (js.get("chart") or {}).get("result")
    if not res:
        if (js.get("chart") or {}).get("error"):
            return None
        raise ValueError("unknown Yahoo answer shape")
    r = res[0]
    ts = r.get("timestamp") or []
    off = int((r.get("meta") or {}).get("gmtoffset") or 0)
    closes = (((r.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    if len(closes) != len(ts):
        raise ValueError("timestamp and close lengths differ")
    adj = {dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date(): float(c)
           for t, c in zip(ts, closes) if c is not None and c > 0}
    splits = []
    for s in ((r.get("events") or {}).get("splits") or {}).values():
        num, den = float(s.get("numerator") or 0), float(s.get("denominator") or 0)
        if num > 0 and den > 0:
            splits.append((dt.datetime.fromtimestamp(int(s["date"]) + off, dt.timezone.utc).date(), num / den))
    return adj, sorted(splits)


def fetch(tk, start, end, cache_dir, stats):
    cache = os.path.join(cache_dir, f"{tk.replace('/', '_')}.json")
    if os.path.exists(cache):
        js = json.load(open(cache))
        stats["from cache"] += 1
    else:
        p1 = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
        p2 = int(dt.datetime.combine(end, dt.time(), dt.timezone.utc).timestamp())
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo_symbol(tk))}"
               f"?period1={p1}&period2={p2}&interval=1d&events=split&includeAdjustedClose=false")
        js = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    js = json.loads(resp.read().decode())
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    js = {"chart": {"result": None, "error": {"code": "404"}}}
                    break
                if e.code in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(5 * (attempt + 1))
                    continue
                stats[f"http {e.code}"] += 1
                return None
            except (urllib.error.URLError, TimeoutError):
                if attempt < 3:
                    time.sleep(3 * (attempt + 1))
                    continue
                stats["network error"] += 1
                return None
        time.sleep(0.35)
        if js is None:
            return None
        os.makedirs(cache_dir, exist_ok=True)
        json.dump(js, open(cache, "w"))
    parsed = parse_chart(js)
    if not parsed or not parsed[0]:
        stats["no data"] += 1
        return None
    stats["with data"] += 1
    return parsed


def call_scale(parsed, call_date):
    adj, splits = parsed
    f = 1.0
    for sd, k in splits:
        if sd > call_date:
            f *= k
    return {d: c * f for d, c in adj.items()}


def closest(ser, day, max_days=5):
    """The evaluator's nearest-day rule: exact day, else nearest within max_days, earlier wins a tie."""
    if day in ser:
        return day, ser[day]
    for g in range(1, max_days + 1):
        for d in (day - dt.timedelta(days=g), day + dt.timedelta(days=g)):
            if d in ser:
                return d, ser[d]
    return None, None


def boundary(direction, entry, exit_, target, window_days):
    """Is the Yahoo result within BOUNDARY points of a threshold of the rule?"""
    from jobs.historical_evaluator import _MIN_MOVEMENT, _TOLERANCE, _get_tolerance
    from services.target_sanity import sanity_check_target
    t = sanity_check_target(entry, target, window_days, direction=direction)
    raw = (exit_ - entry) / entry * 100
    w = window_days or 90
    edges = [0.0, _get_tolerance(w, _MIN_MOVEMENT), -_get_tolerance(w, _MIN_MOVEMENT)]
    if direction == "neutral":
        edges += [5.0, -5.0, 10.0, -10.0]
    if t:
        edges.append((t - entry) / entry * 100)
        tol = _get_tolerance(w, _TOLERANCE)
        edges += [(t * (1 - tol / 100) - entry) / entry * 100, (t * (1 + tol / 100) - entry) / entry * 100]
    return min(abs(raw - e) for e in edges) <= BOUNDARY


def yahoo(a):
    from services.verdict_rule import verdict
    out = os.path.expanduser(a.out)
    plan = {c["id"]: c for c in load_plan(a.run7)["changes"]}
    csvr = load_csv_rows(a.run7)
    with open(os.path.join(out, "sample_ids.csv"), newline="") as fh:
        picked = list(csv.DictReader(fh))
    with open(os.path.join(out, "rows.csv"), newline="") as fh:
        rows = {int(r["id"]): r for r in csv.DictReader(fh)}
    span = {}
    for r in rows.values():
        if r["prediction_date"] and r["evaluation_date"]:
            p0, p1 = dt.date.fromisoformat(r["prediction_date"]), dt.date.fromisoformat(r["evaluation_date"])
            lo, hi = span.get(r["ticker"], (p0, p1))
            span[r["ticker"]] = (min(lo, p0), max(hi, p1))
    stats, ys = Counter(), {}
    for tk, (lo, hi) in sorted(span.items()):
        # up to today: Yahoo lists only the splits inside the asked range, and
        # call_scale needs every split after the call date (12-26 lesson: an end
        # at eval + 15 days left 6 of 160 rows at today's scale)
        ys[tk] = fetch(tk, lo - dt.timedelta(days=15), dt.date.today() + dt.timedelta(days=1),
                       os.path.join(out, "yahoo"), stats)
    lines = []
    for p in picked:
        i = int(p["id"])
        r, c, cr = rows.get(i), plan.get(i), csvr.get(i, {})
        line = {"id": i, "kind": p["kind"], "group": p["group"]}
        if not r:
            lines.append({**line, "class": "cannot tell: row not read"})
            continue
        stored_entry = float(r["entry_price"]) if r["entry_price"] else None
        target = float(r["target_price"]) if r["target_price"] else None
        wd = int(r["window_days"]) if r["window_days"] else None
        if p["kind"] == "flip":
            new_dir = c["after"].get("direction") or cr.get("new_direction") or r["direction"]
            planned = c["after"]["outcome"]
            ours, ours_exit = summary_prices(c["after"].get("evaluation_summary"))
        else:
            new_dir, planned, ours, ours_exit = (cr.get("new_direction") or r["direction"]), "label", None, None
        line.update({"ticker": r["ticker"], "forecaster": r["forecaster"], "call": r["prediction_date"],
                     "eval": r["evaluation_date"], "window": wd, "dir_now": r["direction"], "dir_new": new_dir,
                     "outcome_now": r["outcome"], "planned": planned, "target": target,
                     "stored_entry": stored_entry, "our_entry": ours, "our_exit": ours_exit,
                     "context": r["context"][:140]})
        parsed = ys.get(r["ticker"])
        if not parsed or not r["prediction_date"] or not r["evaluation_date"]:
            lines.append({**line, "class": "cannot tell: no Yahoo data"})
            continue
        cd, ed = dt.date.fromisoformat(r["prediction_date"]), dt.date.fromisoformat(r["evaluation_date"])
        ser = call_scale(parsed, cd)
        d0, y_entry = closest(ser, cd)
        d1, y_exit = closest(ser, ed)
        if not y_entry or not y_exit:
            lines.append({**line, "class": "cannot tell: no Yahoo close near the dates"})
            continue
        y_out, y_raw, _ = verdict(new_dir, y_entry, y_exit, target, wd)
        y_old, _, _ = verdict(r["direction"], y_entry, y_exit, target, wd)
        line.update({"y_entry": round(y_entry, 4), "y_exit": round(y_exit, 4), "y_entry_day": str(d0),
                     "y_exit_day": str(d1), "y_outcome": y_out, "y_outcome_old_direction": y_old})
        near_ours = ours and abs(y_entry / ours - 1) <= SAME_SCALE
        near_stored = stored_entry and abs(y_entry / stored_entry - 1) <= SAME_SCALE
        if p["kind"] == "label":
            cls = "label: Yahoo gives " + y_out + (" (stored entry fits Yahoo)" if near_stored else
                                                   " (stored entry does NOT fit Yahoo)")
        elif near_ours:
            if y_out == planned:
                cls = "right"
            else:
                cls = "wrong: boundary" if boundary(new_dir, y_entry, y_exit, target, wd) else "wrong"
        elif near_stored:
            cls = "wrong: our price scale" if y_out != planned else "right outcome, our entry off scale"
        else:
            cls = "cannot tell: Yahoo price fits neither entry"
        line["class"] = cls
        lines.append(line)
    keys = ["id", "kind", "group", "ticker", "forecaster", "call", "eval", "window", "dir_now", "dir_new",
            "outcome_now", "planned", "y_outcome", "y_outcome_old_direction", "class", "target", "stored_entry",
            "our_entry", "y_entry", "our_exit", "y_exit", "y_entry_day", "y_exit_day", "context"]
    with open(os.path.join(out, "yahoo_rows.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(lines)
    fl = [x for x in lines if x["kind"] == "flip"]
    decided = [x for x in fl if not x["class"].startswith("cannot tell")]
    wrong = [x for x in decided if x["class"].startswith("wrong")]
    res = {"script": SCRIPT_VERSION, "yahoo": dict(stats), "sampled_flips": len(fl),
           "class": dict(Counter(x["class"] for x in fl)),
           "decided": len(decided), "wrong": len(wrong),
           "wrong_share_of_decided": round(len(wrong) / len(decided) * 100, 1) if decided else None,
           "old_stored_right_where_decided": sum(1 for x in decided if x.get("y_outcome_old_direction") == x["outcome_now"]),
           "class_by_group": {g: dict(Counter(x["class"] for x in fl if x["group"] == g))
                              for g in sorted({x["group"] for x in fl})},
           "labels": dict(Counter(x["class"] for x in lines if x["kind"] == "label"))}
    json.dump(res, open(os.path.join(out, "yahoo.json"), "w"), indent=1)
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--run7", required=True)
    s.add_argument("--skip", required=True)
    s.add_argument("--labels", required=True)
    s.add_argument("--n", type=int, default=150)
    s.add_argument("--hand-per-reason", type=int, default=3)
    s.add_argument("--overlap", action="append", help="NAME=PATH (ids one per line, or csv with id column)")
    s.add_argument("--out", required=True)
    r = sub.add_parser("read")
    r.add_argument("--run7", required=True)
    r.add_argument("--skip", required=True)
    r.add_argument("--labels", required=True)
    r.add_argument("--out", required=True)
    y = sub.add_parser("yahoo")
    y.add_argument("--run7", required=True)
    y.add_argument("--out", required=True)
    a = ap.parse_args()
    res = {"sample": sample, "read": read, "yahoo": yahoo}[a.cmd](a)
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
