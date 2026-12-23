"""Second filter for calls held by read_stored_transcripts.py (no DB writes).

The stored-transcript reader writes held calls to holding JSONL files. Before
any of them is offered for insert, each insert candidate (kind forecast /
conditional, bullish or bearish, said by the host) is checked by the
prediction judge with a guideline prompt (judge v3: share-price call with a
forward anchor, in the stored direction). This script only reads: holding
files, plus the stored transcripts (read-only DB session) for the text around
each quote. Verdicts go to OUT_DIR/verdicts.jsonl, resumable.

  python3 scripts/judge_held_calls.py run OUT_DIR --prompt judge_v3_guideline.md \
      --holding 'HOLD/holding_00*.jsonl' [--shard 0/4] [--limit-videos N] [--done-from DIR]
  python3 scripts/judge_held_calls.py run OUT2 --prompt STRICT.md --holding ... \
      --only-kept-from DIR1 --only-kept-from DIR2     (second pass on kept calls)
  python3 scripts/judge_held_calls.py summary OUT_DIR
  python3 scripts/judge_held_calls.py sample OUT_DIR --n 60 [--seed 7]

Holding rows are de-duplicated by video_id: a prompt_rev 2 row wins over an
older one, otherwise the last row read wins (files are read in sorted order).
On a usage-limit answer the run waits LIMIT_WAIT_S and tries again; a batch
that hit the limit is never written.
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import read_stored_transcripts as rsr  # noqa: E402
from scripts.prediction_judge import judge  # noqa: E402

CONTEXT_CHARS = judge.CONTEXT_CHARS   # same cut as the judge eval
BATCH = int(os.environ.get("HELD_JUDGE_BATCH", "10"))
MODEL = os.environ.get("HELD_JUDGE_MODEL", "haiku")
LIMIT_WAIT_S = int(os.environ.get("HELD_JUDGE_LIMIT_WAIT_S", "900"))
VIDEO_CHUNK = 40                      # transcripts fetched per DB round trip

# Same plain-language types as the judge tuning runner.
TYPE_OF = {
    "forecast": "forecast", "conditional": "conditional_forecast",
    "direction_mismatch": "wrong_direction", "reported_speech": "other_speaker",
    "operational_not_price": "business", "wrong_ticker": "business",
    "past_tense": "business", "soft_wording": "soft_forecast",
    "certain": "forecast", "needs_review": "needs_review", "valuation": "valuation_call", "unclear": "needs_review",
}


def load_rows(patterns: list[str]) -> list[dict]:
    """All holding rows, one per video (prompt_rev 2 preferred, then last)."""
    paths = sorted({p for pat in patterns for p in glob.glob(os.path.expanduser(pat))})
    if not paths:
        raise SystemExit(f"no holding files match {patterns}")
    best: dict[str, dict] = {}
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue  # a half-written last line while a reader runs
                vid = r.get("video_id")
                if not vid:
                    continue
                old = best.get(vid)
                if old and (old.get("prompt_rev") or 1) > (r.get("prompt_rev") or 1):
                    continue
                best[vid] = r
    return list(best.values())


def make_key(video_id: str, prompt_rev, idx: int) -> str:
    """Call key: the same video re-read with a newer prompt gets new keys."""
    return f"{video_id}#r{prompt_rev or 1}#{idx}"


def key_of(rec: dict) -> str:
    """Key of a stored verdict; older files used video#idx (no rev)."""
    return make_key(rec["video_id"], rec.get("prompt_rev"), rec["idx"])


def candidates(rows: list[dict], shard: str | None, done: set) -> list[dict]:
    out = []
    for r in rows:
        vid = r["video_id"]
        if not rsr.in_shard(vid, shard):
            continue
        preds = r.get("predictions") or []
        keep = {id(p) for p in rsr.insert_candidates(preds)}
        for k, p in enumerate(preds):
            if id(p) not in keep:
                continue
            key = make_key(vid, r.get("prompt_rev"), k)
            if key in done:
                continue
            out.append({"key": key, "video_id": vid, "idx": k,
                        "ticker": (p.get("ticker") or "").upper(),
                        "direction": (p.get("direction") or "").lower(),
                        "kind": p.get("kind"), "speaker": p.get("speaker"),
                        "quote": (p.get("verbatim_quote") or p.get("quote") or "").strip(),
                        "prompt_rev": r.get("prompt_rev") or 1})
    return out


