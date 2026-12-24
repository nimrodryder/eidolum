#!/usr/bin/env python3
"""Fixed exam for the forecast filters (judge prompts, models, reader prompt).

Every change to a filter's instructions or model has to take the same exam
before it is used: a frozen set of hand-labelled statements, a frozen copy of
the text the filter sees, and a pass rule written before the run. See README.md
in this folder.

Nothing here writes to the database. `snapshot` and `draw` read it in a
read-only session; everything else works from files.

  # once, on the PC (read-only DB): freeze the text the filters see
  python3 -m scripts.prediction_judge.exam.exam snapshot SNAP_DIR [--held 'HOLD/holding_00*.jsonl']
  # once: draw new sealed rows (never tuned on), to be labelled blind
  python3 -m scripts.prediction_judge.exam.exam draw SNAP_DIR --old 120 --x 50 --held-n 80 \
      --held 'HOLD/holding_00*.jsonl' --seed 20261223
  # every candidate filter: run it, then score it (against the approved one)
  python3 -m scripts.prediction_judge.exam.exam run SNAP_DIR pipelines/NAME.json RUN_DIR
  python3 -m scripts.prediction_judge.exam.exam score RUN_DIR [--baseline BASE_RUN_DIR] [--record]
  # what CI checks: every guarded filter has a passing exam record
  python3 -m scripts.prediction_judge.exam.exam fingerprint
  # misses for the open sections only (sealed rows are never listed)
  python3 -m scripts.prediction_judge.exam.exam misses RUN_DIR --section tune
  # the reader prompt on the exam's frozen transcripts (env picks prompt/model)
  python3 -m scripts.prediction_judge.exam.exam reader SNAP_DIR RUN_DIR [--videos 120]
  # blind sheet for a person: N sealed rows, no labels
  python3 -m scripts.prediction_judge.exam.exam blind SNAP_DIR OUT.json --n 20 --seed 20261224

Run from backend/. The snapshot folder holds third-party text (quotes and
transcript windows); it stays on the PC and is never committed. The repo keeps
only ids, labels and a hash per row (snapshot_manifest.json), so a changed or
missing row is caught.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2]
sys.path.insert(0, str(BACKEND))

EXAM_SET = HERE / "exam_set.csv"
BARS = HERE / "bars.json"
RESULTS_LOG = HERE / "results_log.jsonl"
RELABELLED = HERE / "relabelled_after_filter.csv"
MANIFEST = HERE / "snapshot_manifest.json"
# Speech text the relabel readers saw (7299e1b), written on the PC; only the
# hashes live here. `run --speech` refuses any other file.
SPEECH_PINS = {
    "speech_v3.jsonl": "7b1465c90171b6d80001c9cd8ec93bf300afa689e216ea34a6b693fcc3f24682",
    "x_sample250_rows.jsonl": "258de85dcacaaf02bcaa205859aa60cce1ee239d2acef106bfb51de6a3379079",
}
SPEECH_NOTE = ("Each text below is only part of the video or the whole post. A time, an \"if\" or a "
               "speaker that is not in it counts as not said. Where the speech and the extracted "
               "quote differ, the speech wins.")
EXAM_REV = 1

# Labels. P real forecast, C conditional forecast ("if X then Y", explicit),
# S soft-worded call ("could", "maybe", "wouldn't be surprised"): NOT a
# forecast (Nimrod's rule 2026-06-17, confirmed 2026-12-22), O opinion,
# B business / not about the share price, R someone else's call relayed,
# W real call stored in the opposite direction.
# FV fair value stated against today's price with no claim the price gets
# there: its own group, not a forecast (Nimrod's rule 2026-12-22, restated 2026-12-23).
# "probably"/"likely" are soft (S); "I think"/"I expect" are firm; a call needs a
# number or a time (his rules 2026-12-23). Rows changed by these rules: relabelled_by_rule.csv.
# Label rev def_v1.16 (label_guide_v3.md, owner's definition v1.16 + word list v11) adds groups
# that are kept apart with a label and never scored as regular forecasts: ND target with no
# date, SP "said probably", SM direction "sometime" in a period, LIM floor/ceiling, CMP
# comparison, SCN scenarios, HU held undecided. P is a dated firm call; C keeps its own line.
REAL = {"P", "C"}
KEPT_APART = {"ND", "SP", "SM", "LIM", "CMP", "SCN", "HU", "FV"}
NOT_REAL = {"S", "O", "B", "R"} | KEPT_APART
ALL_LABELS = REAL | NOT_REAL | {"W"}

# Sections. tune: the filter was tuned on these rows (open, never a gate).
# holdout: used to choose between variants, once per variant (a gate, with
# that caveat). sealed: no filter was tuned or chosen on them; only totals
# are ever printed (a gate).
SECTIONS = ("tune", "holdout", "sealed")
GATE_SECTIONS = ("holdout", "sealed")
HELD_ID_BASE = 900_000_000      # exam ids for held calls that have no prediction id


# ── exam set ───────────────────────────────────────────────────────────────
def load_exam_set(path: Path = EXAM_SET) -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["exam_id"] = int(r["exam_id"])
            r["label"] = (r.get("label") or "").strip().upper()
            rows.append(r)
    return rows


def is_manual(r: dict) -> bool:
    """A passage found by a hand read that no reader or DB row holds: ref is
    manual:VIDEO#N. Its text lives in SNAP/manual_rows.jsonl (outside the repo)."""
    return str(r["ref"]).startswith("manual:")


def is_held(r: dict) -> bool:
    """A held call (no prediction id): ref is video#rREV#idx."""
    return "#" in str(r["ref"]) and not is_manual(r)


def check_exam_set(rows: list[dict]) -> list[str]:
    """Problems that would make a count wrong (see eval-results-check item 9)."""
    errs = []
    ids = Counter(r["exam_id"] for r in rows)
    errs += [f"exam_id {i} appears {n} times" for i, n in ids.items() if n > 1]
    refs = Counter(r["ref"] for r in rows)
    errs += [f"ref {i} appears {n} times" for i, n in refs.items() if n > 1]
    for r in rows:
        if r["section"] not in SECTIONS:
            errs.append(f"{r['exam_id']}: section {r['section']!r}")
        if r["label"] and r["label"] not in ALL_LABELS:
            errs.append(f"{r['exam_id']}: label {r['label']!r}")
        if r["section"] != "sealed" and not r["label"]:
            errs.append(f"{r['exam_id']}: open row without a label")
    return errs


# ── statistics ─────────────────────────────────────────────────────────────
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p from the discordant counts."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def share(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "pct": round(100 * k / n, 1) if n else None,
            "ci95": [round(100 * lo, 1), round(100 * hi, 1)]}


