"""Small test of the labelled stored-transcript prompt against hand labels.

Labels (branch judge-v3-tuning, tuning/labels_689.csv): prediction_id,label
with P = real forecast, O = opinion, B = not about the share price,
W = stored direction is the opposite of what was said.

For a sample of labelled videos that have a stored transcript, both prompts
(today's live one and the labelled one) read the same transcripts; each
labelled call is then looked up by ticker in each output. DB read-only.

  python3 scripts/stored_reader_label_eval.py LABELS.csv OUT.json [--videos 40]
  python3 scripts/stored_reader_label_eval.py LABELS.csv OUT.json --revs 3,4
      (labelled prompt at two revisions instead of live vs labelled)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import read_stored_transcripts as r  # noqa: E402

ALIASES = {"GOOG": "GOOGL", "BRK-B": "BRK.B", "BRKB": "BRK.B"}


def norm(t: str) -> str:
    t = (t or "").strip().upper().lstrip("$")
    return ALIASES.get(t, t)


def by_ticker(items: list) -> dict:
    out = defaultdict(list)
    for p in items or []:
        if isinstance(p, dict) and p.get("ticker"):
            out[norm(p["ticker"])].append(p)
    return out


def score(labelled: list, outputs: dict, candidates_fn) -> dict:
    res = defaultdict(Counter)
    for c in labelled:
        items = by_ticker(candidates_fn(outputs.get(c["video_id"], [])))[norm(c["ticker"])]
        dirs = {(p.get("direction") or "").lower() for p in items}
        stored = (c["direction"] or "").lower()
        opposite = "bearish" if stored == "bullish" else "bullish"
        lab = c["label"]
        if not items:
            res[lab]["dropped"] += 1
        elif lab == "W":
            res[lab]["fixed_direction" if dirs == {opposite} else
                     "same_wrong_direction" if stored in dirs else "mixed"] += 1
        else:
            res[lab]["kept_same_direction" if stored in dirs else "kept_other_direction"] += 1
        res[lab]["n"] += 1
    return {k: dict(v) for k, v in res.items()}


def _squash(t: str) -> str:
    return " ".join((t or "").lower().split())


def rev_report(calls, outputs, usage, entries_by, texts, versions, n_videos) -> dict:
    """Gate numbers for a prompt revision change: labelled calls kept among insert
    candidates, quotes found word for word, parse/coverage, cost, new fields."""
    rep = {"videos": n_videos, "labelled_calls": len(calls),
           "labels": dict(Counter(c["label"] for c in calls))}
    for v in versions:
        items = [(vid, p) for vid, o in outputs[v].items() for p in o if isinstance(p, dict)]
        cands = [(vid, p) for vid, o in outputs[v].items() for p in r.insert_candidates(o)]
        found = sum(1 for vid, p in items
                    if p.get("verbatim_quote") and _squash(p["verbatim_quote"]) in _squash(texts.get(vid, "")))
        vf = r.video_fields(entries_by[v])
        rep[v] = {
            "insert_candidates": score(calls, outputs[v], r.insert_candidates),
            "any_item": score(calls, outputs[v], lambda x: x),
            "items": len(items), "candidates": len(cands),
            "quotes_found": f"{found}/{len(items)}",
            "videos_answered": len(outputs[v]),
            "kinds": dict(Counter((p.get("kind") or "?") for _, p in items)),
            "batch_errors": usage[v].get("batch_errors", 0),
            "per_video_cost_usd": round(usage[v].get("total_cost_usd", 0) / max(1, n_videos), 4),
            "output_tokens": usage[v].get("output_tokens"),
            "item_fields_set": {k: sum(1 for _, p in items if p.get(k) not in (None, "", []))
                                for k in ("owns", "basis", "source", "price_now")},
            "video_fields_set": {k: sum(1 for d in vf.values() if d.get(k) not in (None, "", []))
                                 for k in r.VIDEO_KEYS},
            "market_calls": sum(len(d.get("market_calls") or []) for d in vf.values()),
            "context_ticker_items": sum(1 for _, p in items if p.get("ticker_named") is False),
            "context_ticker_kinds": dict(Counter((p.get("kind") or "?") for _, p in items
                                                 if p.get("ticker_named") is False)),
            "time_kinds": dict(Counter((p.get("time_kind") or "-") for _, p in items)),
            "time_words_found": sum(1 for v, p in items
                                    if p.get("time_words") not in (None, "", "none said")
                                    and _squash(p["time_words"]) in _squash(texts.get(v, ""))),
            "time_words_set": sum(1 for _, p in items if p.get("time_words") not in (None, "", "none said")),
            "owns_set": sum(1 for _, p in items if p.get("owns") not in (None, "")),
            "owns_quote_found": "%d/%d" % (
                sum(1 for vid, p in items if p.get("owns_quote")
                    and _squash(p["owns_quote"]) in _squash(texts.get(vid, ""))),
                sum(1 for _, p in items if p.get("owns") not in (None, ""))),
        }
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("labels")
    ap.add_argument("out")
    ap.add_argument("--videos", type=int, default=40)
    ap.add_argument("--seed", type=int, default=20261222)
    ap.add_argument("--revs", help="compare two labelled revisions, e.g. 3,4")
    a = ap.parse_args()
    labels = {}
    with open(a.labels, newline="") as f:
        for row in csv.DictReader(f):
            labels[int(row["prediction_id"])] = row["label"].strip().upper()
    from sqlalchemy import text as sql_text
    db = r._session(r._engine())
    rows = db.execute(sql_text(
        "SELECT p.id, p.ticker, p.direction, p.transcript_video_id "
        "FROM predictions p JOIN video_transcripts t ON t.video_id = p.transcript_video_id "
        "WHERE p.id = ANY(:ids)"), {"ids": list(labels)}).fetchall()
    calls = [{"id": x[0], "ticker": x[1], "direction": x[2], "video_id": x[3],
              "label": labels[x[0]]} for x in rows]
    vids = sorted({c["video_id"] for c in calls})
    random.Random(a.seed).shuffle(vids)
    vids = set(vids[:a.videos])
    calls = [c for c in calls if c["video_id"] in vids]
    texts = r.fetch_texts(db, list(vids))
    db.rollback()
    meta = [{"video_id": v, "chars": len(texts.get(v) or "")} for v in vids]
    outputs, usage, entries_by = {}, {}, {}
    if a.revs:
        versions = [f"rev{x.strip()}" for x in a.revs.split(",")]
    else:
        versions = ["live", "labelled"]
    for version in versions:
        if version.startswith("rev"):
            # "4", "4b": the same revision run twice gets its own label (run-to-run spread)
            r.PROMPT_VERSION, r.PROMPT_REV = "labelled", int("".join(ch for ch in version[3:] if ch.isdigit()))
        else:
            r.PROMPT_VERSION = version
        outputs[version], tot, entries_by[version] = {}, Counter(), []
        for b in r.batches(meta):
            prompt = r.build_prompt({v["video_id"]: texts.get(v["video_id"], "") for v in b})
            try:
                entries, u = r.run_claude(prompt)
            except r.UsageLimit as e:
                print("USAGE LIMIT - stopping:", e, flush=True)
                break
            except Exception as e:
                print("batch error:", e, flush=True)
                tot["batch_errors"] += 1
                continue
            entries_by[version].extend(entries or [])
            for ent in entries or []:
                if isinstance(ent, dict) and ent.get("video_id"):
                    outputs[version].setdefault(ent["video_id"], []).extend(ent.get("predictions") or [])
            for k, val in u.items():
                if isinstance(val, (int, float)):
                    tot[k] += val
            print(version, len(outputs[version]), "videos done", flush=True)
        usage[version] = dict(tot)
    if a.revs:
        report = rev_report(calls, outputs, usage, entries_by, texts, versions, len(vids))
        json.dump({"report": report, "calls": calls, "outputs": outputs,
                   "video_fields": {v: r.video_fields(entries_by[v]) for v in versions}},
                  open(a.out, "w"), indent=1, default=str)
        print(json.dumps(report, indent=1, default=str))
        return 0
    report = {
        "videos": len(vids), "labelled_calls": len(calls),
        "labels": dict(Counter(c["label"] for c in calls)),
        "live": score(calls, outputs["live"], lambda x: x),
        "labelled_insert_candidates": score(calls, outputs["labelled"], r.insert_candidates),
        "labelled_any_item": score(calls, outputs["labelled"], lambda x: x),
        "items": {v: sum(len(o) for o in outputs[v].values()) for v in outputs},
        "labelled_kinds": dict(Counter((p.get("kind") or "?") for o in outputs["labelled"].values() for p in o)),
        "labelled_speakers": dict(Counter(("host" if (p.get("speaker") or "").lower() in ("host", "") else
                                           "unknown" if (p.get("speaker") or "").lower() == "unknown" else "guest")
                                          for o in outputs["labelled"].values() for p in o)),
        "insert_candidates": {"live": sum(len(o) for o in outputs["live"].values()),
                              "labelled": sum(len(r.insert_candidates(o)) for o in outputs["labelled"].values())},
        "usage": usage,
        "per_video_cost_usd": {v: round(usage[v].get("total_cost_usd", 0) / max(1, len(vids)), 4) for v in usage},
    }
    json.dump({"report": report, "calls": calls, "outputs": outputs}, open(a.out, "w"), indent=1, default=str)
    print(json.dumps(report, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
