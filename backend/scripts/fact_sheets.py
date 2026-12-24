"""Fact sheets for stored statements (rule-replay method, no DB writes).

Instead of a verdict, a model fills one "fact sheet" per statement: who speaks,
what the claim is about, every doubt word and time expression exactly as said
and what each sits on. A separate program (no model) applies the rules to the
sheets, so a later rule change needs no new model run. Spec and prompt text:
the rule-replay METHOD.md and FACT_SHEET_GUIDE_v1.md (the guide is passed in
with --guide; only the part after its first "---" line is sent).

  python3 scripts/fact_sheets.py run ROWS.jsonl OUT.jsonl --guide GUIDE.md \
      [--keys KEYS.jsonl] [--model haiku] [--batch 10] [--context-chars N | --speech BLOCKS.jsonl]
  python3 scripts/fact_sheets.py check OUT.jsonl [--rows ROWS.jsonl] [same context option]

--context-chars sets the window around the quote (default: the judge's). --speech
is for the filter exam: rows carry exam_id and get the pinned block the label
readers saw, whole; the file's sha256 is printed so it can be checked against
the exam's pin.
  python3 scripts/fact_sheets.py context-check ROWS.jsonl [--fuzzy-context] [--context-chars N]

--fuzzy-context (run, check, context-check; off by default) places a quote that
is not word-exact in the stored text by its 4-word runs; each output line says
how its text was found (context_match: exact, fuzzy, fallback, none, speech).
context-check counts that per source without calling a model; read-only.
  python3 scripts/fact_sheets.py export-live ROWS.jsonl [--sources youtube,x]
  python3 scripts/fact_sheets.py prompts ROWS.jsonl KIT_DIR --guide GUIDE.md [--batch 10] \
      [--sample N --seed S] [same context option]
  python3 scripts/fact_sheets.py ingest KIT_DIR OUT.jsonl [--model NAME]

prompts writes the exact prompts `run` would send, without calling a model, so
another chat tool can fill the sheets by hand: KIT_DIR/SYSTEM.txt (the system
prompt run sends), KIT_DIR/inputs/batch_NNNN.txt (one user prompt per batch),
KIT_DIR/inputs/batch_NNNN.ids.json (n, exam_id, key per statement) and
KIT_DIR/MANIFEST.json (sha256 of every file, mode, guide hash). The inputs hold
stored transcript text: keep KIT_DIR private. ingest reads the answers saved as
KIT_DIR/answers/batch_NNNN.txt, applies the same parse and count check as run
(a missing or extra sheet rejects the whole batch) and writes OUT in run's
format, so check and the exam scorer read it unchanged. Batches without an
answer file are listed, not written, so ingest can be re-run as answers arrive.

export-live writes the YouTube and X calls that the site shows today (the same
visibility filters as the boards) as statement rows keyed "p#<prediction id>",
YouTube first; read-only.

ROWS: one statement per line with n, quote, stored_ticker, channel,
publish_date, and either key ("<video_id>#r<rev>#<idx>") or a KEYS file that
maps n -> key (only "n" and "key" are read from it). The text around the quote
comes from the stored transcript (read-only DB), cut the same way as for the
held-calls judge. OUT gets one line per statement plus OUT.usage.jsonl with
the tokens and API-equivalent cost of every call. Resumable by n.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import judge_held_calls as hj  # noqa: E402

SYSTEM = ("You describe statements about stocks exactly as worded. Follow the user's "
          "instructions and answer with the JSON they ask for, nothing else.")
WORD_FIELDS = ("spk_words",)                       # top-level exact-word fields
CLAIM_WORD_FIELDS = ("about_words", "verb")        # per-claim exact-word fields


def guide_text(path: str) -> str:
    raw = Path(path).read_text(encoding="utf-8")
    head, sep, body = raw.partition("\n---\n")
    return (body if sep else raw).strip()


def video_of(key: str) -> str:
    return (key or "").split("#", 1)[0]


def load_rows(rows_path: str, keys_path: str | None) -> list[dict]:
    rows = [json.loads(l) for l in open(rows_path, encoding="utf-8") if l.strip()]
    if keys_path:
        keys = {}
        for l in open(keys_path, encoding="utf-8"):
            if l.strip():
                k = json.loads(l)
                keys[k["n"]] = k["key"]           # nothing else is read from the key file
        for r in rows:
            r.setdefault("key", keys.get(r["n"], ""))
    return rows


def row_video(r: dict) -> str:
    return r.get("video_id") or ("" if (r.get("key") or "").startswith(("p#", "x#")) else video_of(r.get("key", "")))


CONTEXT_CHARS = hj.CONTEXT_CHARS     # whole window around the quote; --context-chars changes it


def cut_context(quote: str, text: str, width: int, fuzzy: bool = False) -> tuple[str, bool]:
    """Same cut as the held-calls judge (normalised text), with a chosen window.
    With fuzzy, a quote that is not word-exact in the text is placed by its
    4-word runs instead (see fuzzy_locate)."""
    ctx, how = locate_context(quote, text, width, fuzzy)
    return ctx, how in ("exact", "fuzzy")


def fuzzy_locate(q: str, t: str, k: int = 4) -> int:
    """Start of the quote in t when it is not word-exact there (older live calls
    were matched to timed captions, not to the stored text). Every k-word run of
    the quote that occurs in t votes for a start; the start with the most votes
    wins if at least 2 runs and a quarter of all runs agree on it. -1 if none."""
    qw = q.split()
    if len(qw) < k + 1:
        return -1
    offs, pos = [], 0
    for w in qw:
        offs.append(pos)
        pos += len(w) + 1
    pad = " " + t + " "
    votes = []
    for j in range(len(qw) - k + 1):
        run = " " + " ".join(qw[j:j + k]) + " "
        at = pad.find(run)
        hits = 0
        while at >= 0 and hits < 20:
            votes.append(at - offs[j])
            hits += 1
            at = pad.find(run, at + 1)
    if not votes:
        return -1
    votes.sort()
    slack = max(40, len(q) // 2)
    best, best_n, lo = -1, 0, 0
    for hi, v in enumerate(votes):
        while v - votes[lo] > slack:
            lo += 1
        if hi - lo + 1 > best_n:
            best_n, best = hi - lo + 1, votes[(lo + hi) // 2]
    need = max(2, (len(qw) - k + 1 + 3) // 4)
    return max(0, best) if best_n >= need else -1


def locate_context(quote: str, text: str, width: int, fuzzy: bool = False) -> tuple[str, str]:
    """(window, how): how is exact, fuzzy or none (then the window is the quote alone)."""
    from jobs.youtube_classifier import _norm_for_quote
    q = _norm_for_quote(quote)
    t = _norm_for_quote(text or "")
    how = "exact"
    i = t.find(q) if len(q.split()) >= 4 else -1
    if i < 0 and fuzzy and t:
        i, how = fuzzy_locate(q, t), "fuzzy"
    if i < 0:
        return quote, "none"
    half = max(0, (width - len(q)) // 2)
    return t[max(0, i - half):min(len(t), i + len(q) + half)], how


def load_speech(path: str) -> tuple[dict, str]:
    """exam_id -> the whole text block the exam's label readers saw, plus the file's sha256."""
    import hashlib
    raw = Path(path).read_bytes()
    speech = {}
    for ln in raw.decode("utf-8").splitlines():
        if ln.strip():
            b = json.loads(ln)
            speech[int(b["exam_id"])] = b["text"]
    return speech, hashlib.sha256(raw).hexdigest()


def add_context(rows: list[dict], texts: dict, width: int | None = None,
                speech: dict | None = None, fuzzy: bool = False) -> None:
    width = width or CONTEXT_CHARS
    for r in rows:
        if speech is not None:
            # Exam mode: the pinned block, whole and uncut, so sheets and labels see the same text.
            r["context"], r["context_found"], r["context_whole"] = speech[int(r["exam_id"])], True, True
            r["context_match"] = "speech"
            continue
        ctx, how = locate_context(r.get("quote") or "", texts.get(row_video(r), ""), width, fuzzy)
        if how == "none" and r.get("context_fallback"):
            ctx, how = r["context_fallback"], "fallback"
        r["context"], r["context_found"], r["context_match"] = ctx, how in ("exact", "fuzzy"), how


LIVE_SQL = """
SELECT p.id, p.source_type, p.ticker, p.direction, p.exact_quote, p.quote_context, p.context,
       p.source_verbatim_quote,
       COALESCE(p.transcript_video_id,
                CASE WHEN p.source_platform_id LIKE 'yt\\_%' THEN SUBSTRING(p.source_platform_id FROM 4 FOR 11) END),
       p.tweet_id, p.prediction_date, f.name
