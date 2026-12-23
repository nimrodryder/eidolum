"""Second opinion on the exam labels from another company's model (Gemini).

The model sees only the label definitions below, the public quote, the text
around it, the ticker and the stored direction. It never sees our labels, a
filter verdict, or anything about the project.

    python3 -m scripts.prediction_judge.exam.second_opinion run SNAP OUT --key-file K [--section sealed]
    python3 -m scripts.prediction_judge.exam.second_opinion score OUT

`score` compares with exam_set.csv and writes OUT/disagreements.jsonl (row text
for one re-read; it stays outside the repo). For sealed rows report totals only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from scripts.prediction_judge.exam import exam as ex

DEFINITIONS = """You label short passages from finance videos and posts. Each passage names a stock ticker and the direction (bullish or bearish) that an automatic tool stored for it. Read the quote and the text around it, then give one label:

P  a firm forecast by the speaker about this stock's price: a target price, a percent move, or a clear up/down outcome tied to a time ("by next year", "in 12 months"). A single concluded fair value stated against today's price ("it's worth 80, it trades at 50") counts as P.
C  a conditional forecast by the speaker: an explicit trigger AND a checkable price outcome that the speaker commits to ("if it breaks 50 it goes to 60").
S  soft or hedged wording, even with a number: "could", "might", "maybe", "I wouldn't be surprised", "there's a chance". Not a forecast.
O  an opinion, a recommendation or a feeling without a checkable outcome: "I like it", "great company", "I'm buying more", "it's undervalued" with no number, model ranges or scenarios (bear/base/bull), buy or sell plans ("I'd buy at 40").
B  not about the share price: business results, products, news, earnings facts, or the stock is only mentioned.
R  a forecast that the speaker reports from someone else (an analyst, a guest, a news source) without making it their own.
W  a real forecast (P or C) by the speaker whose direction is the opposite of the stored direction.

Answer with JSON only, no prose: an array with one object per passage, in the same order:
[{"id": <id>, "label": "P"|"C"|"S"|"O"|"B"|"R"|"W", "direction": "bullish"|"bearish"|null}]
direction is the speaker's own view on the price, or null.