# ── scoring ────────────────────────────────────────────────────────────────
def outcome(label: str, v: dict | None, stored: str | None) -> str:
    """What the filter did with one labelled row.

    let_in   the filter passed it with the stored direction
    flipped  it passed it with the other direction
    dropped  it rejected it
    missing  no verdict (counts against the filter)
    """
    if v is None:
        return "missing"
    if not v.get("valid"):
        return "dropped"
    d = v.get("direction")
    if d and stored and d != stored:
        return "flipped"
    return "let_in"


def correct(label: str, oc: str) -> bool:
    if label in REAL:
        return oc == "let_in"
    if label == "W":
        return oc in ("dropped", "flipped")
    return oc == "dropped"


def score_rows(rows: list[dict], verdicts: dict[int, dict]) -> dict:
    """rows: exam rows with label + stored_direction; verdicts by exam_id."""
    by_label = defaultdict(Counter)
    passed = real_kept = n_real = 0
    passed_real = 0
    missing = 0
    reasons = defaultdict(Counter)
    for r in rows:
        lab = r["label"]
        if not lab:
            continue
        v = verdicts.get(r["exam_id"])
        oc = outcome(lab, v, r.get("stored_direction"))
        by_label[lab][oc] += 1
        missing += oc == "missing"
        if v is not None and not v.get("valid"):
            reasons[lab][v.get("reason") or "other"] += 1
        if oc in ("let_in", "flipped"):
            passed += 1
            if (lab in REAL and oc == "let_in") or (lab == "W" and oc == "flipped"):
                passed_real += 1
        if lab in REAL:
            n_real += 1
            real_kept += oc == "let_in"
    n_not = sum(sum(c.values()) for lab, c in by_label.items() if lab in NOT_REAL)
    not_dropped = sum(c["dropped"] for lab, c in by_label.items() if lab in NOT_REAL)
    return {
        "rows": sum(sum(c.values()) for c in by_label.values()),
        "missing": missing,
        "kept_that_is_real": share(passed_real, passed),
        "real_that_is_kept": share(real_kept, n_real),
        "not_real_dropped": share(not_dropped, n_not),
        "by_label": {k: dict(v) for k, v in sorted(by_label.items())},
        "drop_reasons": {k: dict(v.most_common(6)) for k, v in sorted(reasons.items())},
    }


def paired(rows: list[dict], cand: dict[int, dict], base: dict[int, dict]) -> dict:
    """Row-by-row against the approved filter on the same rows."""
    lost = won = noise_added = noise_removed = 0
    for r in rows:
        lab = r["label"]
        if not lab:
            continue
        a = correct(lab, outcome(lab, cand.get(r["exam_id"]), r.get("stored_direction")))
        b = correct(lab, outcome(lab, base.get(r["exam_id"]), r.get("stored_direction")))
        if lab in REAL:
            lost += b and not a
            won += a and not b
        else:
            noise_added += b and not a
            noise_removed += a and not b
    return {"real_lost": lost, "real_won": won,
            "real_p": round(mcnemar_exact(lost, won), 4),
            "wrong_let_in_added": noise_added, "wrong_let_in_removed": noise_removed,
            "noise_p": round(mcnemar_exact(noise_added, noise_removed), 4)}


def gate(report: dict, bars: dict) -> dict:
    """Apply the written pass rule to a scored run. Returns verdict + reasons."""
    fails, notes = [], []
    g = report["sections"]["gate"]
    if g["missing"] > bars.get("max_missing", 0):
        fails.append(f"{g['missing']} rows without a verdict")
    for key, bar_key in (("kept_that_is_real", "floor_kept_that_is_real"),
                         ("real_that_is_kept", "floor_real_that_is_kept")):
        floor = bars.get(bar_key)
        if floor is None:
            notes.append(f"no floor set for {key} (Nimrod sets it)")
        elif (g[key]["pct"] or 0) < floor:
            fails.append(f"{key} {g[key]['pct']}% is under the floor {floor}%")
    p = report.get("paired_gate")
    if p is None:
        notes.append("no baseline run given: only floors checked")
    else:
        n_real = g["real_that_is_kept"]["n"]
        n_not = g["not_real_dropped"]["n"]
        allow_real = max(bars.get("min_allowed", 2), math.ceil(bars["max_net_loss_share"] * n_real))
        allow_noise = max(bars.get("min_allowed", 2), math.ceil(bars["max_net_loss_share"] * n_not))
        net_lost = p["real_lost"] - p["real_won"]
        net_noise = p["wrong_let_in_added"] - p["wrong_let_in_removed"]
        if net_lost > allow_real:
            fails.append(f"loses {net_lost} more real forecasts than the approved filter (allowed {allow_real})")
        if net_noise > allow_noise:
            fails.append(f"lets in {net_noise} more non-forecasts than the approved filter (allowed {allow_noise})")
    return {"verdict": "fail" if fails else "pass", "fails": fails, "notes": notes,
            "bars": bars, "bars_status": bars.get("status")}


# ── fingerprints (what CI guards) ──────────────────────────────────────────
def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def guarded_filters() -> dict[str, dict]:
    """Every filter instruction text that decides what counts as a forecast,
    with the model its code uses by default. Model names set by env on the PC
    are recorded by `run` (see README: model changes)."""
    pj = BACKEND / "scripts" / "prediction_judge"
    out = {}
    files = {
        "live_judge": (pj / "judge_v2_guideline.md", "PREDICTION_JUDGE_MODEL", "haiku"),
        "judge_v3": (pj / "tuning" / "judge_v3_guideline.md", "HELD_JUDGE_MODEL", "haiku"),
        "judge_v3_2": (pj / "tuning" / "judge_v3_2_guideline.md", None, None),
        "verify_v3": (pj / "tuning" / "verify_v3.md", "HELD_JUDGE_MODEL", None),
    }
    for name, (path, _env, model) in files.items():
        if path.exists():
            out[name] = {"sha": _sha(path.read_text(encoding="utf-8")), "model_default": model,
                         "source": str(path.relative_to(BACKEND))}
    try:
        from scripts import read_stored_transcripts as rsr
        keep = rsr.PROMPT_VERSION
        for version in ("labelled", "live"):
            rsr.PROMPT_VERSION = version
            text = rsr.build_prompt({"EXAMVIDEO01": "exam fingerprint text"})
            out[f"reader_{version}"] = {"sha": _sha(text), "model_default": "sonnet",
                                        "source": "scripts/read_stored_transcripts.py build_prompt"}
        rsr.PROMPT_VERSION = keep
    except Exception as exc:  # reader not importable: say so, never pass silently
        out["reader_labelled"] = {"sha": f"error:{type(exc).__name__}", "model_default": None,
                                  "source": "scripts/read_stored_transcripts.py"}
    return out