FROM predictions p JOIN forecasters f ON f.id = p.forecaster_id
WHERE (p.source_type = 'youtube' OR p.source_type IN ('x', 'twitter') OR p.verified_by = 'x_scraper')
  AND {visible} {hedged}
ORDER BY (p.source_type = 'youtube') DESC, p.id
"""


def live_quote(verbatim: str | None, exact: str | None) -> str:
    """The quote the site shows for a call: source_verbatim_quote, else exact_quote."""
    v = (verbatim or "").strip()
    return v if v else (exact or "")


def cmd_export_live(args) -> int:
    from sqlalchemy import text as sql_text
    from services.prediction_visibility import yt_visible_filter
    from routers._prediction_filters import hedged_filter_sql
    want = set(args.sources.split(","))
    engine = hj.rsr._engine()
    db = hj.rsr._session(engine)
    rows = db.execute(sql_text(LIVE_SQL.format(visible=yt_visible_filter("p"),
                                               hedged=hedged_filter_sql("p")))).fetchall()
    db.rollback()
    n = 0
    with open(args.rows, "w", encoding="utf-8") as f:
        for (pid, st, tk, dr, quote, qctx, ctx, svq, vid, tweet, pdate, name) in rows:
            src = "youtube" if st == "youtube" else "x"
            if src not in want:
                continue
            n += 1
            f.write(json.dumps({
                "n": n, "key": f"p#{pid}", "source": src, "channel": name or "",
                "publish_date": pdate.strftime("%Y-%m-%d") if pdate else "",
                "stored_ticker": tk, "stored_direction": dr,
                # The site shows source_verbatim_quote first (the words matched to the
                # transcript); exact_quote can be a generated label ("Name: Bullish on X").
                "quote": live_quote(svq, quote), "exact_quote": quote or "",
                "verbatim_quote": svq or "",
                "video_id": (vid or "") if src == "youtube" else "",
                "context_fallback": qctx or ctx or "", "tweet_id": str(tweet or "")}) + "\n")
    print(json.dumps({"rows": n, "youtube": sum(1 for r in rows if r[1] == "youtube"),
                      "x": sum(1 for r in rows if r[1] != "youtube")}))
    return 0


def ctx_for_prompt(r: dict) -> str:
    c = r.get("context") or ""
    return c if r.get("context_whole") else c[:CONTEXT_CHARS]


def render(batch: list[dict]) -> str:
    parts = []
    for r in batch:
        parts.append(
            f"### Statement n={r['n']}\nChannel: {r.get('channel') or ''}\n"
            f"Publish date: {r.get('publish_date') or 'unknown'}\n"
            f"Stored ticker: {r.get('stored_ticker') or r.get('ticker') or ''}\n"
            f"Quote: {r.get('quote') or ''}\n"
            f"Text around it: {ctx_for_prompt(r)}\n")
    return "\n".join(parts)


def build_prompt(guide: str, batch: list[dict]) -> str:
    return (guide + "\n\n---\n\nThere are " + str(len(batch)) + " statements below. Return ONE JSON "
            "array with one object per statement, in the same order, each object the sheet above "
            "plus \"n\" (the statement's number). No text outside the array.\n\n" + render(batch))


def parse_sheets(text: str) -> dict:
    """{n: sheet} from the model's answer (tolerates a code fence or prose)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("["), t.rfind("]")
    if a < 0 or b < a:
        return {}
    try:
        arr = json.loads(t[a:b + 1])
    except json.JSONDecodeError:
        return {}
    out = {}
    for s in arr if isinstance(arr, list) else []:
        if isinstance(s, dict) and "n" in s:
            try:
                out[int(s["n"])] = s
            except (TypeError, ValueError):
                continue
    return out


