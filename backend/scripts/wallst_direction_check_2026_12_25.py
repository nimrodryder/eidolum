#!/usr/bin/env python3
"""Why do Wall St calls store a direction opposite to their own rating? (12-25)

READ ONLY. A read-only session, SELECT only; writes files, never the database.
There is no apply mode: a fix comes later as its own script, after Nimrod's
typed approval of the numbers this dry run prints.

Found by check 5 of the nightly replay check (jobs/replay_check, PR 220): in
the first run, 30,567 Wall St rows carried a direction other than the one
their own rating word says ("Maintains Outperform" stored bearish).

Two writers in the code history can do this (see
/mnt/project-files/row-text-check/CAUSE_direction_vs_rating.md):

  old_target_rule  2026-03-29..04-11 the evaluators set direction from target
                   vs entry_price and wrote it back (79f4d2f3, e4c8aeb9);
                   Benzinga entry_price then held the PRIOR target (bc74825).
                   Only rows that existed before ~2026-04-12 can carry it.
  boot_phase3      main.py startup "Reclassify hold/neutral", phase 3: on EVERY
                   API boot, direction = 'neutral' where the context says
                   Maintains/Reaffirms and the target is within 3% of
                   entry_price, whatever the rating; no re-score.

Part 1 (investigate) counts, for every Wall St row whose rating word and
stored direction differ: site visibility, copies, scored, by source, by
(stored, rating, context sentiment word), by created month, and which writer
fits. Part 2 (plan) rebuilds each changed scored verdict from price_bars with
the rating's direction (services/verdict_rule.rescore_from_bars, the stage A
path, splits from fmp_splits), lists holds, and the impact on the site's
accuracy, the analysts with 30+ checked calls and the alpha board.

Usage (on the PC, from backend/ of a checkout of this branch):
  railway run --service Postgres -- python scripts/wallst_direction_check_2026_12_25.py --out ~/eidolum-ops/wallst-direction/run1

Environment: DATABASE_PUBLIC_URL (else DATABASE_URL; never printed).
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict

# Count like the site: hidden Wall St copies are not shown (12-25: a run with
# only the database address counted the 196k copies, the switch defaults off).
os.environ["HIDE_DUPLICATE_COPIES"] = "on"

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import wallst_fix_2026_12_25 as wf               # noqa: E402
from services import row_text_check as rtc       # noqa: E402
from services import verdict_rule as vr          # noqa: E402

SCRIPT_VERSION = "2026-12-25.2"
SCORED = wf.SCORED
OLD_RULE_END = dt.date(2026, 4, 12)      # direction_classifier.classify shipped 04-11
OLD_RULE_START = dt.date(2026, 3, 29)
BOOT_TOL = 0.03
SAMPLE_N = 40
SEED = 20261225


# ----------------------------------------------------------------- pure parts

def parse_context(ctx: str):
    """(sentiment word, rating direction, description) from a Wall St context,
    or None when the context is not in the formatter's shape."""
    m = rtc.WALLST_CONTEXT.match(rtc._norm(ctx or ""))
    if not m:
        return None
    return m.group(1).lower(), rtc.rating_direction(m.group(2)), m.group(2)


def is_maintains(ctx: str) -> bool:
    return "Maintains" in (ctx or "") or "Reaffirms" in (ctx or "")


def writer_bucket(r: dict, rating_dir: str) -> str:
    """Which known writer fits a mismatched row (a fit, not a proof)."""
    d = r["direction"]
    tg, en = wf.f(r["target_price"]), wf.f(r["entry_price"])
    near = bool(tg and en and en > 0 and abs(tg - en) / en < BOOT_TOL)
    if d == "neutral" and rating_dir in ("bullish", "bearish") and near and is_maintains(r["context"]):
        return "boot_phase3"
    created = r.get("created_day")
    if d in ("bullish", "bearish") and created is not None and created < OLD_RULE_END:
        return "old_target_rule"
    if d in ("bullish", "bearish") and created is None:
        return "old_target_rule_no_created_at"
    return "other"


def target_side(r: dict):
    tg, en = wf.f(r["target_price"]), wf.f(r["entry_price"])
    if not (tg and en and tg > 0 and en > 0):
        return None
    if tg > en * 1.03:
        return "bullish"
    if tg < en * 0.97:
        return "bearish"
    return "flat"