def context_for(quote: str, text: str) -> tuple[str, bool]:
    """Text around the quote in the stored transcript (normalised: lower
    case, no punctuation, like the quote check). Quote alone if not found."""
    from jobs.youtube_classifier import _norm_for_quote
    q = _norm_for_quote(quote)
    t = _norm_for_quote(text or "")
    i = t.find(q) if len(q.split()) >= 4 else -1
    if i < 0:
        return quote, False
    half = max(0, (CONTEXT_CHARS - len(q)) // 2)
    a = max(0, i - half)
    b = min(len(t), i + len(q) + half)
    return t[a:b], True


def render(batch: list[dict]) -> str:
    parts = []
    for n, c in enumerate(batch, 1):
        parts.append(f"### Candidate id={n}\nTicker: {c['ticker']}\n"
                     f"Stored direction: {c['direction']}\nPlatform: YouTube transcript\n"
                     f"Extracted quote: {c['quote'] or '(none)'}\n"
                     f"Surrounding text: {c['context'][:CONTEXT_CHARS]}\n")
    return "CANDIDATES:\n\n" + "\n".join(parts)


def call_model(prompt: str) -> tuple[str, dict]:
    """One lean `claude -p` call on the subscription (no tools, short system
    prompt). Waits and retries on a usage-limit answer."""
    import subprocess
    from scripts import cc_recover_classifier_errors as cc
    cmd = [cc._claude_bin(), "-p", "--output-format", "json", "--model", MODEL,
           "--strict-mcp-config", "--no-session-persistence",
           "--tools", "", "--disable-slash-commands", "--system-prompt",
           "You check extracted stock predictions. Follow the user's instructions "
           "exactly and answer with the JSON they ask for, nothing else."]
    os.makedirs(cc.CC_CWD, exist_ok=True)
    while True:
        t0 = time.time()
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                              cwd=cc.CC_CWD, env=cc._subprocess_env(),
                              timeout=cc.CLAUDE_TIMEOUT)
        blob = ((proc.stdout or "") + "\n" + (proc.stderr or "")).lower()
        # Limit words count only on a failed call: a successful answer can
        # itself say "limit" (limit orders, "hit your target").
        failed = proc.returncode != 0 or '"is_error":true' in blob or '"is_error": true' in blob
        if failed and ("usage limit" in blob or "limit reached" in blob or "limit will reset" in blob
                or '"api_error_status":429' in blob or '"api_error_status": 429' in blob
                or ("hit your" in blob and "limit" in blob)):
            print(f"usage limit; waiting {LIMIT_WAIT_S} s", flush=True)
            time.sleep(LIMIT_WAIT_S)
            continue
        break
    if proc.returncode != 0:
        raise RuntimeError(f"claude_exit_{proc.returncode}: {(proc.stderr or '')[:200]}")
    env = json.loads(proc.stdout)
    if env.get("is_error"):
        raise RuntimeError(f"claude_is_error: {str(env.get('result'))[:200]}")
    u = env.get("usage") or {}
    return env.get("result") or "", {
        "input_tokens": u.get("input_tokens", 0),
        "cache_write_tokens": u.get("cache_creation_input_tokens", 0),
        "cache_read_tokens": u.get("cache_read_input_tokens", 0),
        "output_tokens": u.get("output_tokens", 0),
        "api_equiv_usd": env.get("total_cost_usd") or 0,
        "seconds": round(time.time() - t0, 1)}


def load_done(out_dir: Path) -> set:
    p = out_dir / "verdicts.jsonl"
    if not p.exists():
        return set()
    done = set()
    for line in open(p, encoding="utf-8"):
        try:
            done.add(key_of(json.loads(line)))
        except (json.JSONDecodeError, KeyError):
            pass
    return done