def read_results_log(path: Path = RESULTS_LOG) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def unexamined(filters: dict[str, dict] | None = None, log: list[dict] | None = None) -> list[str]:
    """Guarded filters whose current text has no passing (or grandfathered) record."""
    filters = guarded_filters() if filters is None else filters
    log = read_results_log() if log is None else log
    ok = set()
    for rec in log:
        if rec.get("verdict") in ("pass", "grandfathered"):
            for name, sha in (rec.get("fingerprints") or {}).items():
                ok.add((name, sha))
    return sorted(f"{name} ({f['sha']}, {f['source']})" for name, f in filters.items()
                  if (name, f["sha"]) not in ok)


# ── snapshot (read-only DB; text stays outside the repo) ───────────────────
def row_hash(r: dict) -> str:
    keep = {k: r.get(k) for k in ("exam_id", "ref", "source", "ticker", "stored_direction", "quote", "context")}
    return _sha(json.dumps(keep, sort_keys=True, ensure_ascii=False))


def load_snapshot(snap_dir: Path) -> dict[int, dict]:
    p = Path(snap_dir) / "rows.jsonl"
    rows = {}
    for ln in open(p, encoding="utf-8"):
        if ln.strip():
            r = json.loads(ln)
            rows[int(r["exam_id"])] = r
    return rows


