#!/usr/bin/env python3
"""Why do Wall St calls store a direction opposite to their own rating? (12-25)

READ ONLY. A read-only session, SELECT only; writes files, never the database.
The dry run never writes; --apply writes only the plan file Nimrod approved
(its sha256), after a check that every row still holds the planned old values,
with a backup and an append-only change log; --undo puts the backup back.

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
  # 1. dry run (read-only): reports + plan_direction.json.gz + its change log
  railway run --service Postgres -- python scripts/wallst_direction_check_2026_12_25.py --out ~/eidolum-ops/wallst-direction/run3
  # 2. apply, ONLY after Nimrod's typed approval of that plan's numbers, and only
  #    once the boot block is gone (PR 224 merged and deployed):
  railway run --service Postgres -- python scripts/wallst_direction_check_2026_12_25.py --apply RUN_DIR \
      --confirm <plan sha256> --approved-by <id of his message>
  # 3. undo (its own typed approval); without --confirm-undo it only checks
  railway run --service Postgres -- python scripts/wallst_direction_check_2026_12_25.py --undo RUN_DIR/backup_<ts>.json.gz \
      [--confirm-undo --approved-by <id>]

Environment: DATABASE_PUBLIC_URL (else DATABASE_URL; never printed).
"""
from __future__ import annotations

import argparse
import contextlib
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

SCRIPT_VERSION = "2026-12-26.13"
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
        if not RATING_WINS[0]:
            return "rating_and_target_disagree"
        if not target_within_2x(r):
            # entry likely on a split-adjusted scale: belongs to the split fix
            return "target_far_from_entry_split_suspect"
        # rating wins; services/target_sanity drops the wrong-side target, so
        # the rescore is on direction only (his pick 12-26)
    tg, en = wf.f(r["target_price"]), wf.f(r["entry_price"])
    if (new_dir != "neutral" and tg and en and en > 0 and abs(tg - en) / en < BOOT_TOL
            and is_maintains(r["context"]) and not BOOT_WRITER_REMOVED[0]):
        return "boot_phase3_would_undo"
    return None


# The boot block that set these rows neutral was removed by PR 224 (merged
# and deployed 12-25 12:42 UTC; tests/test_no_boot_direction_writes.py keeps
# any startup write of predictions.direction out). With --boot-writer-removed
# (version .5) the dry run plans those 3,595 rows too; without it they stay
# held as in .4.
BOOT_WRITER_REMOVED = [False]

# --rating-wins (version .9, Nimrod's pick 12-26 11:18 UTC): rows whose rating
# and target point opposite ways take the rating's direction and are scored
# on direction only (services/target_sanity drops a target more than 3% on
# the other side of the entry). Rows whose target and entry are more than 2x
# apart stay held: their entry is likely on a split-adjusted scale.
RATING_WINS = [False]


# --split-scale (version .10): a row held as target_far_from_entry_split_suspect
# is looked at again with the entry on the CALL's price scale (rescore_from_bars
# undoes every later split from fmp_splits, each confirmed in the bars). The
# stored entry_price is on the adjusted scale and the target is nominal, so the
# stored direction (target vs adjusted entry) was decided on mixed scales.
SPLIT_SCALE = [False]


def split_scale_hold(new_dir: str, target, entry_callscale) -> tuple:
    """(hold, label) for a split-suspect row once its call-scale entry is known."""
    if not target or not entry_callscale or entry_callscale <= 0:
        return "target_far_from_entry_split_suspect", "no_callscale_entry"
    ratio = target / entry_callscale
    if not 0.5 <= ratio <= 2.0:
        return "target_far_even_at_call_scale", "far_at_call_scale"
    side = "bullish" if target > entry_callscale else ("bearish" if target < entry_callscale else "flat")
    if side == new_dir:
        return None, "rating_and_target_agree_at_call_scale"
    # still opposite at the call's scale: same rule as the 1,749 (direction only)
    return None, "disagree_at_call_scale_direction_only"


@contextlib.contextmanager
def _old_target_rule():
    """Rebuild a STORED verdict with the wrong-side target rule it was scored
    under (services/target_sanity before 12-26: only a target >2x off was
    dropped). New verdicts use the current rule."""
    prev = os.environ.get("WRONG_SIDE_TARGET_RULE")
    os.environ["WRONG_SIDE_TARGET_RULE"] = "far"
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop("WRONG_SIDE_TARGET_RULE", None)
        else:
            os.environ["WRONG_SIDE_TARGET_RULE"] = prev


def target_within_2x(r: dict) -> bool:
    tg, en = wf.f(r["target_price"]), wf.f(r["entry_price"])
    return bool(tg and en and tg > 0 and en > 0 and 0.5 <= tg / en <= 2.0)


def verdict_explained(r: dict, writer_fit: str, rebuilt_old, rebuilt_new) -> bool:
    """Does a rebuild explain the stored verdict?

    Normally: the rebuild with the OLD direction gives the stored verdict.
    The boot block set direction = 'neutral' WITHOUT re-scoring (12-25 run 4:
    1,421 of 1,430 held boot rows), so their stored verdict was scored with the
    rating's direction: for those, a rebuild with the NEW (rating) direction
    that gives the stored verdict explains it too, and the fix is direction
    only (the verdict does not change)."""
    if rebuilt_old == r["outcome"]:
        return True
    return (writer_fit == "boot_phase3" and r["direction"] == "neutral"
            and rebuilt_new == r["outcome"])


