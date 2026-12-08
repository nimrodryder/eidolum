"""Quality + cost check: can a cheap API model replace `claude -p` Sonnet?

Ground truth = what the live Sonnet run already decided for recent videos
(recovery checkpoint): positives (ok_inserted, predictions in the DB) and
negatives (ok_no_predictions). For the same transcripts this script:

  1. FREE: scores a keyword pre-filter (no model) - recall on positives and
     skip rate on negatives at several thresholds.
  2. PAID (only with --spend): sends the SAME live prompt
     (build_cc_prompt(conditional, long_horizon_rule, target_hygiene)) to the
     Messages API model and compares (ticker, direction) per video with
     Sonnet's stored predictions, checks every verbatim_quote is a real
     substring, and reports token usage -> dollars.

Usage (WSL, DB URL in env only):
  DATABASE_PUBLIC_URL=... python3 api_model_eval.py --n 40            # free part only
  DATABASE_PUBLIC_URL=... ANTHROPIC_API_KEY=... \\
      python3 api_model_eval.py --n 40 --spend --model claude-haiku-5-5
  # or on the Claude subscription via `claude -p` (no API key needed):
  DATABASE_PUBLIC_URL=... python3 api_model_eval.py --n 40 --spend --backend cc

Needs anthropic SDK >= 0.70 (output_config). Writes a JSON report next to
the checkpoint (_artifacts/api_model_eval_<model>.json).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

import psycopg2

_args = sys.argv[1:]
sys.argv = [sys.argv[0]]  # keep the worker's argv parsing import-safe
if "--backend" in _args and _args[_args.index("--backend") + 1] == "cc":
    os.environ["RECOVERY_BACKEND"] = "cc"
else:
    os.environ.setdefault("RECOVERY_BACKEND", "api")
import cc_recover_classifier_errors as ccr  # noqa: E402

CKPT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "_artifacts", "_recovery_checkpoint.json")

# Price per million tokens: (input, output, cache_read, cache_write).
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
}

# ── Free keyword pre-filter ─────────────────────────────────────────────────
_SIGNALS = [
    r"\bprice target\b", r"\btarget (?:of|price|is)\b", r"\bbullish\b", r"\bbearish\b",
    r"\bundervalued\b", r"\bovervalued\b", r"\bfair value\b", r"\bintrinsic value\b",
    r"\bupside\b", r"\bdownside\b", r"\bi(?:'m| am) (?:buying|selling|adding|trimming|long|short)\b",
    r"\bi (?:bought|sold|added|trimmed)\b", r"\b(?:buy|sell|short) (?:it|this|the stock|shares)\b",
    r"\bgo(?:ing|es)? (?:up|down) to\b", r"\bhead(?:ed|ing)? (?:to|towards)\b",
    r"\bby (?:the )?end of (?:the )?year\b", r"\bnext (?:quarter|year|earnings)\b",
    r"\b(?:call|put) options?\b", r"\bstrong buy\b", r"\bpercent upside\b",
    r"\$\d[\d,.]*", r"\b(?:i think|i believe|i expect)\b[^.]{0,80}\b(?:stock|shares|price)\b",
    r"\bcould (?:double|triple|10x|run|rip|drop|crash)\b", r"\bbuy the dip\b",
    r"\baccumulat(?:e|ing)\b", r"\bmy (?:position|portfolio)\b",
]
_SIGNAL_RE = [re.compile(p, re.I) for p in _SIGNALS]


def keyword_score(text: str) -> int:
    """Number of distinct signal patterns present (0 = nothing prediction-like)."""
    return sum(1 for r in _SIGNAL_RE if r.search(text))


# ── Data ────────────────────────────────────────────────────────────────────
def sample_ids(n: int) -> tuple[list, list]:
    d = json.load(open(CKPT))
    done = [v for v in d["videos"] if v["status"] == "done" and v.get("result")]
    done.sort(key=lambda v: v.get("attempted_at") or "", reverse=True)
    pos = [v["video_id"] for v in done if v["result"].get("status") == "ok_inserted"]
    neg = [v["video_id"] for v in done if v["result"].get("status") == "ok_no_predictions"]
    return pos[: n * 2], neg[: n * 2]


def fetch_transcripts(ids: list, n: int, cur) -> dict:
    cur.execute("""SELECT video_id, transcript_text FROM video_transcripts
                   WHERE video_id = ANY(%s) AND length(transcript_text) > 200""", (ids,))
    by_id = dict(cur.fetchall())
    return {vid: by_id[vid] for vid in ids if vid in by_id}  # recency order


def fetch_truth(ids: list, cur) -> dict:
    """{video_id: {(ticker, direction), ...}} from Sonnet's stored rows."""
    truth = {vid: set() for vid in ids}
    cur.execute("""SELECT source_platform_id, ticker, direction FROM predictions
                   WHERE source_platform_id LIKE ANY(%s)""",
                ([f"yt_{v}_%" for v in ids],))
    for spid, ticker, direction in cur.fetchall():
        for vid in ids:
            if spid.startswith(f"yt_{vid}_"):
                truth[vid].add(((ticker or "").upper(), (direction or "").lower()))
                break
    return truth