def plan_hold(r: dict, new_dir: str, sentiment: str | None) -> str | None:
    """Why a row is NOT in the main plan (None = in the plan)."""
    sent_dir = {"bullish": "bullish", "bearish": "bearish", "neutral": "neutral"}.get(sentiment or "")
    if sent_dir and sent_dir != new_dir:
        return "context_sentiment_disagrees_with_rating"
    side = target_side(r)
    if new_dir in ("bullish", "bearish") and side in ("bullish", "bearish") and side != new_dir:
        return "rating_and_target_disagree"
    tg, en = wf.f(r["target_price"]), wf.f(r["entry_price"])
    if (new_dir != "neutral" and tg and en and en > 0 and abs(tg - en) / en < BOOT_TOL
            and is_maintains(r["context"])):
        return "boot_phase3_would_undo"
    return None


# ----------------------------------------------------------------- loading

def load(cur):
    from routers._prediction_filters import hedged_filter_sql
    vis = "TRUE" + hedged_filter_sql("p")
    dup = "COALESCE(p.is_duplicate_copy, FALSE)" if wf.has_column(cur, "predictions", "is_duplicate_copy") else "FALSE"
    created = "p.created_at::date" if wf.has_column(cur, "predictions", "created_at") else "NULL::date"
    dup_of = "p.duplicate_of_id" if wf.has_column(cur, "predictions", "duplicate_of_id") else "NULL::int"
    return wf.fetch_dicts(cur, f"""
        SELECT p.id, p.forecaster_id, UPPER(p.ticker) AS ticker, p.direction, p.outcome, p.verified_by,
               COALESCE(p.context, '') AS context, p.target_price, p.entry_price, p.actual_return,
               p.window_days, p.prediction_date::date AS prediction_date,
               p.evaluation_date::date AS evaluation_date, p.evaluated_at::date AS evaluated_day,
               {created} AS created_day, LEFT(COALESCE(p.evaluation_summary, ''), 300) AS summary,
               {dup} AS is_copy, {dup_of} AS duplicate_of_id, ({vis}) AS visible,
               COALESCE(p.prediction_category, 'ticker_call') AS prediction_category,
               COALESCE(p.sector, '') AS sector
        FROM predictions p
        WHERE {wf.WALLST_SQL}
    """)


# ----------------------------------------------------------------- report

def month(d):
    return d.strftime("%Y-%m") if d else "none"


ENTRY_IN_SUMMARY = re.compile(r"entry \$([\d,]+(?:\.\d+)?)")