def cmd_run(args) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    template = Path(args.prompt).read_text(encoding="utf-8")
    if "{candidates}" not in template:
        raise SystemExit("prompt has no {candidates} slot")
    rows = load_rows(args.holding)
    done = load_done(out_dir)
    for extra in args.done_from or []:
        done |= load_done(Path(os.path.expanduser(extra)))
    todo = candidates(rows, args.shard, done)
    if args.only_kept_from:  # second pass: only calls an earlier pass kept
        keep_keys = {key_of(v) for v in _verdicts(Path(os.path.expanduser(args.only_kept_from[0])),
                                                   args.only_kept_from[1:]) if kept(v)}
        todo = [c for c in todo if c["key"] in keep_keys]
    vids = list(dict.fromkeys(c["video_id"] for c in todo))
    if args.limit_videos:
        vids = vids[:args.limit_videos]
        keep = set(vids)
        todo = [c for c in todo if c["video_id"] in keep]
    print(f"{len(rows)} held videos, {len(todo)} candidates to judge in {len(vids)} videos",
          flush=True)
    engine = rsr._engine()
    db = rsr._session(engine)   # read-only session
    t0, n_done = time.time(), 0
    vpath, upath = out_dir / "verdicts.jsonl", out_dir / "usage.jsonl"
    for v0 in range(0, len(vids), VIDEO_CHUNK):
        chunk_vids = vids[v0:v0 + VIDEO_CHUNK]
        texts = rsr.fetch_texts(db, chunk_vids)
        db.rollback()
        chunk_set = set(chunk_vids)
        chunk = [c for c in todo if c["video_id"] in chunk_set]
        for c in chunk:
            c["context"], c["quote_found"] = context_for(c["quote"], texts.get(c["video_id"], ""))
        for i in range(0, len(chunk), BATCH):
            batch = chunk[i:i + BATCH]
            want = set(range(1, len(batch) + 1))
            prompt = template.replace("{candidates}", render(batch))
            for attempt in range(3):
                try:
                    text, stats = call_model(prompt)
                    ans = judge.parse_answers(text, want)
                    break
                except Exception as exc:  # model or parse failure
                    print(f"retry {attempt + 1}: {exc}", flush=True)
                    time.sleep(5 * (attempt + 1))
            else:
                with open(out_dir / "failed.jsonl", "a", encoding="utf-8") as f:
                    for c in batch:
                        f.write(json.dumps({"key": c["key"]}) + "\n")
                continue
            with open(vpath, "a", encoding="utf-8") as f:
                for n, c in enumerate(batch, 1):
                    a = ans[n]
                    rec = {k: c[k] for k in ("key", "video_id", "idx", "ticker", "direction",
                                             "kind", "speaker", "prompt_rev", "quote_found")}
                    rec.update(valid=a["valid"], reason=a["reason"],
                               judge_direction=a["direction"],
                               type=TYPE_OF.get(a["reason"], "opinion"))
                    f.write(json.dumps(rec) + "\n")
            with open(upath, "a", encoding="utf-8") as f:
                f.write(json.dumps({"rows": len(batch), "model": MODEL, **stats}) + "\n")
            n_done += len(batch)
            print(f"{n_done}/{len(todo)} {round(time.time() - t0)} s", flush=True)
    db.close()
    return 0


def _verdicts(out_dir: Path, also: list | None = None) -> list[dict]:
    """Verdicts from out_dir plus any --also dirs, one per call key."""
    by_key = {}
    for d in [out_dir] + [Path(os.path.expanduser(a)) for a in also or []]:
        p = d / "verdicts.jsonl"
        if not p.exists():
            continue
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            by_key[key_of(r)] = r
    return list(by_key.values())


def kept(v: dict) -> bool:
    return bool(v["valid"]) and v.get("judge_direction") in (None, v["direction"])


