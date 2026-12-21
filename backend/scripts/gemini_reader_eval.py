#!/usr/bin/env python3
"""Quality test of jobs/gemini_video_reader.py against Sonnet's reference calls.

No database. Reads a test set (list of {video_id, channel_name, title,
publish_date, reference: [{ticker, direction}]}), runs both Gemini passes per
video exactly as the server job does, and saves every answer (resumable).
Then scores: video pass alone, text pass alone, merged; plus how many merged
calls would pass the production validator and the timestamp hard gate
(quote found in the Gemini transcript).

Usage:
  GEMINI_API_KEY=... python scripts/gemini_reader_eval.py run   <test_set.json> <out.json> [--limit N]
  python scripts/gemini_reader_eval.py score <test_set.json> <out.json>

The free tier reads 8 hours of YouTube video a day; `run` stops cleanly when
Google says the daily quota is used up, and resumes on the next run.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from jobs import gemini_video_reader as g  # noqa: E402

ALIASES = {"GOOG": "GOOGL"}


def norm(t):
    t = (t or "").upper().strip().lstrip("$")
    if not t.endswith((".L", ".TO", ".HK", ".NS", ".BO", ".AX")):
        t = t.split(".")[0]
    return ALIASES.get(t, t)


def run(test_path, out_path, limit):
    cfg = g.settings()
    if not cfg["key"]:
        sys.exit("GEMINI_API_KEY is not set")
    tests = json.load(open(test_path))[:limit]
    done = {}
    if os.path.exists(out_path):
        done = {r["video_id"]: r for r in json.load(open(out_path))
                if "error" not in r or r.get("final")}
    results = list(done.values())
    for t in tests:
        if t["video_id"] in done:
            continue
        video = {"video_id": t["video_id"], "channel_name": t["channel_name"],
                 "title": t["title"], "publish_iso": t["publish_date"] + "T00:00:00Z"}
        t0 = time.time()
        try:
            got = g.read_one(cfg, video)
            row = {"video_id": t["video_id"], "seconds": round(time.time() - t0, 1),
                   **{k: got.get(k) for k in ("segments", "video_preds", "text_preds", "quotes_only",
                                          "merged", "usage")}}
        except g.QuotaExhausted as e:
            print("daily free quota used up, stopping:", str(e)[:200], flush=True)
            break
        except g.VideoRejected as e:
            row = {"video_id": t["video_id"], "error": f"rejected: {str(e)[:300]}",
                   "final": True}
        except Exception as e:
            row = {"video_id": t["video_id"], "error": f"{type(e).__name__}: {str(e)[:300]}"}
        results = [r for r in results if r["video_id"] != t["video_id"]] + [row]
        json.dump(results, open(out_path, "w"), indent=1)
        print(t["video_id"], row.get("error") or
              f"video {len(row['video_preds'])}, text {len(row['text_preds'])}, "
              f"merged {len(row['merged'])}, {len(row['segments'])} segs, {row['seconds']}s",
              flush=True)
        time.sleep(4)


def gate_counts(row):
    """How many merged calls pass the production validator + timestamp gate."""
    from jobs.youtube_classifier import _validate_and_dedupe_predictions
    from jobs.timestamp_matcher import match_quote_to_timestamp
    os.environ.setdefault("ANTHROPIC_API_KEY", "")  # matcher's LLM fallback stays off
    td = g.build_transcript_data(row["segments"])
    valid = _validate_and_dedupe_predictions(g.normalize_for_validator(row["merged"]))
    ts_ok = 0
    for p in valid:
        q = p.get("_verbatim_quote") or p.get("verbatim_quote")
        if q:
            try:
                sec, _m, _c = match_quote_to_timestamp(q, td)
            except Exception:
                sec = None
            ts_ok += bool(sec)
    return len(valid), ts_ok


def score(test_path, out_path):
    tests = {t["video_id"]: t for t in json.load(open(test_path))}
    res = {r["video_id"]: r for r in json.load(open(out_path))}
    report = {}
    for key in ("video_preds", "text_preds", "merged"):
        ref_total = found = dir_ok = extra = 0
        tp = fn = fp = tn = 0
        misses, extras = [], []
        for vid, r in res.items():
            if "error" in r or vid not in tests:
                continue
            ref = {norm(p["ticker"]): p["direction"] for p in tests[vid]["reference"]}
            got = {}
            for p in r[key]:
                got.setdefault(norm(p.get("ticker")), p.get("direction"))
            got.pop("", None)
            ref_total += len(ref)
            for t, d in ref.items():
                if t in got:
                    found += 1
                    dir_ok += got[t] == d
                else:
                    misses.append(f"{vid} {t} {d}")
            for t in got:
                if t not in ref:
                    extra += 1
                    extras.append(f"{vid} {t} {got[t]}")
            tp += bool(ref) and bool(got)
            fn += bool(ref) and not got
            fp += (not ref) and bool(got)
            tn += (not ref) and not got
        report[key] = {"reference_calls": ref_total, "found": found,
                       "direction_ok_of_found": dir_ok, "extra_calls": extra,
                       "videos_with_calls_flagged": f"{tp}/{tp + fn}",
                       "videos_without_calls_flagged": f"{fp}/{fp + tn}",
                       "misses": misses, "extras": extras}
    ok = [r for r in res.values() if "error" not in r and r["video_id"] in tests]
    errs = [f"{r['video_id']}: {r['error'][:120]}" for r in res.values() if "error" in r]
    valid = ts = 0
    for r in ok:
        v, t = gate_counts(r)
        valid += v
        ts += t
    vid_tokens = sum(next((d["tokenCount"] for d in (r["usage"][0].get("promptTokensDetails") or [])
                           if d.get("modality") == "VIDEO"), 0) for r in ok)
    out_tokens = sum((u or {}).get("candidatesTokenCount", 0) for r in ok for u in r["usage"])
    in_tokens = sum((u or {}).get("promptTokenCount", 0) for r in ok for u in r["usage"])
    report["run"] = {
        "videos_scored": len(ok), "errors": errs,
        "merged_calls_pass_validator": valid, "of_those_timestamp_found": ts,
        "video_hours_est": round(vid_tokens / g.LOW_RES_TOKENS_PER_SECOND / 3600, 2),
        "input_tokens": in_tokens, "output_tokens": out_tokens,
        "avg_seconds_per_video": round(sum(r["seconds"] for r in ok) / max(1, len(ok)), 1),
    }
    return report


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] not in ("run", "score"):
        sys.exit(__doc__)
    if sys.argv[1] == "run":
        lim = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
        run(sys.argv[2], sys.argv[3], lim)
    rep = score(sys.argv[2], sys.argv[3])
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk not in ("misses", "extras")}
                      for k, v in rep.items()}, indent=1))
    json.dump(rep, open(sys.argv[3].replace(".json", "_score.json"), "w"), indent=1)