Passages:
"""

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def render(rows: list[dict], context_chars: int = 900) -> str:
    out = []
    for r in rows:
        ctx = (r.get("context") or "")[:context_chars]
        out.append(f"id={r['exam_id']} | ticker {r.get('ticker')} | stored direction {r.get('stored_direction')}\n"
                   f"quote: {r.get('quote') or ''}\ntext around it: {ctx}\n")
    return "\n".join(out)


def build_prompt(rows: list[dict]) -> str:
    return DEFINITIONS + render(rows)


def parse(text: str, want: set[int]) -> dict[int, dict]:
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("["):]
    arr = json.loads(t[t.find("["):t.rfind("]") + 1])
    got = {}
    for o in arr:
        i = int(o["id"])
        lab = str(o.get("label", "")).strip().upper()[:1]
        if i in want and lab in ex.ALL_LABELS:
            got[i] = {"label": lab, "direction": o.get("direction")}
    missing = want - set(got)
    if missing:
        raise ValueError(f"no usable answer for {sorted(missing)}")
    return got


def gemini_caller(model: str, key: str, seen_versions: set | None = None):
    def call(prompt: str) -> str:
        body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                           "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}).encode()
        req = urllib.request.Request(GEMINI_URL.format(model=model), data=body,
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read())
        if seen_versions is not None and data.get("modelVersion"):
            seen_versions.add(data["modelVersion"])
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    return call


def cmd_run(a, call=None) -> int:
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    prereg_sha = hashlib.sha256(Path(a.prereg).read_bytes()).hexdigest() if a.prereg else None
    print(f"run started {started} prereg sha256 {prereg_sha}", flush=True)
    exam = [r for r in ex.load_exam_set() if r["section"] == a.section]
    snap = ex.load_snapshot(Path(a.snap_dir))
    rows = [dict(snap[r["exam_id"]]) for r in exam if r["exam_id"] in snap]
    if getattr(a, "limit", None):
        rows = rows[:a.limit]
    versions: set = set()
    if call is None:
        key = Path(a.key_file).read_text().strip() if a.key_file else os.environ["GEMINI_API_KEY"]
        call = gemini_caller(a.model, key, versions)
    vpath = out / "verdicts.jsonl"
    done = {}
    if vpath.exists():
        for ln in open(vpath, encoding="utf-8"):
            if ln.strip():
                v = json.loads(ln)
                done[v["exam_id"]] = v
    todo = [r for r in rows if r["exam_id"] not in done]
    need = -(-len(todo) // a.batch)
    if need > a.daily_limit:
        print(f"needs {need} requests but the daily limit is {a.daily_limit}: raise --batch or split the run",
              flush=True)
        return 2
    requests = 0
    failed: Counter = Counter()

    def write_meta(status: str) -> None:
        # Written after every batch and on every exit, so a stopped run still
        # says which model answered and how many requests failed and why.
        answered = sum(1 for ln in open(vpath, encoding="utf-8") if ln.strip()) if vpath.exists() else 0
        meta = {"status": status, "started": started, "updated": datetime.now(timezone.utc).isoformat(),
                "model": a.model, "model_versions_answered": sorted(versions), "batch": a.batch,
                "section": a.section, "rows": len(rows), "answered": answered, "requests": requests,
                "failed_requests": dict(failed), "prereg_sha256": prereg_sha,
                "definitions_sha": hashlib.sha256(DEFINITIONS.encode()).hexdigest()[:12]}
        (out / "meta.json").write_text(json.dumps(meta, indent=1))
        print(json.dumps(meta), flush=True)

    with open(vpath, "a", encoding="utf-8") as f:
        for i in range(0, len(todo), a.batch):
            batch = todo[i:i + a.batch]
            want = {r["exam_id"] for r in batch}
            for attempt in range(4):
                if requests >= a.daily_limit:
                    print(f"used {requests} requests = daily limit; stopping (resumable)", flush=True)
                    f.flush()
                    write_meta("stopped_request_cap")
                    return 3
                try:
                    requests += 1
                    got = parse(call(build_prompt(batch)), want)
                    break
                except Exception as exc:  # 503 / bad JSON: wait and retry; daily quota: stop
                    msg = f"{type(exc).__name__}: {exc}"
                    body = getattr(exc, "read", None)
                    if body:
                        try:
                            msg += " " + exc.read().decode("utf-8", "replace")[:400]
                        except Exception:
                            pass
                    kind = ("503" if "503" in msg else "429" if "429" in msg else
                            "bad_json" if isinstance(exc, (ValueError, KeyError)) else type(exc).__name__)
                    failed[kind] += 1
                    if "429" in msg and ("PerDay" in msg or "per day" in msg.lower() or "quota" in msg.lower()):
                        print(f"daily quota reached after {requests} requests; stopping (resumable)", flush=True)
                        f.flush()
                        write_meta("stopped_daily_quota")
                        return 3
                    print(f"retry {attempt + 1}: {msg[:200]}", flush=True)
                    time.sleep(20 * (attempt + 1))
            else:
                print("giving up on a batch; its rows stay unanswered", flush=True)
                continue
            for r in batch:
                v = {"exam_id": r["exam_id"], **got[r["exam_id"]]}
                f.write(json.dumps(v) + "\n")
            f.flush()
            print(f"{i + len(batch)}/{len(todo)}", flush=True)
            write_meta("running")
            time.sleep(a.pause)
    write_meta("finished")
    return 0


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def kappa_ci(pairs: list[tuple[str, str]], reps: int = 2000, seed: int = 20261223) -> tuple[float, float]:
    import random
    rnd = random.Random(seed)
    vals = sorted(k for k in (kappa([rnd.choice(pairs) for _ in pairs]) for _ in range(reps)) if k is not None)
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def real(lab: str) -> str:
    return "real" if lab in ex.REAL else "not_real"


def cmd_score(a) -> int:
    out = Path(a.out_dir)
    ver = {}
    for ln in open(out / "verdicts.jsonl", encoding="utf-8"):
        if ln.strip():
            v = json.loads(ln)
            ver[int(v["exam_id"])] = v
    exam = {r["exam_id"]: r for r in ex.load_exam_set() if r["exam_id"] in ver and r["label"]}
    pairs = [(exam[i]["label"], ver[i]["label"]) for i in sorted(exam)]
    bin_pairs = [(real(x), real(y)) for x, y in pairs]
    agree = sum(x == y for x, y in bin_pairs)
    k = kappa(bin_pairs)
    lo, hi = kappa_ci(bin_pairs) if bin_pairs else (None, None)
    conf = Counter(f"{x}>{y}" for x, y in pairs)
    by_origin = {}
    for i in sorted(exam):
        o = exam[i]["origin"]
        d = by_origin.setdefault(o, {"rows": 0, "agree_real": 0})
        d["rows"] += 1
        d["agree_real"] += real(exam[i]["label"]) == real(ver[i]["label"])
    snap = ex.load_snapshot(Path(a.snap_dir)) if a.snap_dir else {}
    with open(out / "disagreements.jsonl", "w", encoding="utf-8") as f:
        for i in sorted(exam):
            if real(exam[i]["label"]) != real(ver[i]["label"]):
                s = snap.get(i, {})
                f.write(json.dumps({"exam_id": i, "ours": exam[i]["label"], "gemini": ver[i]["label"],
                                    "ticker": s.get("ticker"), "stored_direction": s.get("stored_direction"),
                                    "quote": s.get("quote"), "context": s.get("context")}, ensure_ascii=False) + "\n")
    rep = {"rows": len(pairs), "answered": len(ver),
           "real_agreement": {"k": agree, "n": len(bin_pairs),
                              "ci95": [round(x, 3) for x in ex.wilson(agree, len(bin_pairs))]},
           "kappa_real": None if k is None else round(k, 3),
           "kappa_real_ci95": None if lo is None else [round(lo, 3), round(hi, 3)],
           "kappa_7way": None if not pairs else round(kappa(pairs), 3),
           "confusion_ours_gemini": dict(sorted(conf.items())),
           "by_origin": by_origin,
           "disagreements_real": len(bin_pairs) - agree,
           "counted_by": "tool-run comparison; our labels a manual count by one reader"}
    (out / "score.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run"); s.add_argument("snap_dir"); s.add_argument("out_dir")
    s.add_argument("--section", default="sealed", choices=("tune", "holdout", "sealed"))
    s.add_argument("--model", default="gemini-3.5-flash"); s.add_argument("--key-file")
    s.add_argument("--batch", type=int, default=25); s.add_argument("--pause", type=float, default=6.0)
    s.add_argument("--daily-limit", dest="daily_limit", type=int, default=20,
                   help="requests this run may send, retries included")
    s.add_argument("--limit", type=int, default=None, help="only the first N rows (batch-size check)")
    s.add_argument("--prereg"); s.set_defaults(fn=cmd_run)
    s = sub.add_parser("score"); s.add_argument("out_dir"); s.add_argument("--snap-dir", dest="snap_dir")
    s.set_defaults(fn=cmd_score)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