def _current(vs: list[dict], holding: list[str] | None) -> list[dict]:
    """Only verdicts for calls in the videos' current holding rows (a video
    re-read with a newer prompt makes its older verdicts stale)."""
    if not holding:
        return vs
    live = {c["key"] for c in candidates(load_rows(holding), None, set())}
    return [v for v in vs if key_of(v) in live]


def cmd_summary(args) -> int:
    out_dir = Path(args.out_dir)
    vs = _current(_verdicts(out_dir, args.also), args.holding)
    k = [v for v in vs if kept(v)]
    usage = []
    if (out_dir / "usage.jsonl").exists():
        usage = [json.loads(l) for l in open(out_dir / "usage.jsonl", encoding="utf-8") if l.strip()]
    rep = {
        "judged": len(vs), "kept": len(k),
        "kept_pct": round(100 * len(k) / max(1, len(vs)), 1),
        "videos_with_kept": len({v["video_id"] for v in k}),
        "kept_by_kind": dict(Counter(v.get("kind") for v in k)),
        "rejected_by_reason": dict(Counter(v["reason"] for v in vs if not kept(v)).most_common()),
        "quote_not_found": sum(1 for v in vs if not v.get("quote_found")),
        "usage": {key: round(sum(u.get(key, 0) for u in usage), 4) for key in
                  ("rows", "input_tokens", "cache_write_tokens", "cache_read_tokens",
                   "output_tokens", "api_equiv_usd", "seconds")},
        "calls": len(usage),
    }
    print(json.dumps(rep, indent=1))
    return 0


def cmd_sample(args) -> int:
    """A random sample of KEPT calls with their text, for a hand read
    (precision). Written as CSV next to the verdicts; label column empty."""
    out_dir = Path(args.out_dir)
    vs = [v for v in _current(_verdicts(out_dir, args.also), args.holding) if kept(v)]
    rng = random.Random(args.seed)
    pick = rng.sample(vs, min(args.n, len(vs)))
    rows = load_rows(args.holding)
    by_vid = {r["video_id"]: r for r in rows}
    engine = rsr._engine()
    db = rsr._session(engine)
    texts = rsr.fetch_texts(db, list({v["video_id"] for v in pick}))
    db.rollback()
    db.close()
    path = out_dir / f"sample_kept_{args.n}_seed{args.seed}.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["key", "video", "ticker", "direction", "kind", "quote", "context", "label"])
        for v in pick:
            p = (by_vid.get(v["video_id"], {}).get("predictions") or [])[v["idx"]]
            quote = (p.get("verbatim_quote") or p.get("quote") or "").strip()
            ctx, _ = context_for(quote, texts.get(v["video_id"], ""))
            w.writerow([key_of(v), f"https://youtu.be/{v['video_id']}", v["ticker"],
                        v["direction"], v.get("kind"), quote, ctx, ""])
    print(path)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("out_dir")
    r.add_argument("--prompt", required=True)
    r.add_argument("--holding", action="append", required=True)
    r.add_argument("--shard")
    r.add_argument("--limit-videos", type=int, default=0)
    r.add_argument("--done-from", action="append", default=[],
                   help="another verdicts dir whose judged calls to skip (repeatable)")
    r.add_argument("--only-kept-from", action="append", default=[],
                   help="second pass: judge only calls KEPT in these verdict dirs (repeatable)")
    s = sub.add_parser("summary")
    s.add_argument("out_dir")
    s.add_argument("--also", action="append", default=[], help="more verdicts dirs")
    s.add_argument("--holding", action="append", default=[],
                   help="count only verdicts for the current holding rows")
    m = sub.add_parser("sample")
    m.add_argument("out_dir")
    m.add_argument("--holding", action="append", required=True)
    m.add_argument("--n", type=int, default=60)
    m.add_argument("--seed", type=int, default=7)
    m.add_argument("--also", action="append", default=[], help="more verdicts dirs")
    args = ap.parse_args(argv)
    return {"run": cmd_run, "summary": cmd_summary, "sample": cmd_sample}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
