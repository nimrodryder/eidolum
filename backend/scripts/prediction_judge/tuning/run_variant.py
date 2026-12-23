"""Shadow-run a judge prompt variant on the hand-labelled calls and score it.

Reads the DB (read-only session), calls `claude -p` with the Max login exactly
as judge.py does, writes files only. Nothing is written to the database.

  cd backend/scripts/prediction_judge
  PREDICTION_JUDGE_STATE=<out_dir> DATABASE_PUBLIC_URL=... \
    python3 tuning/run_variant.py <out_dir> <prompt.md> [--stored-direction] [--half tune|holdout|all]
  python3 tuning/run_variant.py <out_dir> --score-only
  ... run_variant.py <out_dir> <prompt.md> --stored-direction --old 20000 [--gap 5]
      (all old YouTube rows id <= 781137; resumable; each verdict gets a "type")
  ... run_variant.py <dir2> <stricter.md> --stored-direction --valid-from <dir>/verdicts.jsonl --gap 5
      (second pass only on calls the first pass kept)

Halves: tune = even prediction ids, holdout = odd ids (labels_689.csv).
Labels: P real forecast, O opinion, B not about the stock, W stored direction opposite,
S soft-worded call with a number ("could", "wouldn't be surprised"): NOT a forecast under
Nimrod's rule (2026-06-17, confirmed 2026-12-22); counted like O (should be rejected).
C explicit conditional call with a price outcome ("if the deal closes, a 70% gain"): kept
as its own group; a filter may keep it as "conditional".
labels_689.csv corrected 2026-12-22: 79 calls stored bearish/neutral had been read as
stored bullish; wrong direction is ~1% (6 of 689), not 9%.
"""
import csv, json, os, sys, time
from collections import Counter, defaultdict
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import judge  # noqa: E402

LABELS = HERE / "labels_689.csv"

# Plain-language type per verdict, for showing non-forecasts labelled (not deleted).
TYPE_OF = {
    "forecast": "forecast", "conditional": "conditional_forecast",
    "direction_mismatch": "wrong_direction",
    "reported_speech": "other_speaker",
    "operational_not_price": "business", "wrong_ticker": "business", "past_tense": "business", "soft_wording": "soft_forecast",
    "certain": "forecast", "needs_review": "needs_review", "valuation": "valuation_call", "unclear": "needs_review",
}  # every other reason -> "opinion"


def type_of(reason):
    return TYPE_OF.get(reason, "opinion")


def load_labels():
    return {int(r["prediction_id"]): (r["label"], r["set"]) for r in csv.DictReader(open(LABELS))}


def half_of(pid):
    return "tune" if pid % 2 == 0 else "holdout"


def render(rows, with_dir):
    parts = []
    for r in rows:
        platform = "YouTube transcript" if r["source"] == "youtube" else "X post"
        ctx = (r["context"] or "")[:judge.CONTEXT_CHARS]
        extra = f"Stored direction: {r['stored']}\n" if with_dir else ""
        parts.append(f"### Candidate id={r['id']}\nTicker: {r['ticker']}\n{extra}Platform: {platform}\n"
                     f"Extracted quote: {r['quote'] or '(none)'}\nSurrounding text: {ctx}\n")
    return "CANDIDATES:\n\n" + "\n".join(parts)


OLD_SQL = """SELECT id FROM predictions
    WHERE source_type = 'youtube' AND id <= 781137
      AND COALESCE(is_no_gradeable_claim, FALSE) = FALSE
    ORDER BY id LIMIT %s"""