def exact_word_fields(sheet: dict) -> list[str]:
    """Every exact-word string on a sheet (empty ones left out)."""
    vals = [sheet.get(f) for f in WORD_FIELDS]
    for c in sheet.get("claims") or []:
        if not isinstance(c, dict):
            continue
        vals += [c.get(f) for f in CLAIM_WORD_FIELDS]
        vals += [e.get("w") for e in (c.get("cert") or []) + (c.get("tg") or []) + (c.get("tm") or [])
                 if isinstance(e, dict)]
        cond = c.get("cond")
        if isinstance(cond, dict):
            vals.append(cond.get("w"))
    return [v for v in vals if isinstance(v, str) and v.strip()]


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def word_found(w: str, hay: str) -> bool:
    """Exact-word check; "..." in a field stands for skipped words, so each
    piece must be found, in order."""
    pos = 0
    for piece in [p for p in re.split(r"\.\.\.|…", w) if _squash(p)]:
        i = hay.find(_squash(piece), pos)
        if i < 0:
            return False
        pos = i + len(_squash(piece))
    return True


def context_args(args, rows: list[dict]) -> tuple[int, dict | None]:
    global CONTEXT_CHARS
    CONTEXT_CHARS = getattr(args, "context_chars", 0) or hj.CONTEXT_CHARS
    speech = None
    if getattr(args, "speech", None):
        speech, sha = load_speech(args.speech)
        lacking = [r["n"] for r in rows if r.get("exam_id") is None or int(r["exam_id"]) not in speech]
        if lacking:
            raise SystemExit(f"--speech: {len(lacking)} rows have no exam_id in {args.speech} (first: {lacking[:5]})")
        print(json.dumps({"speech_file": args.speech, "sha256": sha, "blocks": len(speech)}), flush=True)
    return CONTEXT_CHARS, speech