def investigate(rows):
    out = {}
    mism = []
    for r in rows:
        pc = parse_context(r["context"])
        r["_pc"] = pc
        if pc and pc[1] and pc[1] != r["direction"]:
            mism.append(r)
    vis = [r for r in mism if r["visible"] and not r["is_copy"]]
    out["wallst_rows"] = len(rows)
    out["wallst_rows_parsed"] = sum(1 for r in rows if r["_pc"])
    out["mismatch_all"] = len(mism)
    out["mismatch_copies"] = sum(1 for r in mism if r["is_copy"])
    out["mismatch_on_site"] = len(vis)
    out["mismatch_on_site_scored"] = sum(1 for r in vis if r["outcome"] in SCORED)
    out["mismatch_on_site_by_outcome"] = dict(Counter(r["outcome"] for r in vis))
    out["mismatch_on_site_by_source"] = dict(Counter(r["verified_by"] or "article" for r in vis))
    trip = Counter((r["direction"], r["_pc"][1], r["_pc"][0]) for r in vis)
    out["on_site_stored_x_rating_x_sentiment"] = {"|".join(k): v for k, v in trip.most_common()}
    out["on_site_by_writer_fit"] = dict(Counter(writer_bucket(r, r["_pc"][1]) for r in vis))
    out["on_site_target_side_vs_stored"] = dict(Counter(
        f"{r['direction']}|target_side={target_side(r)}" for r in vis))

    # timing: rate of mismatch among all shown Wall St rows by created month
    shown = [r for r in rows if r["visible"] and not r["is_copy"] and r["_pc"] and r["_pc"][1]]
    tot, bad = Counter(), Counter()
    for r in shown:
        k = month(r["created_day"])
        tot[k] += 1
        if r["_pc"][1] != r["direction"]:
            bad[k] += 1
    out["by_created_month"] = {k: {"shown": tot[k], "mismatch": bad[k], "pct": round(100 * bad[k] / tot[k], 2)}
                               for k in sorted(tot)}
    before = [r for r in shown if r["created_day"] and r["created_day"] < OLD_RULE_END]
    after = [r for r in shown if r["created_day"] and r["created_day"] >= OLD_RULE_END]
    for name, grp in (("created_before_2026_04_12", before), ("created_from_2026_04_12", after)):
        n = len(grp)
        b = sum(1 for r in grp if r["_pc"][1] != r["direction"] and r["direction"] != "neutral")
        out[name] = {"shown": n, "mismatch_bull_bear": b, "pct": round(100 * b / n, 2) if n else None}
    tot2, bad2 = Counter(), Counter()
    for r in shown:
        k = month(r["evaluated_day"])
        tot2[k] += 1
        if r["_pc"][1] != r["direction"]:
            bad2[k] += 1
    out["by_evaluated_month"] = {k: {"shown": tot2[k], "mismatch": bad2[k]} for k in sorted(tot2)}

    # old entry in the summary text, where an old summary survived
    test = Counter()
    for r in vis:
        if r["direction"] not in ("bullish", "bearish"):
            continue
        m = ENTRY_IN_SUMMARY.search(r["summary"] or "")
        tg = wf.f(r["target_price"])
        if not m or not tg:
            test["no_entry_in_summary"] += 1
            continue
        old = float(m.group(1).replace(",", ""))
        side = "bullish" if tg > old else ("bearish" if tg < old else "flat")
        test["summary_entry_side_matches_stored" if side == r["direction"] else "summary_entry_side_differs"] += 1
    out["summary_entry_test"] = dict(test)

    # boot phase 3 footprint today, on every Wall St row (not only mismatches)
    out["boot_phase3_would_touch_today"] = sum(
        1 for r in rows if r["direction"] != "neutral" and is_maintains(r["context"])
        and wf.f(r["target_price"]) and wf.f(r["entry_price"]) and wf.f(r["entry_price"]) > 0
        and abs(wf.f(r["target_price"]) - wf.f(r["entry_price"])) / wf.f(r["entry_price"]) < BOOT_TOL)
    out["boot_phase3_fit_neutral_with_bull_bear_rating_on_site"] = out["on_site_by_writer_fit"].get("boot_phase3", 0)
    return out, mism


def build_plan(cur, mism, splits):
    """One line per mismatched row on the site."""
    vis = [r for r in mism if r["visible"] and not r["is_copy"]]
    need = {r["ticker"] for r in vis if r["outcome"] in SCORED}
    series = wf.load_bars(cur, need)
    lines = []
    for r in vis:
        new = r["_pc"][1]
        hold = plan_hold(r, new, r["_pc"][0])
        line = {"id": r["id"], "forecaster_id": r["forecaster_id"], "ticker": r["ticker"],
                "source": r["verified_by"] or "article", "old_direction": r["direction"], "new_direction": new,
                "old_outcome": r["outcome"], "new_outcome": r["outcome"], "status": "direction_only",
                "hold": hold, "writer_fit": writer_bucket(r, new), "context": r["context"][:200],
                "target": wf.f(r["target_price"]), "entry": wf.f(r["entry_price"])}
        if r["outcome"] in SCORED and r["prediction_date"] and r["evaluation_date"]:
            s = series.get(r["ticker"])
            if s is None:
                line["status"] = "needs_review:no_bars"
            else:
                sp = splits.get(r["ticker"], {})
                kw = dict(call_date=r["prediction_date"], eval_date=r["evaluation_date"],
                          target=wf.f(r["target_price"]), window_days=r["window_days"], series=s, splits=sp)
                old = vr.rescore_from_bars(direction=r["direction"], **kw)
                res = vr.rescore_from_bars(direction=new, **kw)
                line["rebuilt_old_outcome"] = old.get("outcome")
                if res["status"] != "ok":
                    line["status"] = "needs_review:" + res["reason"]
                else:
                    line["status"] = "rescored"
                    line["new_outcome"] = res["outcome"]
                    line["rebuilt_old_matches_stored"] = old.get("outcome") == r["outcome"]
                    if not line["rebuilt_old_matches_stored"] and not line["hold"]:
                        # the rebuild disagrees with the stored verdict even
                        # with the OLD direction: a verdict change here would
                        # not come from the direction alone (12-25 run 1:
                        # 3,420 of 25,499)
                        line["hold"] = "rebuild_old_differs_from_stored"
        lines.append(line)
    return lines