# ── Model run ───────────────────────────────────────────────────────────────
def classify(transcripts: dict) -> dict:
    out: dict = {}
    batch: dict = {}
    chars = 0

    def flush():
        nonlocal batch, chars
        if not batch:
            return
        prompt = ccr.build_cc_prompt(batch, conditional=True,
                                     long_horizon_rule=True, target_hygiene=True)
        entries, err = ccr.run_cc_classifier(prompt)
        if err:
            print(f"  batch failed ({err}); retrying once", flush=True)
            entries, err = ccr.run_cc_classifier(prompt)
        if err:
            print(f"  batch failed twice ({err}); counted as errors", flush=True)
            for vid in batch:
                out[vid] = None
        else:
            got = {str(e.get("video_id")): e.get("predictions") or [] for e in entries}
            for vid in batch:
                out[vid] = got.get(vid)
        print(f"  classified {len(out)}/{len(transcripts)}", flush=True)
        batch, chars = {}, 0

    for vid, text in transcripts.items():
        if batch and (chars + len(text) > ccr.MAX_BATCH_CHARS
                      or len(batch) >= ccr.MAX_BATCH_VIDEOS):
            flush()
        batch[vid] = text
        chars += len(text)
    flush()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40, help="videos per class")
    ap.add_argument("--spend", action="store_true", help="call the paid API")
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--backend", choices=["api", "cc"], default="api",
                    help="cc = run through `claude -p` on the Claude subscription "
                         "(no API bill; cost is still estimated from token usage)")
    a = ap.parse_args(_args)
    ccr._API_MODEL_FOR["sonnet"] = a.model
    ccr.CLAUDE_MODEL = a.model  # used by the cc backend
    if a.backend == "cc":
        os.makedirs(ccr.CC_CWD, exist_ok=True)

    url = os.environ["DATABASE_PUBLIC_URL"]
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True)
    cur = conn.cursor()
    pos_ids, neg_ids = sample_ids(a.n)
    pos = dict(list(fetch_transcripts(pos_ids, a.n, cur).items())[: a.n])
    neg = dict(list(fetch_transcripts(neg_ids, a.n, cur).items())[: a.n])
    truth = fetch_truth(list(pos), cur)
    print(f"sample: {len(pos)} positives, {len(neg)} negatives")

    report: dict = {"model": a.model, "n_pos": len(pos), "n_neg": len(neg)}

    # 1. keyword pre-filter (free)
    ps = [keyword_score(t) for t in pos.values()]
    ns = [keyword_score(t) for t in neg.values()]
    kw = []
    for th in (1, 2, 3, 4, 5):
        rec = sum(s >= th for s in ps) / max(len(ps), 1)
        skip = sum(s < th for s in ns) / max(len(ns), 1)
        kw.append({"threshold": th, "recall": round(rec, 3), "skip_rate": round(skip, 3)})
        print(f"keyword >= {th}: recall {rec:.1%}, skips {skip:.1%} of empty videos")
    report["keyword_prefilter"] = kw
    chars = sum(len(t) for t in list(pos.values()) + list(neg.values()))
    report["est_input_tokens"] = chars // 4
    pin, pout, pcr, pcw = PRICES.get(a.model, PRICES["claude-haiku-5-5"])
    print(f"estimated input ~{chars // 4:,} tokens -> ~${chars / 4 / 1e6 * pin:.2f} "
          f"input cost for the paid step")

    if a.spend:
        res = classify({**pos, **neg})
        tp = fn = fp = 0
        neg_false_calls = 0
        bad_quotes = errors = 0
        per_video = {}
        for vid, preds in res.items():
            if preds is None:
                errors += 1
                continue
            text = pos.get(vid) or neg.get(vid) or ""
            got = {((p.get("ticker") or "").upper(), (p.get("direction") or "").lower())
                   for p in preds}
            bad_quotes += sum(1 for p in preds
                              if (p.get("verbatim_quote") or "") not in text)
            if vid in pos:
                t = truth.get(vid, set())
                tp += len(t & got)
                fn += len(t - got)
                fp += len(got - t)
                per_video[vid] = {"sonnet": sorted(t), "model": sorted(got)}
            elif got:
                neg_false_calls += 1
                per_video[vid] = {"sonnet": [], "model": sorted(got)}
        u = ccr.API_USAGE
        cost = (u["input"] * pin + u["output"] * pout + u["cache_read"] * pcr
                + u["cache_write"] * pcw) / 1e6
        n_vid = len(res) - errors
        report.update({
            "agreement_recall_vs_sonnet": round(tp / max(tp + fn, 1), 3),
            "extra_calls_vs_sonnet": fp,
            "empty_videos_with_calls": neg_false_calls,
            "quotes_not_in_transcript": bad_quotes,
            "errors": errors, "usage": u, "cost_usd": round(cost, 4),
            "cost_per_video_usd": round(cost / max(n_vid, 1), 5),
            "per_video": per_video,
        })
        print(f"\nmatched Sonnet's (ticker, direction) calls: {tp}/{tp + fn} "
              f"({report['agreement_recall_vs_sonnet']:.1%})")
        print(f"extra calls Sonnet did not make: {fp}")
        print(f"empty videos where the model found calls: {neg_false_calls}/{len(neg)}")
        print(f"quotes not found verbatim in transcript: {bad_quotes}")
        print(f"errors: {errors}; tokens {u}; API-price equivalent ${cost:.4f} "
              f"(${report['cost_per_video_usd']:.5f}/video)")

    path = os.path.join(os.path.dirname(CKPT), f"api_model_eval_{a.model}.json")
    with open(path, "w") as f:
        json.dump(report, f, indent=1, default=list)
    print(f"report: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