def _file_sha(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_speech(snap_dir: Path, snap: dict[int, dict]) -> dict[int, str]:
    """Add the 250 X rows and return exam_id -> speech block; both files must match their pins."""
    snap_dir = Path(snap_dir)
    for name, pin in SPEECH_PINS.items():
        got = _file_sha(snap_dir / name)
        if got != pin:
            raise SystemExit(f"{name}: sha256 {got} is not the pinned {pin}")
    for ln in open(snap_dir / "x_sample250_rows.jsonl", encoding="utf-8"):
        if ln.strip():
            r = json.loads(ln)
            snap.setdefault(int(r["exam_id"]), r)
    speech = {}
    for ln in open(snap_dir / "speech_v3.jsonl", encoding="utf-8"):
        if ln.strip():
            r = json.loads(ln)
            speech[int(r["exam_id"])] = r["text"]
    return speech


def check_snapshot(snap: dict[int, dict], manifest: dict[str, str]) -> list[str]:
    errs = []
    for eid, h in manifest.items():
        r = snap.get(int(eid))
        if r is None:
            errs.append(f"{eid}: missing from snapshot")
        elif row_hash(r) != h:
            errs.append(f"{eid}: text changed since the exam was frozen")
    return errs


def _db_rows(ids: list[int]) -> list[dict]:
    from scripts.prediction_judge import judge
    conn, cur_cls = judge.db_connect()
    conn.set_session(readonly=True)
    try:
        with conn.cursor(cursor_factory=cur_cls) as cur:
            cur.execute("""SELECT p.id, p.forecaster_id, p.ticker, p.direction, p.source_type,
                                  p.source_verbatim_quote, p.exact_quote, p.context, p.quote_context,
                                  p.transcript_video_id
                           FROM predictions p WHERE p.id = ANY(%s) ORDER BY p.id""", (ids,))
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.rollback()
        conn.close()
    out = []
    for r in rows:
        c = judge.candidate_from_row(r)
        out.append({"exam_id": int(r["id"]), "ref": str(r["id"]), "source": r["source_type"],
                    "ticker": r["ticker"], "stored_direction": (r["direction"] or "").lower() or None,
                    "quote": c["quote"], "context": c["context"][:judge.CONTEXT_CHARS],
                    "channel": str(r["forecaster_id"]), "video_id": r.get("transcript_video_id")})
    return out


def _held_rows(patterns: list[str]) -> list[dict]:
    """Every insert candidate in the holding files, with the transcript window
    the held-call judge sees (judge_held_calls.context_for)."""
    from scripts import judge_held_calls as jh
    from scripts import read_stored_transcripts as rsr
    rows = jh.load_rows(patterns)
    cands = jh.candidates(rows, None, set())
    chan = {r["video_id"]: r.get("channel_name") or r["video_id"] for r in rows}
    return [dict(c, channel=chan.get(c["video_id"])) for c in cands], rsr


def _held_context(cands: list[dict], rsr) -> None:
    from scripts import judge_held_calls as jh
    db = rsr._session(rsr._engine())
    try:
        vids = sorted({c["video_id"] for c in cands})
        texts = {}
        for i in range(0, len(vids), 40):
            texts.update(rsr.fetch_texts(db, vids[i:i + 40]))
    finally:
        db.rollback()
    for c in cands:
        c["context"], c["quote_found"] = jh.context_for(c["quote"], texts.get(c["video_id"]) or "")


def cmd_snapshot(a) -> int:
    snap_dir = Path(a.snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)
    exam = load_exam_set()
    errs = check_exam_set(exam)
    if errs:
        raise SystemExit("exam_set.csv problems:\n" + "\n".join(errs[:20]))
    db_ids = [int(r["ref"]) for r in exam if not is_held(r) and not is_manual(r)]
    out = _db_rows(db_ids)
    man_path = snap_dir / "manual_rows.jsonl"
    if man_path.exists():
        want = {r["exam_id"] for r in exam if is_manual(r)}
        out += [m for m in map(json.loads, filter(str.strip, open(man_path, encoding="utf-8")))
                if m["exam_id"] in want]
    held_refs = {r["ref"]: r["exam_id"] for r in exam if is_held(r)}
    if held_refs:
        if not a.held:
            raise SystemExit("exam has held calls: pass --held 'HOLD/holding_00*.jsonl'")
        cands, rsr = _held_rows(a.held)
        cands = [c for c in cands if c["key"] in held_refs]
        _held_context(cands, rsr)
        for c in cands:
            out.append({"exam_id": held_refs[c["key"]], "ref": c["key"], "source": "youtube",
                        "ticker": c["ticker"], "stored_direction": c["direction"] or None,
                        "quote": c["quote"], "context": c["context"], "channel": c["channel"],
                        "video_id": c["video_id"]})
    by_id = {r["exam_id"]: r for r in out}
    lost = [r["exam_id"] for r in exam if r["exam_id"] not in by_id]
    with open(snap_dir / "rows.jsonl", "w", encoding="utf-8") as f:
        for r in sorted(out, key=lambda x: x["exam_id"]):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if a.transcripts:   # stored transcripts of the exam's own videos (reader exam)
        from scripts import read_stored_transcripts as rsr
        vids = sorted({r["video_id"] for r in out if r.get("video_id") and r["source"] == "youtube"})
        db = rsr._session(rsr._engine())
        texts = {}
        try:
            for i in range(0, len(vids), 40):
                texts.update(rsr.fetch_texts(db, vids[i:i + 40]))
        finally:
            db.rollback()
        with open(snap_dir / "transcripts.jsonl", "w", encoding="utf-8") as f:
            for v in vids:
                if texts.get(v):
                    f.write(json.dumps({"video_id": v, "text": texts[v]}, ensure_ascii=False) + "\n")
        print(f"transcripts: {sum(1 for v in vids if texts.get(v))} of {len(vids)} videos")
    manifest = {str(r["exam_id"]): row_hash(r) for r in sorted(out, key=lambda x: x["exam_id"])}
    (snap_dir / "manifest.json").write_text(json.dumps(manifest, indent=0), encoding="utf-8")
    print(json.dumps({"rows": len(out), "not_found": lost[:50], "n_not_found": len(lost),
                      "manifest": str(snap_dir / "manifest.json"),
                      "note": "copy manifest.json to exam/snapshot_manifest.json to freeze it"}, indent=1))
    return 0


def _cap_per_channel(items: list[dict], n: int, cap_share: float, rng: random.Random) -> list[dict]:
    rng.shuffle(items)
    cap = max(1, int(n * cap_share))
    per, out = Counter(), []
    for it in items:
        if len(out) >= n:
            break
        if per[it["channel"]] >= cap:
            continue
        per[it["channel"]] += 1
        out.append(it)
    return out


def cmd_draw(a) -> int:
    """Draw new sealed rows from three pools, capped per channel, and write
    them unlabelled to the private folder for a blind label pass."""
    snap_dir = Path(a.snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)
    exam = load_exam_set()
    used_refs = {r["ref"] for r in exam}
    rng = random.Random(a.seed)
    from scripts.prediction_judge import judge
    conn, cur_cls = judge.db_connect()
    conn.set_session(readonly=True)
    try:
        with conn.cursor(cursor_factory=cur_cls) as cur:
            # Old YouTube calls (never judged before 2026-12-22) and recent X
            # calls, both as they stand now, hidden rows excluded.
            cur.execute("""SELECT id, forecaster_id FROM predictions
                           WHERE source_type = 'youtube' AND id <= %s
                             AND COALESCE(is_no_gradeable_claim, FALSE) = FALSE""", (a.old_max_id,))
            old = [{"ref": str(r["id"]), "channel": str(r["forecaster_id"]), "origin": "old_random"}
                   for r in cur.fetchall() if str(r["id"]) not in used_refs]
            cur.execute("""SELECT id, forecaster_id FROM predictions
                           WHERE source_type = 'x' AND prediction_date >= now() - interval '120 days'
                             AND COALESCE(is_no_gradeable_claim, FALSE) = FALSE""")
            xs = [{"ref": str(r["id"]), "channel": str(r["forecaster_id"]), "origin": "x_random"}
                  for r in cur.fetchall() if str(r["id"]) not in used_refs]
    finally:
        conn.rollback()
        conn.close()
    pick = _cap_per_channel(old, a.old, a.cap, rng) + _cap_per_channel(xs, a.x, a.cap, rng)
    held = []
    if a.held_n:
        cands, rsr = _held_rows(a.held)
        held = [{"ref": c["key"], "channel": c["channel"], "origin": "held_random"}
                for c in cands if c["key"] not in used_refs]
        held = _cap_per_channel(held, a.held_n, a.cap, rng)
    next_held = HELD_ID_BASE + 1 + sum(1 for r in exam if r["exam_id"] > HELD_ID_BASE)
    new_rows = []
    for it in pick:
        new_rows.append({"exam_id": int(it["ref"]), "ref": it["ref"], "section": "sealed",
                         "origin": it["origin"], "label": "", "labeller": "", "label_rev": ""})
    for it in held:
        new_rows.append({"exam_id": next_held, "ref": it["ref"], "section": "sealed",
                         "origin": "held_random", "label": "", "labeller": "", "label_rev": ""})
        next_held += 1
    rng.shuffle(new_rows)
    path = snap_dir / "sealed_draw.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(new_rows[0].keys()))
        w.writeheader()
        w.writerows(new_rows)
    print(json.dumps({"drawn": Counter(r["origin"] for r in new_rows), "pools":
                      {"old_random": len(old), "x_random": len(xs), "held_random": len(held)},
                      "seed": a.seed, "cap_per_channel": a.cap, "file": str(path),
                      "next": "append these rows to exam_set.csv, then run snapshot"}, indent=1, default=str))
    return 0


# ── run a pipeline on the frozen text ──────────────────────────────────────
def render(rows: list[dict], with_direction: bool, context_chars: int) -> str:
    """Same layout as judge.render_candidates / run_variant / judge_held_calls.

    Rows that carry `speech` (run --speech) get the readers' whole block, uncut:
    it already starts with the quote line, so the quote is not repeated."""
    parts = []
    if any(r.get("speech") is not None for r in rows):
        for r in rows:
            platform = "YouTube transcript" if r["source"] == "youtube" else "X post"
            extra = f"Stored direction: {r['stored_direction']}\n" if with_direction else ""
            parts.append(f"### Candidate id={r['exam_id']}\nTicker: {r['ticker']}\n{extra}"
                         f"Platform: {platform}\n{r['speech']}\n")
        return SPEECH_NOTE + "\n\nCANDIDATES:\n\n" + "\n".join(parts)
    for r in rows:
        platform = "YouTube transcript" if r["source"] == "youtube" else "X post"
        extra = f"Stored direction: {r['stored_direction']}\n" if with_direction else ""
        parts.append(f"### Candidate id={r['exam_id']}\nTicker: {r['ticker']}\n{extra}"
                     f"Platform: {platform}\nExtracted quote: {r['quote'] or '(none)'}\n"
                     f"Surrounding text: {(r['context'] or '')[:context_chars]}\n")
    return "CANDIDATES:\n\n" + "\n".join(parts)


def _caller(kind: str, model: str):
    """The same `claude -p` call the filter uses in production."""
    if kind == "judge":          # live prediction judge, run_variant
        from scripts.prediction_judge import judge
        judge.MODEL = model
        return judge.call_claude
    if kind == "held":           # judge_held_calls (lean)
        from scripts import judge_held_calls as jh
        jh.MODEL = model
        return jh.call_model
    raise SystemExit(f"unknown call kind {kind!r}")


def load_pipeline(path: Path) -> dict:
    p = json.loads(Path(path).read_text(encoding="utf-8"))
    for st in p["stages"]:
        st["prompt_path"] = str((BACKEND / st["prompt"]).resolve())
        st["sha"] = _sha(Path(st["prompt_path"]).read_text(encoding="utf-8"))
    return p


def run_stage(stage: dict, rows: list[dict], out: Path, call=None) -> dict[int, dict]:
    from scripts.prediction_judge import judge
    template = Path(stage["prompt_path"]).read_text(encoding="utf-8")
    if "{candidates}" not in template:
        raise SystemExit(f"{stage['prompt']} has no {{candidates}} slot")
    call = call or _caller(stage.get("call", "judge"), stage["model"])
    vpath = out / f"stage{stage['n']}_verdicts.jsonl"
    done = {}
    if vpath.exists():
        for ln in open(vpath, encoding="utf-8"):
            if ln.strip():
                v = json.loads(ln)
                done[v["exam_id"]] = v
    todo = [r for r in rows if r["exam_id"] not in done]
    batch_n = int(stage.get("batch", 10))
    t0 = time.time()
    with open(vpath, "a", encoding="utf-8") as f, open(out / "usage.jsonl", "a", encoding="utf-8") as uf:
        for i in range(0, len(todo), batch_n):
            batch = todo[i:i + batch_n]
            want = {r["exam_id"] for r in batch}
            prompt = template.replace("{candidates}", render(batch, stage.get("with_direction", True),
                                                             int(stage.get("context_chars", judge.CONTEXT_CHARS))))
            ans = None
            for attempt in range(3):
                try:
                    text, stats = call(prompt)
                    ans = judge.parse_answers(text, want)
                    uf.write(json.dumps({"stage": stage["n"], "rows": len(batch), **stats}) + "\n")
                    break
                except Exception as exc:
                    print(f"stage {stage['n']} retry {attempt + 1}: {exc}", flush=True)
                    time.sleep(5 * (attempt + 1))
            if ans is None:   # leave the rows unanswered: they count as missing
                continue
            for r in batch:
                v = {"exam_id": r["exam_id"], **ans[r["exam_id"]]}
                done[r["exam_id"]] = v
                f.write(json.dumps(v) + "\n")
            f.flush()
            print(f"stage {stage['n']}: {i + len(batch)}/{len(todo)} {round(time.time() - t0)} s", flush=True)
    return done


def combine(stages: list[dict[int, dict]], rows: list[dict]) -> dict[int, dict]:
    """A row is kept only if every stage that saw it kept it. Later stages see
    only what earlier ones kept in the stored direction (as in production)."""
    final = {}
    for r in rows:
        eid = r["exam_id"]
        v = None
        for st in stages:
            sv = st.get(eid)
            if sv is None:
                v = None if v is None or v.get("valid") else v
                break
            v = sv
            if not sv.get("valid") or (sv.get("direction") and sv["direction"] != r.get("stored_direction")):
                break
        final[eid] = v
    return final


def cmd_run(a) -> int:
    snap = load_snapshot(Path(a.snap_dir))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    errs = check_snapshot(snap, manifest)
    if not manifest:
        print("WARNING: exam/snapshot_manifest.json is empty: the exam text is not frozen yet", flush=True)
    if errs and not a.allow_changed:
        raise SystemExit("snapshot does not match the frozen exam:\n" + "\n".join(errs[:20]))
    # Every exam row is run, labelled or not (sealed rows may be labelled
    # after the run); scoring uses only labelled rows.
    exam = load_exam_set()
    speech = load_speech(Path(a.snap_dir), snap) if a.speech else {}
    rows = [dict(snap[r["exam_id"]]) for r in exam if r["exam_id"] in snap]
    if speech:
        missing = [r["exam_id"] for r in rows if r["exam_id"] not in speech]
        if missing or len(rows) != len(exam):
            raise SystemExit(f"--speech: {len(exam) - len(rows)} exam rows not in the snapshot, "
                             f"{len(missing)} rows without speech")
        for r in rows:
            r["speech"] = speech[r["exam_id"]]
    pipe = load_pipeline(Path(a.pipeline))
    out = Path(a.run_dir)
    out.mkdir(parents=True, exist_ok=True)
    meta = {"pipeline": pipe["name"], "pipeline_file": a.pipeline,
            "stages": [{k: st.get(k) for k in ("n", "prompt", "sha", "model", "call", "with_direction")}
                       for st in pipe["stages"]],
            "fingerprints": {n: f["sha"] for n, f in guarded_filters().items() if n in pipe.get("covers", [])},
            "exam_rev": EXAM_REV,
            "speech": dict(SPEECH_PINS) if speech else None,
            "rows": len(rows), "started": datetime.now(timezone.utc).isoformat(),
            "model_env": {k: os.environ.get(k) for k in
                          ("PREDICTION_JUDGE_MODEL", "HELD_JUDGE_MODEL", "STORED_READER_MODEL")}}
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (out / "stored.json").write_text(json.dumps({str(r["exam_id"]): r.get("stored_direction") for r in rows}))
    results, todo = [], rows
    for st in pipe["stages"]:
        v = run_stage(st, todo, out)
        results.append(v)
        todo = [r for r in todo if v.get(r["exam_id"], {}).get("valid")
                and v[r["exam_id"]].get("direction") in (None, r.get("stored_direction"))]
    final = combine(results, rows)
    with open(out / "final_verdicts.jsonl", "w", encoding="utf-8") as f:
        for eid, v in sorted(final.items()):
            f.write(json.dumps({"exam_id": eid, **(v or {"missing": True})}) + "\n")
    meta["finished"] = datetime.now(timezone.utc).isoformat()
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"done: {len(final)} rows, verdicts in {out}/final_verdicts.jsonl")
    return 0