def cmd_run(args) -> int:
    hj.MODEL = args.model
    rows = load_rows(args.rows, args.keys)
    width, speech = context_args(args, rows)
    out = Path(args.out)
    done = set()
    if out.exists():
        done = {json.loads(l)["n"] for l in open(out, encoding="utf-8") if l.strip()}
    todo = [r for r in rows if r["n"] not in done]
    vids = [] if speech is not None else sorted({row_video(r) for r in todo} - {""})
    texts = {}
    if vids:
        engine = hj.rsr._engine()
        db = hj.rsr._session(engine)
        texts = hj.rsr.fetch_texts(db, vids)
        db.rollback()
    fuzzy = bool(getattr(args, "fuzzy_context", False))
    add_context(todo, texts, width, speech, fuzzy)
    mode = "speech" if speech is not None else f"window{width}" + ("_fuzzy" if fuzzy else "")
    guide = guide_text(args.guide)
    usage_path = Path(str(out) + ".usage.jsonl")
    for i in range(0, len(todo), args.batch):
        batch = todo[i:i + args.batch]
        try:
            text, stats = hj.call_model(build_prompt(guide, batch).replace("\x00", ""))
            err = ""
        except Exception as e:  # noqa: BLE001 - one bad batch must not stop the run
            text, stats, err = "", {}, str(e)[:200]
        sheets = parse_sheets(text)
        want = {int(r["n"]) for r in batch}
        if sheets and set(sheets) != want:
            # A missing or extra sheet could shift onto a neighbour's row: reject the call.
            err = err or f"sheet_count_mismatch: got {sorted(sheets)} want {sorted(want)}"[:200]
            sheets = {}
        with open(out, "a", encoding="utf-8") as f:
            for r in batch:
                s = sheets.get(int(r["n"]))
                f.write(json.dumps({"n": r["n"], "key": r.get("key", ""), "model": args.model,
                                    "context": mode,
                                    "context_found": r["context_found"],
                                    "context_match": r.get("context_match", ""), "parse_ok": s is not None,
                                    "error": err if s is None else "", "sheet": s}) + "\n")
        with open(usage_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"rows": len(batch), "model": args.model, "context": mode,
                                "error": err, **stats}) + "\n")
        print(f"{min(i + args.batch, len(todo))}/{len(todo)} parsed {len(sheets)}/{len(batch)}", flush=True)
    return 0