# ----------------------------------------------------------------- loading

def load(cur):
    from routers._prediction_filters import hedged_filter_sql
    vis = "TRUE" + hedged_filter_sql("p")
    dup = "COALESCE(p.is_duplicate_copy, FALSE)" if wf.has_column(cur, "predictions", "is_duplicate_copy") else "FALSE"
    created = "p.created_at::date" if wf.has_column(cur, "predictions", "created_at") else "NULL::date"
    dup_of = "p.duplicate_of_id" if wf.has_column(cur, "predictions", "duplicate_of_id") else "NULL::int"
    return wf.fetch_dicts(cur, f"""
        SELECT p.id, p.forecaster_id, UPPER(p.ticker) AS ticker, p.direction, p.outcome, p.verified_by,
               COALESCE(p.context, '') AS context, p.target_price, p.entry_price, p.actual_return, p.alpha, p.sp500_return,
               p.window_days, p.prediction_date::date AS prediction_date,
               p.evaluation_date::date AS evaluation_date, p.evaluated_at::date AS evaluated_day,
               {created} AS created_day, LEFT(COALESCE(p.evaluation_summary, ''), 300) AS summary,
               p.evaluation_summary AS summary_full,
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


def agree_rows(rows):
    """Shown, scored rows whose stored direction is already their rating's,
    with the target more than 3% on the other side of the entry."""
    out = []
    for r in rows:
        pc = r.get("_pc") or parse_context(r["context"])
        if (r["visible"] and not r["is_copy"] and r["outcome"] in SCORED and r["direction"] in ("bullish", "bearish")
                and pc and pc[1] == r["direction"] and target_side(r) in ("bullish", "bearish")
                and target_side(r) != r["direction"]):
            out.append(r)
    return out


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
    # Shown, scored rows whose stored direction already matches the rating but
    # whose target sits on the other side (>3%): the new target rule changes
    # how they score too. Counted only; not in this plan.
    agree = [r for r in rows if r["visible"] and not r["is_copy"] and r["outcome"] in SCORED
             and r["direction"] in ("bullish", "bearish") and r["_pc"] and r["_pc"][1] == r["direction"]
             and target_side(r) in ("bullish", "bearish") and target_side(r) != r["direction"]]
    out["agree_with_rating_but_target_other_side_scored"] = {
        "rows": len(agree), "within_2x": sum(1 for r in agree if target_within_2x(r)),
        "by_outcome": dict(Counter(r["outcome"] for r in agree))}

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


def build_plan(cur, mism, splits, agree=()):
    """One line per mismatched row on the site (+ with --all-groups, one per
    agreeing row whose target sits on the other side)."""
    vis = [r for r in mism if r["visible"] and not r["is_copy"]]
    need = {r["ticker"] for r in vis if r["outcome"] in SCORED} | {r["ticker"] for r in agree}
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
                with _old_target_rule():      # the stored verdict was scored under the old >2x band
                    old = vr.rescore_from_bars(direction=r["direction"], **kw)
                res = vr.rescore_from_bars(direction=new, **kw)
                line["rebuilt_old_outcome"] = old.get("outcome")
                if res["status"] != "ok":
                    line["status"] = "needs_review:" + res["reason"]
                else:
                    line["status"] = "rescored"
                    line["new_outcome"] = res["outcome"]
                    line["rebuilt_old_matches_stored"] = verdict_explained(r, line["writer_fit"], old.get("outcome"),
                                                                           res["outcome"])
                    if line["hold"] == "target_far_from_entry_split_suspect" and SPLIT_SCALE[0]:
                        line["hold"], line["split_scale"] = split_scale_hold(new, line["target"], res.get("entry"))
                    from services.call_alpha import call_alpha
                    from services.eval_caps import bounded_return
                    ret = bounded_return(-res["raw_move"] if new == "bearish" else res["raw_move"], r["window_days"])
                    from jobs.historical_evaluator import _build_summary
                    line["before"] = {"direction": r["direction"], "outcome": r["outcome"],
                                      "actual_return": wf.f(r["actual_return"]), "alpha": wf.f(r["alpha"]),
                                      "evaluation_summary": r.get("summary_full")}
                    # the sentence the API shows next to the result is rebuilt with it
                    # (12-26: plan c2c7f949 left 578 contradicting sentences)
                    line["after"] = {"direction": new, "outcome": res["outcome"], "actual_return": ret,
                                     "alpha": call_alpha(new, ret, wf.f(r["sp500_return"])),
                                     "evaluation_summary": _build_summary(r["ticker"], new, res["outcome"], res["entry"],
                                                                          res["exit"], res["target_used"], ret)}
                    if not line["rebuilt_old_matches_stored"] and not line["hold"]:
                        # the rebuild disagrees with the stored verdict even
                        # with the OLD direction: a verdict change here would
                        # not come from the direction alone (12-25 run 1:
                        # 3,420 of 25,499)
                        line["hold"] = "rebuild_old_differs_from_stored"
        if ALL_GROUPS[0]:
            all_groups_decide(r, line, series.get(r["ticker"]), splits.get(r["ticker"], {}))
        lines.append(line)
    if ALL_GROUPS[0]:
        lines += [agree_line(r, series.get(r["ticker"]), splits.get(r["ticker"], {})) for r in agree]
    return lines


# --all-groups (version .12, Nimrod 12-26 16:49 UTC: "keep fixing until it is
# right"): every row the earlier runs held gets a group and, where our prices
# can rebuild it, a planned change. The apply takes --groups, so his sentence
# names the groups and counts he approves; the plan file holds them all.
ALL_GROUPS = [False]
PLANNABLE_DIAGNOSIS = ("entry_differs_and_explains", "summary_entry_explains", "return_differs",
                       "rule_or_threshold")


def _diagnose(r, s, sp):
    """Why the stored verdict does not rebuild (wallst_rebuild_differs_check)."""
    from wallst_rebuild_differs_check_2026_12_26 import classify
    row = dict(r, evaluation_summary=r.get("summary_full"), evaluated_at=r.get("evaluated_day"))
    return classify(row, s, sp)


def all_groups_decide(r, line, s, sp):
    """Set line['group'] and, where the row can be rebuilt, clear its hold."""
    base = line["hold"] or "main"
    line["group"] = base
    if line["status"].startswith("needs_review"):
        # boot rows: the block set 'neutral' without re-scoring, so the stored
        # verdict was scored with the rating's direction; the fix is direction only
        if line["writer_fit"] == "boot_phase3" and r["direction"] == "neutral":
            line["status"], line["new_outcome"], line["hold"] = "direction_only", r["outcome"], None
            line["group"] = "boot_direction_only"
        else:
            line["group"] = "cannot_rebuild:" + line["status"].split(":", 1)[1].split(":")[0]
            line["hold"] = line["group"]
        return
    if line["status"] == "direction_only":
        if base in ("target_far_from_entry_split_suspect", "context_sentiment_disagrees_with_rating",
                    "boot_phase3_would_undo"):
            line["hold"] = None                       # not scored: the direction alone changes
            line["group"] = base + "|unscored"
        return
    # rescored
    if base == "target_far_from_entry_split_suspect":     # no call-scale entry
        line["group"] = "cannot_rebuild:no_callscale_entry"
        return
    if not line.get("rebuilt_old_matches_stored"):
        d = _diagnose(r, s, sp)
        line["diagnosis"] = d["bucket"]
        line["diag"] = {k: d.get(k) for k in ("replay_stored", "stored_entry", "summary_entry", "our_entry",
                                              "our_exit", "entry_gap_pct", "return_gap_pts", "stored_return",
                                              "our_return", "exit_day_gap")}
        base = line["group"] = ("main" if base == "rebuild_old_differs_from_stored" else base)
        line["group"] = f"{base}|stored_differs:{d['bucket']}"
        line["hold"] = None if d["bucket"] in PLANNABLE_DIAGNOSIS else line["group"]
        return
    line["hold"] = None


def agree_line(r, s, sp):
    """A shown, scored row whose direction already is its rating's, with the
    target more than 3% on the other side: rescored under today's rule
    (services/target_sanity drops that target, so: direction only)."""
    from jobs.historical_evaluator import _build_summary
    from services.call_alpha import call_alpha
    from services.eval_caps import bounded_return
    d = r["direction"]
    line = {"id": r["id"], "forecaster_id": r["forecaster_id"], "ticker": r["ticker"],
            "source": r["verified_by"] or "article", "old_direction": d, "new_direction": d,
            "old_outcome": r["outcome"], "new_outcome": r["outcome"], "status": "rescored", "kind": "agree_rescore",
            "hold": None, "writer_fit": "agree", "context": r["context"][:200], "group": "agree_wrong_side_target",
            "target": wf.f(r["target_price"]), "entry": wf.f(r["entry_price"])}
    if s is None or not r["prediction_date"] or not r["evaluation_date"]:
        line["status"] = line["hold"] = line["group"] = "cannot_rebuild:no_bars"
        return line
    kw = dict(call_date=r["prediction_date"], eval_date=r["evaluation_date"], target=wf.f(r["target_price"]),
              window_days=r["window_days"], series=s, splits=sp)
    with _old_target_rule():
        old = vr.rescore_from_bars(direction=d, **kw)
    res = vr.rescore_from_bars(direction=d, **kw)
    if res["status"] != "ok":
        line["status"] = "needs_review:" + res["reason"]
        line["hold"] = line["group"] = "cannot_rebuild:" + res["reason"].split(":")[0]
        return line
    line["rebuilt_old_outcome"] = old.get("outcome")
    line["new_outcome"] = res["outcome"]
    ret = bounded_return(-res["raw_move"] if d == "bearish" else res["raw_move"], r["window_days"])
    line["before"] = {"direction": d, "outcome": r["outcome"], "actual_return": wf.f(r["actual_return"]),
                      "alpha": wf.f(r["alpha"]), "evaluation_summary": r.get("summary_full")}
    line["after"] = {"direction": d, "outcome": res["outcome"], "actual_return": ret,
                     "alpha": call_alpha(d, ret, wf.f(r["sp500_return"])),
                     "evaluation_summary": _build_summary(r["ticker"], d, res["outcome"], res["entry"], res["exit"],
                                                          res["target_used"], ret)}
    if old.get("outcome") != r["outcome"]:
        dg = _diagnose(r, s, sp)
        line["diagnosis"] = dg["bucket"]
        line["group"] = "agree_wrong_side_target|stored_differs:" + dg["bucket"]
        if dg["bucket"] not in PLANNABLE_DIAGNOSIS:
            line["hold"] = line["group"]
    elif res["outcome"] == r["outcome"] and wf._norm(ret) == wf._norm(wf.f(r["actual_return"])):
        line["hold"] = "no_change"           # same verdict and return under today's rule
    return line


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


# ----------------------------------------------------------------- plan file, apply, undo

wf.COLUMNS.setdefault("direction", "text")       # wf._write casts by this map
FIX = "wallst-direction"
REASON = {
    "agree_rescore": ("Verdict rebuilt from stored prices at the call date's price scale under today's rule. The "
                      "stored verdict compared the target with an entry price on another scale, or the target sits "
                      "on the other side of the entry from the call's own rating (then the call is scored on its "
                      "direction only)."),
    "direction_rating": ("Direction set to the call's own rating (it had been set from the target against an old "
                         "entry price, 2026-03-29..04-11); verdict, return and alpha rebuilt from stored prices."),
    "direction_rating_only": ("Direction set to the call's own rating (it had been set from the target against an "
                              "old entry price, 2026-03-29..04-11); not scored, so no verdict to rebuild."),
}


def plan_changes(plan):
    """The rows the plan writes: in the plan (no hold), rebuilt cleanly or not scored."""
    out = []
    for p in plan:
        if p["hold"]:
            continue
        if p["status"] == "rescored" and "after" in p:
            out.append({"id": p["id"], "kind": p.get("kind", "direction_rating"), "group": p.get("group", "main"),
                        "before": p["before"], "after": p["after"]})
        elif p["status"] == "direction_only":
            out.append({"id": p["id"], "kind": "direction_rating_only", "group": p.get("group", "main"),
                        "before": {"direction": p["old_direction"]}, "after": {"direction": p["new_direction"]}})
    return out


def alpha13w_changes(cur, changes):
    """13-week alpha rows of the changed calls: the sign follows direction
    (jobs/refresh_alpha_13w), so a flip negates it; a call that becomes
    neutral loses its row (the job only builds rows for bullish/bearish)."""
    new_dir = {c["id"]: c["after"]["direction"] for c in changes
               if c["after"].get("direction") != c["before"].get("direction")}
    if not new_dir or not wf.has_column(cur, "prediction_alpha_13w", "prediction_id"):
        return []
    rows = wf.fetch_dicts(cur, "SELECT prediction_id, forecaster_id, alpha_13w, stock_return, spy_return, "
                               "entry_date, window_close FROM prediction_alpha_13w WHERE prediction_id = ANY(%(ids)s)",
                          {"ids": list(new_dir)})
    out = []
    for r in rows:
        d = new_dir[r["prediction_id"]]
        row = {k: (wf.f(v) if k in ("alpha_13w", "stock_return", "spy_return") else v) for k, v in r.items()}
        if d in ("bullish", "bearish"):
            sgn = 1 if d == "bullish" else -1
            out.append({"prediction_id": r["prediction_id"], "op": "update", "row": row,
                        "after": round(sgn * (row["stock_return"] - row["spy_return"]), 2)})
        else:
            out.append({"prediction_id": r["prediction_id"], "op": "delete", "row": row})
    return out


def log_lines(changes, at, approved_by, undo_of=None):
    commit = wf._git_commit() or ("script-sha256:" + wf.sha256_file(__file__)[:12])
    for c in changes:
        reason = REASON.get(c["kind"], c["kind"])
        if undo_of:
            reason = f"Undo of plan {undo_of[:12]}: " + reason
        for field, new in c["after"].items():
            old = c["before"].get(field)
            if wf._norm(old) == wf._norm(new):
                continue
            yield {"at": at, "fix": FIX if not undo_of else FIX + "-undo", "table": "predictions", "id": c["id"],
                   "field": field, "old": old, "new": new, "reason": reason,
                   "script": "backend/scripts/wallst_direction_check_2026_12_25.py " + SCRIPT_VERSION,
                   "commit": commit, "approved_by": approved_by}


def group_table(plan):
    """Per group: rows, planned (no hold), outcome changes, return changes."""
    t = {}
    for p in plan:
        g = p.get("group") or p["hold"] or "main"
        x = t.setdefault(g, {"rows": 0, "planned": 0, "outcome_changes": Counter(), "return_changes": 0,
                             "held": Counter()})
        x["rows"] += 1
        if p["hold"]:
            x["held"][p["hold"]] += 1
            continue
        x["planned"] += 1
        if p["new_outcome"] != p["old_outcome"]:
            x["outcome_changes"][f"{p['old_outcome']}->{p['new_outcome']}"] += 1
        b, a = p.get("before") or {}, p.get("after") or {}
        if "actual_return" in a and wf._norm(a["actual_return"]) != wf._norm(b.get("actual_return")):
            x["return_changes"] += 1
    return {g: dict(v, outcome_changes=dict(v["outcome_changes"]), held=dict(v["held"]))
            for g, v in sorted(t.items(), key=lambda kv: -kv[1]["rows"])}


def write_group_samples(out, plan):
    """Up to 12 random rows per group with the numbers behind them, for the hand check."""
    rnd = random.Random(SEED)
    by = defaultdict(list)
    for p in plan:
        by[p.get("group") or "main"].append(p)
    keys = ["group", "id", "ticker", "old_direction", "new_direction", "old_outcome", "new_outcome", "hold",
            "diagnosis", "target", "entry", "replay_stored", "stored_entry", "summary_entry", "our_entry", "our_exit",
            "entry_gap_pct", "stored_return", "our_return", "return_gap_pts", "exit_day_gap", "context"]
    rows = []
    for g in sorted(by):
        for p in rnd.sample(by[g], min(12, len(by[g]))):
            rows.append([g] + [p.get(k, (p.get("diag") or {}).get(k)) for k in keys[1:]])
    wf.write_csv(os.path.join(out, "sample_by_group.csv"), keys, rows)


def write_plan(out, plan, cur):
    changes = plan_changes(plan)
    a13 = alpha13w_changes(cur, changes)
    pp = os.path.join(out, "plan_direction.json.gz")
    with gzip.open(pp, "wt") as fh:
        json.dump({"script": SCRIPT_VERSION, "changes": changes, "alpha13w": a13}, fh, default=str)
    sha = wf.sha256_file(pp)
    d = os.path.join(out, "change-log")
    os.makedirs(d, exist_ok=True)
    clp = os.path.join(d, f"{FIX}.jsonl")
    if os.path.exists(clp):
        sys.exit(f"{clp} exists; the log is append-only. Use a new --out folder.")
    lines = list(log_lines(changes, None, "not applied"))
    wf._append_block(clp, wf.change_log_header(FIX, sha, None, lines, "before apply"), lines)
    fields = Counter(x["field"] for x in lines)
    outcome = Counter(f"{x['old']}->{x['new']}" for x in lines if x["field"] == "outcome")
    return {"plan_sha256": sha, "rows": len(changes), "by_kind": dict(Counter(c["kind"] for c in changes)),
            "field_changes": dict(fields), "outcome_changes": dict(outcome.most_common()),
            "alpha13w_updates": sum(1 for x in a13 if x["op"] == "update"),
            "alpha13w_deletes": sum(1 for x in a13 if x["op"] == "delete"),
            "change_log": clp, "change_log_sha256": wf.sha256_file(clp)}


def _alpha_write(cur, a13, side):
    """side 'after' applies (new sign / delete), 'before' undoes (old value /
    re-insert). Checks every row first and stops on any drift."""
    from psycopg2.extras import execute_values
    ids = [x["prediction_id"] for x in a13]
    cur.execute("SELECT prediction_id, alpha_13w FROM prediction_alpha_13w WHERE prediction_id = ANY(%s) FOR UPDATE",
                (ids,))
    now = {a: wf.f(b) for a, b in cur.fetchall()}
    bad = []
    for x in a13:
        pid = x["prediction_id"]
        if side == "after":
            ok = wf._norm(now.get(pid)) == wf._norm(x["row"]["alpha_13w"])
        elif x["op"] == "delete":
            ok = pid not in now
        else:
            ok = wf._norm(now.get(pid)) == wf._norm(x["after"])
        if not ok:
            bad.append(pid)
    if bad:
        raise SystemExit(f"ABORT: {len(bad)} alpha_13w rows not as planned (first {bad[:10]}). Nothing written.")
    ups = [x for x in a13 if x["op"] == "update"]
    dels = [x for x in a13 if x["op"] == "delete"]
    if ups:
        vals = [(x["prediction_id"], x["after"] if side == "after" else x["row"]["alpha_13w"]) for x in ups]
        execute_values(cur, "UPDATE prediction_alpha_13w a SET alpha_13w = v.a::real FROM (VALUES %s) AS v(id, a) "
                            "WHERE a.prediction_id = v.id::bigint", vals, page_size=5000)
    if dels and side == "after":
        cur.execute("DELETE FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)",
                    ([x["prediction_id"] for x in dels],))
    if dels and side == "before":
        cols = ["prediction_id", "forecaster_id", "alpha_13w", "stock_return", "spy_return", "entry_date", "window_close"]
        execute_values(cur, f"INSERT INTO prediction_alpha_13w ({', '.join(cols)}) VALUES %s",
                       [tuple(x["row"][c] for c in cols) for x in dels])


def _now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"


def select_groups(plan, groups):
    """Keep only the changes (and their 13-week rows) of the named groups;
    a name matches a group exactly or as the part before '|'."""
    if not groups:
        return plan
    want = set(groups)
    keep = [c for c in plan["changes"] if c.get("group", "main") in want
            or c.get("group", "main").split("|")[0] in want]
    ids = {c["id"] for c in keep}
    return dict(plan, changes=keep, alpha13w=[x for x in plan["alpha13w"] if x["prediction_id"] in ids])


GROUPS = [None]
MAX_ROWS = [None]
SKIP_IDS = [None]       # file of ids to leave out (wallst_scale_check skip list)


def skip_ids(plan, path):
    """Drop the listed ids (and their 13-week rows) from the plan; returns
    (plan, skipped count, file sha256). The file is one id per line."""
    if not path:
        return plan, 0, None
    path = os.path.expanduser(path)
    with open(path) as fh:
        ids = {int(x) for x in fh.read().split() if x.strip()}
    keep = [c for c in plan["changes"] if c["id"] not in ids]
    left = {c["id"] for c in keep}
    return (dict(plan, changes=keep, alpha13w=[x for x in plan["alpha13w"] if x["prediction_id"] in left]),
            len(plan["changes"]) - len(keep), wf.sha256_file(path))


def apply(run_dir, confirm, approved_by):
    run_dir = os.path.expanduser(run_dir)
    if not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval message> is required.")
    pp = os.path.join(run_dir, "plan_direction.json.gz")
    sha = wf.sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}); it is what Nimrod approved.")
    clp = os.path.join(run_dir, "change-log", f"{FIX}.jsonl")
    if not os.path.exists(clp):
        sys.exit(f"No pre-apply change log at {clp}; the dry run writes it.")
    with gzip.open(pp, "rt") as fh:
        plan = json.load(fh)
    plan = select_groups(plan, GROUPS[0])
    plan, skipped, skip_sha = skip_ids(plan, SKIP_IDS[0])
    if SKIP_IDS[0]:
        wf.log(f"left out {skipped} rows listed in {SKIP_IDS[0]} (sha256 {skip_sha})")
    if not plan["changes"]:
        sys.exit("0 rows selected (groups and skip list); nothing written")
    if MAX_ROWS[0] is not None and len(plan["changes"]) > MAX_ROWS[0]:
        sys.exit(f"{len(plan['changes'])} rows selected, more than the approved {MAX_ROWS[0]}; nothing written")
    wf.log(f"selected {len(plan['changes'])} rows, {len(plan['alpha13w'])} alpha_13w rows; groups {GROUPS[0] or 'all'}")
    conn = wf.connect(readonly=False)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(run_dir, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:          # backup before the write
        json.dump({"plan_sha256": sha, "written_utc": ts, "groups": GROUPS[0],
                   "skip_ids_sha256": skip_sha, "skipped": skipped, "changes": plan["changes"],
                   "alpha13w": plan["alpha13w"]},
                  fh, default=str)
    at = _now()
    try:
        n = wf._write(conn, plan["changes"], "after")     # checks old values, writes, checks new values
        if plan["alpha13w"]:
            _alpha_write(conn.cursor(), plan["alpha13w"], "after")
    except SystemExit:
        conn.rollback()
        raise
    lines = list(log_lines(plan["changes"], at, approved_by))
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applying", at, approved_by), lines)
    conn.commit()
    wf._append_block(clp, wf.change_log_header(FIX, sha, os.path.basename(bp), lines, "applied", _now(), approved_by), [])
    wf.log(f"applied {n} rows + {len(plan['alpha13w'])} alpha_13w rows from plan {sha[:12]}; "
           f"backup {bp} (sha256 {wf.sha256_file(bp)}); change log {clp}")
    _refresh_stats([c["id"] for c in plan["changes"]], run_refresh=REFRESH_STATS)
    return n


# The cached stats refresh runs only with --refresh-stats. On 12-25 a run
# from the PC (public DB address) took ~69 minutes in one transaction and the
# worker's own refresh failed twice on its locks; the worker redoes it every
# 30 minutes in ~6 minutes. The live re-check waits for the worker's next
# "[StatsRefresh] Updated" log line after the write instead.
REFRESH_STATS = False


def _refresh_stats(ids=None, run_refresh=False):
    """After a write that moves verdicts: fill the 13-week rows for the
    written calls, then (only when asked) rewrite the cached
    forecasters.accuracy_score. Boards read that cache next to live counts,
    so the live re-check must wait for a refresh that started after the write."""
    if ids:
        try:
            wf.log(f"alpha_13w fill: {fill_alpha_13w_for_ids(ids, commit=True)}")
        except Exception as e:
            wf.log(f"alpha_13w fill FAILED ({e}); re-run: --fill-alpha RUN_DIR --confirm-fill --approved-by <id>")
    if not run_refresh or os.environ.get("SKIP_STATS_REFRESH") == "1":
        wf.log("stats refresh left to the worker (runs every 30 min). Before the live re-check, wait for a "
               "'[StatsRefresh] Updated' line in the worker log that starts after "
               + _now() + "; or re-run with --refresh-stats")
        return
    try:
        from jobs.historical_evaluator import refresh_all_forecaster_stats
        wf.log("refreshing cached forecaster stats (can take a while) ...")
        wf.log(f"stats refresh: {refresh_all_forecaster_stats()}")
    except Exception as e:     # the write is committed; say so and go on
        wf.log(f"stats refresh FAILED ({e}); the worker refresh_stats job will redo it within 30 min")


def alpha_fill_sql() -> str:
    """The worker job's own fill statement (jobs/refresh_alpha_13w._FILL_SQL),
    narrowed to the given call ids. The job itself only looks back 3 years,
    so on 12-25 it left 1,785 older calls of plan 27c613aa without a row."""
    from jobs.refresh_alpha_13w import _FILL_SQL
    anchor = "AND p.prediction_date >= :lo"
    assert _FILL_SQL.count(anchor) == 1, "refresh_alpha_13w._FILL_SQL changed; update alpha_fill_sql"
    return _FILL_SQL.replace(anchor, "AND p.id = ANY(:ids)\n      " + anchor)


def fill_alpha_13w_for_ids(ids, commit: bool) -> dict:
    """Insert the missing 13-week rows for these calls only, over their whole
    date range (insert-only, ON CONFLICT DO NOTHING). commit=False counts and
    rolls back."""
    from sqlalchemy import text as sql_text
    from database import BgSessionLocal
    from services.alpha_rank import ALPHA_HORIZON_DAYS
    ids = sorted({int(i) for i in ids})
    hi = dt.date.today() - dt.timedelta(days=ALPHA_HORIZON_DAYS + 1)
    db = BgSessionLocal()
    try:
        res = db.execute(sql_text(alpha_fill_sql()), {"ids": ids, "lo": dt.date(1900, 1, 1), "hi": hi})
        n = max(res.rowcount or 0, 0)
        (db.commit if commit else db.rollback)()
        return {"ids": len(ids), "inserted": n, "committed": commit, "window_closed_before": str(hi)}
    finally:
        db.close()


def fill_alpha(run_dir, really, approved_by):
    """--fill-alpha RUN_DIR: the 13-week rows for an applied plan's calls."""
    run_dir = os.path.expanduser(run_dir)
    with gzip.open(os.path.join(run_dir, "plan_direction.json.gz"), "rt") as fh:
        plan = json.load(fh)
    ids = [c["id"] for c in plan["changes"]]
    if really and not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval message> is required with --confirm-fill.")
    r = fill_alpha_13w_for_ids(ids, commit=really)
    wf.log(f"alpha_13w fill for plan {wf.sha256_file(os.path.join(run_dir, 'plan_direction.json.gz'))[:12]}: {r}"
           + (f" approved by {approved_by}" if really else " (counted, rolled back)"))
    return r


def undo(backup, really, approved_by):
    backup = os.path.expanduser(backup)
    with gzip.open(backup, "rt") as fh:
        b = json.load(fh)
    conn = wf.connect(readonly=not really)
    cur = conn.cursor()
    if not really:
        ids = [c["id"] for c in b["changes"]]
        cols = sorted({k for c in b["changes"] for k in c["after"]})
        cur.execute(f"SELECT id, {', '.join(cols)} FROM predictions WHERE id = ANY(%s)", (ids,))
        now = {r[0]: dict(zip(cols, r[1:])) for r in cur.fetchall()}
        ok = sum(1 for c in b["changes"] if c["id"] in now and all(
            wf._norm(now[c["id"]].get(k)) == wf._norm(v) for k, v in c["after"].items()))
        wf.log(f"dry run: {ok} of {len(ids)} rows hold the applied values and would be put back. Add --confirm-undo.")
        conn.rollback()
        return ok
    if not approved_by:
        sys.exit("--undo --confirm-undo needs --approved-by <id of Nimrod's typed approval message>.")
    at = _now()
    try:
        n = wf._write(conn, b["changes"], "before")
        if b.get("alpha13w"):
            _alpha_write(conn.cursor(), b["alpha13w"], "before")
        # 13-week rows filled after the apply for calls that now go back to
        # neutral: neutral calls have none (the job fills bullish/bearish only).
        c2 = conn.cursor()
        c2.execute("DELETE FROM prediction_alpha_13w a USING predictions p WHERE p.id = a.prediction_id "
                   "AND p.direction = 'neutral' AND a.prediction_id = ANY(%s)", ([c["id"] for c in b["changes"]],))
        wf.log(f"undo: removed {c2.rowcount} 13-week rows of calls put back to neutral")
    except SystemExit:
        conn.rollback()
        raise
    clp = os.path.join(os.path.dirname(backup), "change-log", f"{FIX}-undo.jsonl")
    os.makedirs(os.path.dirname(clp), exist_ok=True)
    swapped = [dict(c, before=c["after"], after=c["before"]) for c in b["changes"]]
    lines = list(log_lines(swapped, at, approved_by, undo_of=b["plan_sha256"]))
    name = os.path.basename(backup)
    wf._append_block(clp, wf.change_log_header(FIX + "-undo", b["plan_sha256"], name, lines, "undoing", at,
                                               approved_by), lines)
    conn.commit()
    wf.log(f"undone: {n} rows put back; change log {clp}")
    _refresh_stats(run_refresh=REFRESH_STATS)
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="dry run: folder for reports and the plan")
    ap.add_argument("--apply", metavar="RUN_DIR")
    ap.add_argument("--confirm", help="sha256 of RUN_DIR/plan_direction.json.gz")
    ap.add_argument("--undo", metavar="BACKUP")
    ap.add_argument("--confirm-undo", action="store_true")
    ap.add_argument("--approved-by")
    ap.add_argument("--fill-alpha", metavar="RUN_DIR", help="13-week rows for an applied plan's calls (counts only "
                                                            "unless --confirm-fill)")
    ap.add_argument("--confirm-fill", action="store_true")
    ap.add_argument("--refresh-stats", action="store_true",
                    help="after --apply/--undo also run the cached stats refresh here (slow from the PC; "
                         "by default the worker's 30-minute job does it)")
    ap.add_argument("--rating-wins", action="store_true",
                    help="plan rows whose rating and target disagree: rating's direction, scored on direction "
                         "only when the target is on the other side (target within 2x of entry)")
    ap.add_argument("--split-scale", action="store_true",
                    help="with --rating-wins: re-test rows whose target and entry are >2x apart with the entry "
                         "on the call's price scale (fmp_splits); plan those that fit, hold the rest")
    ap.add_argument("--boot-writer-removed", action="store_true",
                    help="dry run: plan the rows held only because the removed boot block would undo them (PR 224)")
    ap.add_argument("--all-groups", action="store_true",
                    help="dry run: plan every held group our prices can rebuild, each change labelled with its group")
    ap.add_argument("--groups", help="with --apply: comma-separated groups to write (default: the whole plan)")
    ap.add_argument("--skip-ids", help="with --apply: file of ids to leave out (one per line)")
    ap.add_argument("--max-rows", type=int, help="with --apply: stop without writing if more rows are selected")
    a = ap.parse_args()
    global REFRESH_STATS
    REFRESH_STATS = a.refresh_stats
    GROUPS[0] = [g.strip() for g in a.groups.split(",") if g.strip()] if a.groups else None
    MAX_ROWS[0] = a.max_rows
    SKIP_IDS[0] = a.skip_ids
    if a.apply:
        return apply(a.apply, a.confirm, a.approved_by)
    if a.undo:
        return undo(a.undo, a.confirm_undo, a.approved_by)
    if a.fill_alpha:
        return fill_alpha(a.fill_alpha, a.confirm_fill, a.approved_by)
    if not a.out:
        ap.error("--out, --apply or --undo")
    BOOT_WRITER_REMOVED[0] = a.boot_writer_removed
    RATING_WINS[0] = a.rating_wins
    SPLIT_SCALE[0] = a.split_scale
    ALL_GROUPS[0] = a.all_groups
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
    agree = agree_rows(rows) if ALL_GROUPS[0] else []
    plan = build_plan(cur, mism, splits, agree)
    imp = impact(cur, rows, plan)
    plan_file = write_plan(out, plan, cur)
    conn.rollback()
    conn.close()

    movers = imp.pop("_movers")
    st = Counter(p["status"].split(":")[0] for p in plan)
    reasons = Counter(p["status"] for p in plan if p["status"].startswith("needs_review"))
    flips = Counter(f"{p['old_outcome']}->{p['new_outcome']}" for p in plan
                    if not p["hold"] and p["status"] == "rescored")
    rebuild_ok = [p["rebuilt_old_matches_stored"] for p in plan if "rebuilt_old_matches_stored" in p]
    summary = {
        "script": SCRIPT_VERSION, "started": started, "boot_writer_removed": BOOT_WRITER_REMOVED[0], "rating_wins": RATING_WINS[0], "split_scale": SPLIT_SCALE[0],
        "finished": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "read_only_session": ro, "investigate": inv,
        "plan": {"rows_on_site": len(plan), "status": dict(st), "needs_review": dict(reasons),
                 "holds": dict(Counter(p["hold"] or "in_plan" for p in plan)),
                 "split_scale": dict(Counter(f'{p["split_scale"]}|{"held:" + p["hold"] if p["hold"] else "in_plan"}'
                                             for p in plan if p.get("split_scale"))),
                 "in_plan_by_writer_fit": dict(Counter(p["writer_fit"] for p in plan if not p["hold"])),
                 "outcome_changes_in_plan": dict(flips.most_common()),
                 "rebuild_with_old_direction_matches_stored": f"{sum(rebuild_ok)}/{len(rebuild_ok)}",
                 "held_rebuild_differs_by_stored_to_rebuilt_old": dict(Counter(
                     f"{p['old_outcome']}->{p.get('rebuilt_old_outcome')}" for p in plan
                     if p["hold"] == "rebuild_old_differs_from_stored").most_common(12))},
        "groups": group_table(plan) if ALL_GROUPS[0] else None,
        "impact_in_plan_only": imp,
        "plan_file": plan_file,
    }
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    with gzip.open(os.path.join(out, "plan.csv.gz"), "wt", newline="") as fh:
        import csv
        keys = ["id", "forecaster_id", "ticker", "source", "old_direction", "new_direction", "old_outcome",
                "new_outcome", "rebuilt_old_outcome", "status", "hold", "split_scale", "writer_fit", "group", "diagnosis",
                "target", "entry", "context"]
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
    if ALL_GROUPS[0]:
        write_group_samples(out, plan)
    for name in ("summary.json", "plan.csv.gz", "movers_accuracy.csv", "sample_for_hand_check.csv",
                 "plan_direction.json.gz"):
        wf.log(name, wf.sha256_file(os.path.join(out, name)))
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