# ── score ──────────────────────────────────────────────────────────────────
def load_final(run_dir: Path) -> dict[int, dict]:
    out = {}
    for ln in open(Path(run_dir) / "final_verdicts.jsonl", encoding="utf-8"):
        if ln.strip():
            v = json.loads(ln)
            out[int(v["exam_id"])] = None if v.get("missing") else v
    return out


def load_relabelled(path: Path | None = None) -> set[int]:
    """Rows whose label was changed after the labeller saw a filter's verdict.

    Their labels lean toward that filter, so the report also shows the gate
    without them."""
    path = path or RELABELLED
    if not path.exists():
        return set()
    with open(path, newline="", encoding="utf-8") as f:
        return {int(r["exam_id"]) for r in csv.DictReader(f)}


def build_report(exam: list[dict], stored: dict[int, str | None], cand: dict, base: dict | None,
                 bars: dict, relabelled: set[int] | None = None) -> dict:
    rows = [dict(r, stored_direction=stored.get(r["exam_id"])) for r in exam if r["label"]]
    sec = {s: [r for r in rows if r["section"] == s] for s in SECTIONS}
    gate_rows = [r for r in rows if r["section"] in GATE_SECTIONS]
    report = {"sections": {s: score_rows(sec[s], cand) for s in SECTIONS}}
    report["sections"]["gate"] = score_rows(gate_rows, cand)
    relabelled = load_relabelled() if relabelled is None else relabelled
    clean = [r for r in gate_rows if r["exam_id"] not in relabelled]
    report["sections"]["gate_without_relabelled"] = score_rows(clean, cand)
    report["relabelled_in_gate"] = len(gate_rows) - len(clean)
    # Sealed rows: totals only. Reasons would hint at single rows.
    report["sections"]["sealed"].pop("drop_reasons", None)
    report["by_origin"] = {o: score_rows([r for r in gate_rows if r["origin"] == o], cand)["kept_that_is_real"]
                           for o in sorted({r["origin"] for r in gate_rows})}
    if base is not None:
        report["paired_gate"] = paired(gate_rows, cand, base)
        report["paired_tune"] = paired(sec["tune"], cand, base)
    report["gate"] = gate(report, bars)
    return report