def cmd_check(args) -> int:
    """G1 form check and cost per 1,000 statements."""
    recs = [json.loads(l) for l in open(args.out, encoding="utf-8") if l.strip()]
    ctx = {}
    if args.rows:
        rows = load_rows(args.rows, args.keys)
        width, speech = context_args(args, rows)
        vids = [] if speech is not None else sorted({row_video(r) for r in rows} - {""})
        texts = {}
        if vids:
            engine = hj.rsr._engine()
            db = hj.rsr._session(engine)
            texts = hj.rsr.fetch_texts(db, vids)
            db.rollback()
        add_context(rows, texts, width, speech, bool(getattr(args, "fuzzy_context", False)))
        ctx = {r["n"]: _squash((r.get("quote") or "") + " " + (r.get("context") or "")) for r in rows}
    words = found = 0
    misses = []
    for r in recs:
        for w in exact_word_fields(r.get("sheet") or {}):
            words += 1
            if r["n"] in ctx and word_found(w, ctx[r["n"]]):
                found += 1
            elif r["n"] in ctx:
                misses.append({"n": r["n"], "w": w})
    up = Path(args.out + ".usage.jsonl")
    use = [json.loads(l) for l in open(up, encoding="utf-8") if l.strip()] if up.exists() else []
    n = max(1, sum(u.get("rows", 0) for u in use))
    tot = {k: sum(u.get(k, 0) or 0 for u in use) for k in
           ("input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens", "api_equiv_usd")}
    print(json.dumps({
        "statements": len(recs), "parsed": sum(1 for r in recs if r["parse_ok"]),
        "context_found": sum(1 for r in recs if r.get("context_found")),
        "exact_word_fields": words, "exact_words_found": found if ctx else None,
        "exact_words_found_share": round(found / words, 4) if ctx and words else None,
        "exact_word_misses": misses[:40],
        "per_statement": {k: round(v / n, 1) for k, v in tot.items() if k != "api_equiv_usd"},
        "api_equiv_usd_per_1000": round(tot["api_equiv_usd"] / n * 1000, 3),
        "calls": len(use), "call_errors": sum(1 for u in use if u.get("error")),
    }, indent=1))
    return 0


def cmd_context_check(args) -> int:
    """How each row's text would be found (no model call): exact, fuzzy, stored fallback or none."""
    from collections import Counter
    rows = load_rows(args.rows, args.keys)
    width, _ = context_args(args, rows)
    vids = sorted({row_video(r) for r in rows} - {""})
    texts = {}
    if vids:
        engine = hj.rsr._engine()
        db = hj.rsr._session(engine)
        texts = hj.rsr.fetch_texts(db, vids)
        db.rollback()
    add_context(rows, texts, width, None, args.fuzzy_context)
    out = {}
    for src in sorted({r.get("source", "youtube" if row_video(r) else "x") for r in rows}):
        rs = [r for r in rows if r.get("source", "youtube" if row_video(r) else "x") == src]
        lens = sorted(len(r["context"] or "") for r in rs if r["context_match"] == "fallback")
        out[src] = {
            "rows": len(rs),
            "with_stored_text": sum(1 for r in rs if texts.get(row_video(r))),
            "match": dict(Counter(r["context_match"] for r in rs)),
            "fallback_chars_p10_p50_p90": [lens[int(len(lens) * q)] for q in (0.1, 0.5, 0.9)] if lens else None,
        }
    print(json.dumps({"window": width, "fuzzy": args.fuzzy_context, **out}, indent=1))
    return 0


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd_prompts(args) -> int:
    """Write run's prompts to files (no model call)."""
    rows = load_rows(args.rows, args.keys)
    if args.sample:
        rows = sorted(random.Random(args.seed).sample(rows, min(args.sample, len(rows))),
                      key=lambda r: int(r["n"]))
    width, speech = context_args(args, rows)
    vids = [] if speech is not None else sorted({row_video(r) for r in rows} - {""})
    texts = {}
    if vids:
        engine = hj.rsr._engine()
        db = hj.rsr._session(engine)
        texts = hj.rsr.fetch_texts(db, vids)
        db.rollback()
    fuzzy = bool(getattr(args, "fuzzy_context", False))
    add_context(rows, texts, width, speech, fuzzy)
    mode = "speech" if speech is not None else f"window{width}" + ("_fuzzy" if fuzzy else "")
    guide = guide_text(args.guide)
    kit = Path(args.kit)
    inp = kit / "inputs"
    inp.mkdir(parents=True, exist_ok=True)
    (kit / "answers").mkdir(exist_ok=True)
    (kit / "SYSTEM.txt").write_text(hj.SYSTEM_PROMPT + "\n", encoding="utf-8")
    files = {"SYSTEM.txt": _sha(kit / "SYSTEM.txt")}
    for b, i in enumerate(range(0, len(rows), args.batch), start=1):
        batch = rows[i:i + args.batch]
        name = f"batch_{b:04d}"
        (inp / f"{name}.txt").write_text(build_prompt(guide, batch).replace("\x00", ""), encoding="utf-8")
        (inp / f"{name}.ids.json").write_text(json.dumps(
            [{"n": r["n"], "exam_id": r.get("exam_id"), "key": r.get("key", "")} for r in batch]), encoding="utf-8")
        files[f"inputs/{name}.txt"] = _sha(inp / f"{name}.txt")
    manifest = {"rows": len(rows), "batches": len(files) - 1, "batch_size": args.batch, "context": mode,
                "context_found": sum(1 for r in rows if r.get("context_found")),
                "guide_sha256": _sha(Path(args.guide)), "sample": args.sample or None,
                "seed": args.seed if args.sample else None, "files": files}
    (kit / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k != "files"}))
    return 0