def impact(cur, rows, plan):
    final_dir = {p["id"]: p["new_direction"] for p in plan if not p["hold"] and p["status"] in ("rescored", "direction_only")}
    final_out = {p["id"]: p["new_outcome"] for p in plan if p["id"] in final_dir}
    from routers._prediction_filters import hedged_filter_sql
    # copies left out by the column too: the filter's own column check can
    # miss it (it asks database.engine, which may point elsewhere)
    nocopy = (" AND NOT COALESCE(p.is_duplicate_copy, FALSE)"
              if wf.has_column(cur, "predictions", "is_duplicate_copy") else "")
    allv = wf.fetch_dicts(cur, "SELECT p.id, p.forecaster_id, p.outcome FROM predictions p WHERE TRUE"
                          + hedged_filter_sql("p") + nocopy)
    imp = {"rows_changed_direction": len(final_dir),
           "rows_changed_outcome": sum(1 for p in plan if p["id"] in final_dir and p["new_outcome"] != p["old_outcome"])}
    imp["site_accuracy_before"] = round(wf.acc_of(r["outcome"] for r in allv)[0], 2)
    imp["site_accuracy_after"] = round(wf.acc_of(final_out.get(r["id"], r["outcome"]) for r in allv)[0], 2)
    byf = defaultdict(list)
    for r in allv:
        byf[r["forecaster_id"]].append(r)
    cur.execute("SELECT id, name, COALESCE(firm, '') FROM forecasters")
    names = {a: (b, c) for a, b, c in cur.fetchall()}
    movers = []
    for fid, rs in byf.items():
        a0, n0 = wf.acc_of(r["outcome"] for r in rs)
        a1, n1 = wf.acc_of(final_out.get(r["id"], r["outcome"]) for r in rs)
        if n0 >= 30 or n1 >= 30:
            movers.append((fid, *names.get(fid, ("", "")), a0, n0, a1, n1))
    both = [m for m in movers if m[4] >= 30 and m[6] >= 30]
    imp["forecasters_30plus"] = len(both)
    imp["move_ge_1pt"] = sum(1 for m in both if abs(m[5] - m[3]) >= 1)
    imp["move_ge_5pt"] = sum(1 for m in both if abs(m[5] - m[3]) >= 5)
    imp["cross_50pct_up"] = sum(1 for m in both if m[3] < 50 <= m[5])
    imp["cross_50pct_down"] = sum(1 for m in both if m[5] < 50 <= m[3])
    top0 = {m[0] for m in sorted(both, key=lambda m: (-m[3], -m[4]))[:20]}
    top1 = {m[0] for m in sorted(both, key=lambda m: (-m[5], -m[6]))[:20]}
    imp["accuracy_top20_kept"] = len(top0 & top1)
    mv = sorted(both, key=lambda m: m[5] - m[3])
    imp["_movers"] = [(m[0], m[1], m[2], round(m[3], 1), m[4], round(m[5], 1), m[6], round(m[5] - m[3], 1))
                      for m in mv[:25] + mv[-25:]]

    # alpha board: bullish rows only, alpha signed by direction (refresh_alpha_13w)
    al = wf.fetch_dicts(cur, f"""
        SELECT a.prediction_id AS pid, p.forecaster_id AS fid, p.direction, a.alpha_13w FROM prediction_alpha_13w a
        JOIN predictions p ON p.id = a.prediction_id
        WHERE a.window_close <= CURRENT_DATE AND a.window_close > CURRENT_DATE - 730
          {hedged_filter_sql('p')}{nocopy}""")

    def board(items):
        g = defaultdict(list)
        for fid, a in items:
            g[fid].append(a)
        b = [(fid, sum(v) / (len(v) + 20), len(v)) for fid, v in g.items() if len(v) >= 10]
        b.sort(key=lambda t: (-t[1], -t[2], t[0]))
        return [x[0] for x in b]
    before = [(x["fid"], float(x["alpha_13w"])) for x in al if x["direction"] == "bullish"]
    after, no_alpha_row = [], 0
    for x in al:
        d0 = x["direction"]
        d1 = final_dir.get(x["pid"], d0)
        a = float(x["alpha_13w"])
        if d1 == "bullish":
            after.append((x["fid"], a if d0 == "bullish" else -a if d0 == "bearish" else a))
    have = {x["pid"] for x in al}
    recent = {r["id"] for r in rows if r["prediction_date"]
              and r["prediction_date"] > dt.date.today() - dt.timedelta(days=730 + 91)}
    no_alpha_row = sum(1 for pid, d in final_dir.items() if d == "bullish" and pid not in have and pid in recent)
    b0, b1 = board(before), board(after)
    imp["alpha_top20_same_people"] = len(set(b0[:20]) & set(b1[:20]))
    imp["alpha_top100_same_people"] = len(set(b0[:100]) & set(b1[:100]))
    imp["alpha_new_bullish_rows_in_board_window_without_alpha_row"] = no_alpha_row
    imp["hidden_copies_of_changed_rows"] = sum(1 for r in rows if r.get("is_copy") and r.get("duplicate_of_id") in final_dir)
    return imp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = os.path.expanduser(a.out)
    os.makedirs(out, exist_ok=True)
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    conn = wf.connect(readonly=True)
    cur = conn.cursor()
    cur.execute("SHOW transaction_read_only")
    ro = cur.fetchone()[0]
    if ro != "on":
        sys.exit(f"session is not read-only ({ro}); stopping")
    rows = load(cur)
    wf.log("wallst rows", len(rows))
    inv, mism = investigate(rows)
    splits = wf.load_splits(cur)
    plan = build_plan(cur, mism, splits)
    imp = impact(cur, rows, plan)
    conn.rollback()
    conn.close()

    movers = imp.pop("_movers")
    st = Counter(p["status"].split(":")[0] for p in plan)
    reasons = Counter(p["status"] for p in plan if p["status"].startswith("needs_review"))
    flips = Counter(f"{p['old_outcome']}->{p['new_outcome']}" for p in plan
                    if not p["hold"] and p["status"] == "rescored")
    rebuild_ok = [p["rebuilt_old_matches_stored"] for p in plan if "rebuilt_old_matches_stored" in p]
    summary = {
        "script": SCRIPT_VERSION, "started": started,
        "finished": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "read_only_session": ro, "investigate": inv,
        "plan": {"rows_on_site": len(plan), "status": dict(st), "needs_review": dict(reasons),
                 "holds": dict(Counter(p["hold"] or "in_plan" for p in plan)),
                 "in_plan_by_writer_fit": dict(Counter(p["writer_fit"] for p in plan if not p["hold"])),
                 "outcome_changes_in_plan": dict(flips.most_common()),
                 "rebuild_with_old_direction_matches_stored": f"{sum(rebuild_ok)}/{len(rebuild_ok)}",
                 "held_rebuild_differs_by_stored_to_rebuilt_old": dict(Counter(
                     f"{p['old_outcome']}->{p.get('rebuilt_old_outcome')}" for p in plan
                     if p["hold"] == "rebuild_old_differs_from_stored").most_common(12))},
        "impact_in_plan_only": imp,
    }
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    with gzip.open(os.path.join(out, "plan.csv.gz"), "wt", newline="") as fh:
        import csv
        keys = ["id", "forecaster_id", "ticker", "source", "old_direction", "new_direction", "old_outcome",
                "new_outcome", "rebuilt_old_outcome", "status", "hold", "writer_fit", "target", "entry", "context"]
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(plan)
    wf.write_csv(os.path.join(out, "movers_accuracy.csv"),
                 ["forecaster_id", "name", "firm", "acc_before", "checked_before", "acc_after", "checked_after", "change_pts"],
                 movers)
    rnd = random.Random(SEED)
    pick = rnd.sample(plan, min(SAMPLE_N, len(plan)))
    wf.write_csv(os.path.join(out, "sample_for_hand_check.csv"),
                 ["id", "ticker", "source", "old_direction", "new_direction", "old_outcome", "new_outcome",
                  "status", "hold", "writer_fit", "target", "entry", "context"],
                 [(p["id"], p["ticker"], p["source"], p["old_direction"], p["new_direction"], p["old_outcome"],
                   p["new_outcome"], p["status"], p["hold"], p["writer_fit"], p["target"], p["entry"], p["context"])
                  for p in pick])
    for name in ("summary.json", "plan.csv.gz", "movers_accuracy.csv", "sample_for_hand_check.csv"):
        wf.log(name, wf.sha256_file(os.path.join(out, name)))
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