def rows_for_run(exam: list[dict], meta: dict, stored: dict[int, str | None]) -> list[dict]:
    """A filter run is shown every exam row. A reader run only reads a sample of
    videos, so it is scored on the rows of those videos (the ids in stored.json);
    the rest are not missed, they were never asked."""
    if meta.get("kind") == "reader":
        return [r for r in exam if r["exam_id"] in stored]
    return exam


def cmd_score(a) -> int:
    meta = json.loads((Path(a.run_dir) / "meta.json").read_text(encoding="utf-8"))
    stored = {int(k): v for k, v in json.loads((Path(a.run_dir) / "stored.json").read_text()).items()}
    exam = rows_for_run(load_exam_set(), meta, stored)
    bars = json.loads(BARS.read_text(encoding="utf-8"))
    cand = load_final(Path(a.run_dir))
    base = load_final(Path(a.baseline)) if a.baseline else None
    if base is not None and set(base) != set(cand):
        print(f"--baseline covers other rows ({len(set(base) ^ set(cand))} differ); "
              "a paired comparison needs the same rows (reader: use --same-as)", file=sys.stderr)
        return 2
    report = build_report(exam, stored, cand, base, bars)
    report["run"] = meta
    report["scored_at"] = datetime.now(timezone.utc).isoformat()
    usage = Path(a.run_dir) / "usage.jsonl"
    if usage.exists():
        u = [json.loads(x) for x in open(usage) if x.strip()]
        report["usage"] = {"calls": len(u), "api_equiv_usd": round(sum(x.get("api_equiv_usd", 0) for x in u), 2)}
    (Path(a.run_dir) / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    if a.record:
        rec = {"date": report["scored_at"][:10], "pipeline": meta["pipeline"], "verdict": report["gate"]["verdict"],
               "exam_rev": EXAM_REV, "fingerprints": meta.get("fingerprints") or {},
               "stages": meta["stages"], "baseline": a.baseline_name,
               "gate": {k: report["sections"]["gate"][k] for k in ("kept_that_is_real", "real_that_is_kept")},
               "counted_by": "tool-run (exam.py score)"}
        with open(RESULTS_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"recorded in {RESULTS_LOG.name}: {rec['verdict']}")
    return 0 if report["gate"]["verdict"] == "pass" else 1


# ── reader exam: the reader prompt on the exam's own frozen transcripts ────
READER_ORIGINS = ("labels_689:proven3", "labels_689:sample160", "old_random", "reader_miss", "hand_read_video")


def _norm_ticker(t: str) -> str:
    t = (t or "").strip().upper().lstrip("$")
    return {"GOOG": "GOOGL", "BRK-B": "BRK.B", "BRKB": "BRK.B"}.get(t, t)


def reader_verdicts(rows: list[dict], outputs: dict[str, list], candidates_fn) -> dict[int, dict]:
    """Turn reader output into filter-style verdicts per labelled row: found as
    an insert candidate on that video with the stored direction (kept), only
    with the other direction (flipped), or not at all (dropped)."""
    out = {}
    for r in rows:
        items = [p for p in candidates_fn(outputs.get(r["video_id"], []))
                 if isinstance(p, dict) and _norm_ticker(p.get("ticker")) == _norm_ticker(r["ticker"])]
        dirs = {(p.get("direction") or "").lower() for p in items}
        stored = r.get("stored_direction")
        if not items:
            out[r["exam_id"]] = {"valid": False, "reason": "not_extracted", "direction": None}
        elif stored in dirs or not stored:
            out[r["exam_id"]] = {"valid": True, "reason": "extracted", "direction": stored}
        else:
            other = sorted(d for d in dirs if d in ("bullish", "bearish"))
            out[r["exam_id"]] = {"valid": True, "reason": "extracted_other_direction",
                                 "direction": other[0] if other else None}
    return out


def cmd_add_manual(a) -> int:
    """Add hand-found passages (reader misses) to the snapshot. Each JSON line:
    exam_id, ref (manual:VIDEO#N), ticker, stored_direction (bullish/bearish or
    null for a range call), quote, context, channel, video_id. The rows must
    already be in exam_set.csv (origin reader_miss, section tune)."""
    snap_dir = Path(a.snap_dir)
    exam = {r["exam_id"]: r for r in load_exam_set()}
    new = [json.loads(ln) for ln in open(a.rows, encoding="utf-8") if ln.strip()]
    for m in new:
        m["exam_id"] = int(m["exam_id"])
        m.setdefault("source", "youtube")
        r = exam.get(m["exam_id"])
        if not r or not is_manual(r) or r["ref"] != m["ref"]:  # origins reader_miss / hand_read_video
            raise SystemExit(f"{m['exam_id']}: not a manual row of exam_set.csv with ref {m['ref']}")
    snap = load_snapshot(snap_dir)
    clash = [m["exam_id"] for m in new if m["exam_id"] in snap and row_hash(snap[m["exam_id"]]) != row_hash(m)]
    if clash:
        raise SystemExit(f"already in the snapshot with other text: {clash}")
    with open(snap_dir / "manual_rows.jsonl", "a", encoding="utf-8") as f:
        for m in new:
            if m["exam_id"] not in snap:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
    snap.update({m["exam_id"]: m for m in new})
    with open(snap_dir / "rows.jsonl", "w", encoding="utf-8") as f:
        for eid in sorted(snap):
            f.write(json.dumps(snap[eid], ensure_ascii=False) + "\n")
    manifest = {str(eid): row_hash(snap[eid]) for eid in sorted(snap)}
    (snap_dir / "manifest.json").write_text(json.dumps(manifest, indent=0), encoding="utf-8")
    tpath = snap_dir / "transcripts.jsonl"
    have = set()
    if tpath.exists():
        have = {json.loads(ln)["video_id"] for ln in open(tpath, encoding="utf-8") if ln.strip()}
    need = {m["video_id"] for m in new} - have
    if need and a.transcripts:
        with open(tpath, "a", encoding="utf-8") as f:
            for ln in open(a.transcripts, encoding="utf-8"):
                if ln.strip():
                    t = json.loads(ln)
                    if t.get("video_id") in need and t.get("text"):
                        f.write(json.dumps({"video_id": t["video_id"], "text": t["text"]}, ensure_ascii=False) + "\n")
                        need.discard(t["video_id"])
    print(json.dumps({"added": len(new), "rows": len(snap), "videos_without_text": sorted(need),
                      "note": "copy manifest.json to exam/snapshot_manifest.json to freeze it"}, indent=1))
    return 0 if not need else 2


def _extra_rules():
    """Extra reader rules for a prompt test (EXAM_READER_EXTRA_RULES = a text file),
    put in front of the videos. The live reader never reads this variable."""
    path = os.environ.get("EXAM_READER_EXTRA_RULES", "").strip()
    if not path:
        return None
    text = Path(path).read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def _with_extra(prompt: str, extra) -> str:
    if not extra:
        return prompt
    marker = "\nVIDEOS TO CLASSIFY:"
    i = prompt.rfind(marker)
    block = "\n\n" + extra[0].strip() + "\n"
    return prompt + block if i < 0 else prompt[:i] + block + prompt[i:]


def cmd_reader(a) -> int:
    """Run the reader prompt (STORED_READER_PROMPT / _MODEL from env, as in
    production) on a fixed set of exam videos and write final verdicts that
    `score` reads like any filter run. Only rows whose origin is a stored call
    are used: held calls exist because the reader found them."""
    from scripts import read_stored_transcripts as rsr
    snap = load_snapshot(Path(a.snap_dir))
    texts = {}
    hand = None
    if a.hand_videos or a.hand_set:
        # Whole videos read by hand (hand_videos.py): read exactly those, score item by item.
        from scripts.prediction_judge.exam import hand_videos as hvid
        texts, hand_items = hvid.load_frozen(Path(a.snap_dir), name=a.hand_set or "")
        hand = (hvid, hand_items)
    else:
        for ln in open(Path(a.snap_dir) / "transcripts.jsonl", encoding="utf-8"):
            if ln.strip():
                t = json.loads(ln)
                texts[t["video_id"]] = t["text"]
    exam = [r for r in load_exam_set() if r["label"] and r["origin"] in READER_ORIGINS]
    rows = [dict(snap[r["exam_id"]]) for r in exam if r["exam_id"] in snap
            and snap[r["exam_id"]].get("video_id") in texts]
    extra = _extra_rules()
    if hand:
        vids = sorted(texts)
    elif a.same_as:
        # Same rows as an earlier reader run, so the two can be compared paired.
        # A fresh draw would differ once labels change (the draw is over labelled rows).
        keep = {int(k) for k in json.loads((Path(a.same_as) / "stored.json").read_text())}
        rows = [r for r in rows if r["exam_id"] in keep]
        if len(rows) != len(keep):
            print(f"--same-as: {len(keep) - len(rows)} rows of that run are not in this snapshot", file=sys.stderr)
            return 2
        vids = sorted({r["video_id"] for r in rows})
    else:
        vids = sorted({r["video_id"] for r in rows})
        random.Random(a.seed).shuffle(vids)
        vids = sorted(vids[:a.videos])
        rows = [r for r in rows if r["video_id"] in vids]
    out = Path(a.run_dir)
    out.mkdir(parents=True, exist_ok=True)
    name = f"reader_{rsr.PROMPT_VERSION}_rev{rsr.PROMPT_REV}_{rsr.MODEL}" + (f"_extra{extra[1][:8]}" if extra else "")
    meta = {"pipeline": name, "kind": "reader",
            "stages": [{"n": 1, "prompt": f"read_stored_transcripts.build_prompt ({rsr.PROMPT_VERSION} rev {rsr.PROMPT_REV})",
                        "model": rsr.MODEL, "lean": rsr.LEAN,
                        "extra_rules_sha256": extra[1] if extra else None}],
            "set": (f"hand_videos_{a.hand_set}" if a.hand_set else "hand_videos") if hand else ("same_as" if a.same_as else "draw"),
            "fingerprints": {n: f["sha"] for n, f in guarded_filters().items() if n == f"reader_{rsr.PROMPT_VERSION}"},
            "exam_rev": EXAM_REV, "videos": len(vids), "rows": len(rows), "seed": a.seed,
            "started": datetime.now(timezone.utc).isoformat()}
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (out / "stored.json").write_text(json.dumps({str(r["exam_id"]): r.get("stored_direction") for r in rows}))
    opath = out / "reader_outputs.jsonl"
    outputs: dict[str, list] = {}
    if opath.exists():
        for ln in open(opath, encoding="utf-8"):
            if ln.strip():
                o = json.loads(ln)
                outputs[o["video_id"]] = o["predictions"]
    todo = [{"video_id": v, "chars": len(texts[v])} for v in vids if v not in outputs]
    with open(opath, "a", encoding="utf-8") as f, open(out / "usage.jsonl", "a", encoding="utf-8") as uf:
        for b in rsr.batches(todo):
            prompt = _with_extra(rsr.build_prompt({v["video_id"]: texts[v["video_id"]] for v in b}), extra)
            try:
                entries, usage = rsr.run_claude(prompt)
            except rsr.UsageLimit as e:
                print(f"usage limit, stopping (resume later): {e}", flush=True)
                break
            except Exception as e:   # unread videos count as missed calls
                print(f"batch error: {e}", flush=True)
                continue
            got = defaultdict(list)
            for ent in entries or []:
                if isinstance(ent, dict) and ent.get("video_id"):
                    got[ent["video_id"]].extend(ent.get("predictions") or [])
            for v in b:
                outputs[v["video_id"]] = got.get(v["video_id"], [])
                f.write(json.dumps({"video_id": v["video_id"], "predictions": outputs[v["video_id"]]},
                                   ensure_ascii=False) + "\n")
            uf.write(json.dumps({"rows": len(b), **{k: v for k, v in (usage or {}).items()
                                                     if isinstance(v, (int, float))},
                                 "api_equiv_usd": (usage or {}).get("total_cost_usd", 0)}) + "\n")
            f.flush()
            print(f"{len(outputs)}/{len(vids)} videos read", flush=True)
    final = reader_verdicts([r for r in rows if r["video_id"] in outputs], outputs, rsr.insert_candidates)
    with open(out / "final_verdicts.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            v = final.get(r["exam_id"])
            f.write(json.dumps({"exam_id": r["exam_id"], **(v or {"missing": True})}) + "\n")
    found = sum(len(rsr.insert_candidates(o)) for o in outputs.values())
    meta.update({"finished": datetime.now(timezone.utc).isoformat(), "insert_candidates": found,
                 "videos_read": len(outputs)})
    if hand:
        hrows = hand[0].item_rows(hand[1]) if a.hand_set else hand[0].exam_rows_on(Path(a.snap_dir), set(texts))
        rep = hand[0].score(texts, hand[1], hrows, outputs, rsr.insert_candidates)
        (out / "hand_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
        meta["hand"] = {k: v for k, v in rep.items() if k != "rows"}
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"done: {len(outputs)} videos, {found} insert candidates; score with: exam score {out}")
    return 0


def cmd_misses(a) -> int:
    if a.section == "sealed":
        raise SystemExit("sealed rows are never listed (README: keeping the exam fresh)")
    exam = [r for r in load_exam_set() if r["section"] == a.section and r["label"]]
    cand = load_final(Path(a.run_dir))
    snap = load_snapshot(Path(a.snap_dir))
    for r in exam:
        s = snap.get(r["exam_id"], {})
        oc = outcome(r["label"], cand.get(r["exam_id"]), s.get("stored_direction"))
        if not correct(r["label"], oc):
            v = cand.get(r["exam_id"]) or {}
            print(json.dumps({"exam_id": r["exam_id"], "label": r["label"], "outcome": oc,
                              "reason": v.get("reason"), "ticker": s.get("ticker"),
                              "quote": (s.get("quote") or "")[:240]}, ensure_ascii=False))
    return 0


def cmd_fingerprint(a) -> int:
    f = guarded_filters()
    print(json.dumps(f, indent=1))
    missing = unexamined(f)
    if missing:
        print("NO PASSING EXAM RECORD for:\n  " + "\n  ".join(missing))
        return 1
    print("every guarded filter has a passing (or grandfathered) exam record")
    return 0


def cmd_blind(a) -> int:
    """A blind sheet for a person: N sealed rows, spread over the labels Claude
    gave, shuffled, without any label or verdict."""
    snap = load_snapshot(Path(a.snap_dir))
    exam = [r for r in load_exam_set() if r["section"] == "sealed" and r["label"] and r["exam_id"] in snap]
    rng = random.Random(a.seed)
    by = defaultdict(list)
    for r in exam:
        by[r["label"]].append(r)
    for v in by.values():
        rng.shuffle(v)
    pick = []
    while len(pick) < a.n and any(by.values()):
        for lab in sorted(by, key=lambda k: (k not in REAL, k)):
            if by[lab] and len(pick) < a.n:
                pick.append(by[lab].pop())
    rng.shuffle(pick)
    sheet = [{"n": i + 1, "exam_id": r["exam_id"], "ticker": snap[r["exam_id"]]["ticker"],
              "stored_direction": snap[r["exam_id"]]["stored_direction"],
              "quote": snap[r["exam_id"]]["quote"], "context": snap[r["exam_id"]]["context"]}
             for i, r in enumerate(pick)]
    Path(a.out).write_text(json.dumps(sheet, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(sheet)} rows -> {a.out} (labels not included)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot"); s.add_argument("snap_dir"); s.add_argument("--held", action="append")
    s.add_argument("--transcripts", action="store_true", help="also freeze the exam videos' stored transcripts")
    s.set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("draw"); s.add_argument("snap_dir")
    s.add_argument("--old", type=int, default=120); s.add_argument("--x", type=int, default=50)
    s.add_argument("--held-n", type=int, default=80); s.add_argument("--held", action="append")
    s.add_argument("--old-max-id", type=int, default=781137)
    s.add_argument("--cap", type=float, default=0.1); s.add_argument("--seed", type=int, default=20261223)
    s.set_defaults(fn=cmd_draw)
    s = sub.add_parser("run"); s.add_argument("snap_dir"); s.add_argument("pipeline"); s.add_argument("run_dir")
    s.add_argument("--allow-changed", action="store_true")
    s.add_argument("--speech", action="store_true",
                   help="give the filter the pinned speech text the relabel readers saw (uncut)")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("score"); s.add_argument("run_dir")
    s.add_argument("--baseline"); s.add_argument("--baseline-name"); s.add_argument("--record", action="store_true")
    s.set_defaults(fn=cmd_score)
    s = sub.add_parser("reader"); s.add_argument("snap_dir"); s.add_argument("run_dir")
    s.add_argument("--videos", type=int, default=120); s.add_argument("--seed", type=int, default=20261223)
    s.add_argument("--same-as", help="read the same rows as this earlier reader run dir (for a paired comparison)")
    s.add_argument("--hand-videos", action="store_true",
                   help="read the frozen whole hand-read videos (hand_videos.py) and score item by item")
    s.add_argument("--hand-set", default="",
                   help="like --hand-videos, for a fresh named hand-read set; real rows = its P/C items")
    s.set_defaults(fn=cmd_reader)
    s = sub.add_parser("misses"); s.add_argument("run_dir"); s.add_argument("snap_dir")
    s.add_argument("--section", choices=("tune", "holdout", "sealed"), default="tune"); s.set_defaults(fn=cmd_misses)
    s = sub.add_parser("add-manual"); s.add_argument("snap_dir"); s.add_argument("rows")
    s.add_argument("--transcripts", help="jsonl with video_id + text for videos not yet in the snapshot")
    s.set_defaults(fn=cmd_add_manual)
    s = sub.add_parser("fingerprint"); s.set_defaults(fn=cmd_fingerprint)
    s = sub.add_parser("blind"); s.add_argument("snap_dir"); s.add_argument("out")
    s.add_argument("--n", type=int, default=20); s.add_argument("--seed", type=int, default=20261224)
    s.set_defaults(fn=cmd_blind)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