def cmd_ingest(args) -> int:
    """Answers saved by hand -> run's output format, same parse and count check."""
    kit = Path(args.kit)
    out = Path(args.out)
    done = set()
    if out.exists():
        done = {json.loads(l)["n"] for l in open(out, encoding="utf-8") if l.strip()}
    mode = json.loads((kit / "MANIFEST.json").read_text(encoding="utf-8")).get("context", "")
    written = rejected = 0
    waiting = []
    for idf in sorted((kit / "inputs").glob("batch_*.ids.json")):
        name = idf.name[:-len(".ids.json")]
        ids = json.loads(idf.read_text(encoding="utf-8"))
        if all(r["n"] in done for r in ids):
            continue
        ans = kit / "answers" / f"{name}.txt"
        if not ans.exists():
            waiting.append(name)
            continue
        sheets = parse_sheets(ans.read_text(encoding="utf-8"))
        want = {int(r["n"]) for r in ids}
        err = ""
        if not sheets:
            err = "no_json_array"
        elif set(sheets) != want:
            err = f"sheet_count_mismatch: got {sorted(sheets)} want {sorted(want)}"[:200]
            sheets = {}
        rejected += bool(err)
        with open(out, "a", encoding="utf-8") as f:
            for r in ids:
                s = sheets.get(int(r["n"]))
                written += 1
                f.write(json.dumps({"n": r["n"], "key": r.get("key", ""), "exam_id": r.get("exam_id"),
                                    "model": args.model, "context": mode, "parse_ok": s is not None,
                                    "error": err if s is None else "", "sheet": s}) + "\n")
    print(json.dumps({"lines_written": written, "batches_rejected": rejected,
                      "batches_waiting": len(waiting), "first_waiting": waiting[:5]}))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("rows")
    r.add_argument("out")
    r.add_argument("--guide", required=True)
    r.add_argument("--keys")
    r.add_argument("--model", default="haiku")
    r.add_argument("--batch", type=int, default=10)
    c = sub.add_parser("check")
    c.add_argument("out")
    c.add_argument("--rows")
    c.add_argument("--keys")
    k = sub.add_parser("context-check")
    k.add_argument("rows")
    k.add_argument("--keys")
    for p_ in (r, c, k):
        p_.add_argument("--fuzzy-context", action="store_true",
                        help="place quotes that are not word-exact in the stored text by their 4-word runs")
    for p_ in (r, c, k):
        p_.add_argument("--context-chars", type=int, default=0,
                        help=f"whole window around the quote (default {hj.CONTEXT_CHARS})")
        p_.add_argument("--speech", help="exam mode: JSONL of {exam_id, text}; each row's exam_id "
                        "block is sent whole instead of a window")
    pr = sub.add_parser("prompts")
    pr.add_argument("rows")
    pr.add_argument("kit")
    pr.add_argument("--guide", required=True)
    pr.add_argument("--keys")
    pr.add_argument("--batch", type=int, default=10)
    pr.add_argument("--sample", type=int, default=0, help="draw this many rows at random (with --seed)")
    pr.add_argument("--seed", type=int, default=0)
    pr.add_argument("--fuzzy-context", action="store_true")
    pr.add_argument("--context-chars", type=int, default=0)
    pr.add_argument("--speech")
    ig = sub.add_parser("ingest")
    ig.add_argument("kit")
    ig.add_argument("out")
    ig.add_argument("--model", default="duet")
    e = sub.add_parser("export-live")
    e.add_argument("rows")
    e.add_argument("--sources", default="youtube,x")
    args = ap.parse_args(argv)
    return {"run": cmd_run, "check": cmd_check, "export-live": cmd_export_live,
            "context-check": cmd_context_check, "prompts": cmd_prompts,
            "ingest": cmd_ingest}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