def run(out_dir, prompt_path, with_dir, half, old_n=0, gap_s=0.0, valid_from=None):
    labels = load_labels()
    ids = sorted(i for i in labels if half == "all" or half_of(i) == half)
    if valid_from:  # second, stricter pass on the calls an earlier pass kept
        ids = sorted({v["id"] for vf in valid_from.split(",") for v in map(json.loads, open(vf))
                      if v["valid"] and v.get("direction") in (None, v["stored_direction"])})
    conn, cur_cls = judge.db_connect()
    conn.set_session(readonly=True)
    with conn.cursor(cursor_factory=cur_cls) as cur:
        if old_n:
            cur.execute(OLD_SQL, (old_n,))
            ids = [r["id"] for r in cur.fetchall()]
        cur.execute("""SELECT id, forecaster_id, ticker, direction, source_type, source_verbatim_quote,
                              exact_quote, context, quote_context
                       FROM predictions WHERE id = ANY(%s) ORDER BY id""", (ids,))
        rows = [dict(r) for r in cur.fetchall()]
    conn.rollback(); conn.close()
    vpath = Path(out_dir) / "verdicts.jsonl"
    done = {json.loads(l)["id"] for l in open(vpath)} if vpath.exists() else set()
    cands = []
    for r in rows:
        if r["id"] in done:
            continue
        c = judge.candidate_from_row(r)
        c["stored"] = r["direction"]
        c["fid"] = r["forecaster_id"]
        c["tkr"] = r["ticker"]
        cands.append(c)
    template = Path(prompt_path).read_text(encoding="utf-8")
    print(f"{len(ids)} ids, {len(rows)} found, {len(cands)} to judge", flush=True)
    t0 = time.time()
    with open(vpath, "a") as f:
        for i in range(0, len(cands), judge.BATCH):
            batch = cands[i:i + judge.BATCH]
            want = {c["id"] for c in batch}
            prompt = template.replace("{candidates}", render(batch, with_dir))
            for attempt in range(3):
                try:
                    text, stats = judge.call_claude(prompt)
                    ans = judge.parse_answers(text, want)
                    judge.append_jsonl(judge.USAGE_FILE, {"rows": len(batch), **stats})
                    break
                except Exception as exc:
                    print(f"retry {attempt + 1}: {exc}", flush=True)
                    time.sleep(5)
            else:
                raise SystemExit("batch failed 3 times")
            for c in batch:
                a = ans[c["id"]]
                f.write(json.dumps({"id": c["id"], "forecaster_id": c["fid"], "ticker": c["tkr"],
                                    "stored_direction": c["stored"], **a,
                                    "type": type_of(a.get("reason"))}) + "\n")
            f.flush()
            if gap_s:
                time.sleep(gap_s)
            print(f"{i + len(batch)}/{len(cands)} {round(time.time() - t0)} s", flush=True)


def caught_w(v):
    return (not v["valid"]) or (v.get("direction") and v["direction"] != v["stored_direction"])


def score(out_dir):
    labels = load_labels()
    verdicts = {json.loads(l)["id"]: json.loads(l) for l in open(Path(out_dir) / "verdicts.jsonl")}
    res = {}
    for half in ("tune", "holdout", "all"):
        g = defaultdict(list)
        for pid, v in verdicts.items():
            if pid in labels and (half == "all" or half_of(pid) == half):
                g[labels[pid][0]].append(v)
        n = lambda xs, f: (sum(1 for x in xs if f(x)), len(xs))
        kept = [(lab, v) for lab, vs in g.items() for v in vs if v["valid"] and not caught_w(v)]
        res[half] = {
            "P_kept": n(g["P"], lambda v: v["valid"] and v.get("direction") in (None, v["stored_direction"])),
            "O_rejected": n(g["O"], lambda v: not v["valid"]),
            "S_rejected": n(g["S"], lambda v: not v["valid"]),
            "C_kept": n(g["C"], lambda v: v["valid"]),
            "B_rejected": n(g["B"], lambda v: not v["valid"]),
            "W_caught": n(g["W"], caught_w),
            "kept_total": len(kept),
            "kept_by_label": dict(Counter(lab for lab, _ in kept)),
            "P_lost_reasons": dict(Counter(v["reason"] for v in g["P"] if not v["valid"])),
            "O_kept_reasons": dict(Counter(v["reason"] for v in g["O"] if v["valid"])),
        }
    usage = [json.loads(l) for l in open(judge.USAGE_FILE)] if judge.USAGE_FILE.exists() else []
    res["usage"] = {k: round(sum(u.get(k, 0) for u in usage), 4) for k in
                    ("rows", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "api_equiv_usd", "seconds")}
    res["usage"]["calls"] = len(usage)
    out = json.dumps(res, indent=1)
    (Path(out_dir) / "score.json").write_text(out)
    print(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--score-only" in a:
        score(a[0])
    else:
        half = a[a.index("--half") + 1] if "--half" in a else "all"
        old_n = int(a[a.index("--old") + 1]) if "--old" in a else 0
        gap = float(a[a.index("--gap") + 1]) if "--gap" in a else 0.0
        vf = a[a.index("--valid-from") + 1] if "--valid-from" in a else None
        run(a[0], a[1], "--stored-direction" in a, half, old_n, gap, vf)
        if vf:
            score(a[0])
        elif old_n:
            v = [json.loads(l) for l in open(Path(a[0]) / "verdicts.jsonl")]
            print(json.dumps({"judged": len(v), "valid": sum(x["valid"] for x in v),
                              "types": Counter(type_of(x["reason"]) for x in v).most_common(),
                              "reasons": Counter(x["reason"] for x in v).most_common()}))
        else:
            score(a[0])
