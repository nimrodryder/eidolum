#!/usr/bin/env python3
"""Reader exam on whole videos that were read by hand, item by item.

The main reader exam matches a labelled row by ticker within its video. That is
too coarse for whole-video hand reads: one video can hold five separate ETH
calls, and a reader that finds one of them would get all five. Here a hand-found
passage counts as found only when a reader insert candidate on the same ticker
quotes text near the passage, and every other candidate on a fully hand-read
video is sorted by what the hand list has at that spot. That second count is the
reader's extra items, which a filter row set cannot measure.

Nothing here calls a model or the database. Text stays on the PC.

  # on the PC: freeze the hand-read videos (transcripts + full hand lists) into SNAP/hand_videos/
  python3 -m scripts.prediction_judge.exam.hand_videos build SNAP \\
      --transcripts T1.jsonl:round1 --transcripts T2.jsonl --hand-list L1.csv:round1 --hand-list L2.csv
  #   -> prints the lines for exam/hand_read_videos.csv (ids and hashes only)
  # score any reader output on those videos (exam.py reader --hand-videos writes one)
  python3 -m scripts.prediction_judge.exam.hand_videos score SNAP RUN_DIR

  # a FRESH hand-read set (videos no prompt was tuned on): --set NAME keeps it apart
  # (SNAP/hand_videos_NAME/, exam/hand_read_videos_NAME.csv), and its real rows are
  # the hand list's own P/C items, one row per item, not exam rows
  ... build SNAP --set fresh1 --transcripts T.jsonl --hand-list L.csv
  ... score SNAP RUN_DIR --set fresh1

Every video in the transcript files counts as read by hand in full (a video with
no hand items is kept: all its reader items are extras). A hand list is a CSV with video_id, label, ticker, locator (exact transcript
words) and char_offset (where the locator starts). Real price forecasts are the
manual exam rows (origins reader_miss, hand_read_video); their place in the
transcript is found from their quote.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from scripts.prediction_judge.exam import exam as ex  # noqa: E402

HAND_CSV = HERE / "hand_read_videos.csv"
REAL = ("P", "C")
# A candidate belongs to a passage when its quote starts this close to it (chars).
BEFORE, AFTER = 300, 300


def sha12(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def locate(text: str, quote: str) -> tuple[int, int] | None:
    """Start and end of a quote in a transcript: exact, then case/space-insensitive,
    then its first 40 characters. None when it is not there."""
    if not quote:
        return None
    i = text.find(quote)
    if i >= 0:
        return i, i + len(quote)
    # case- and whitespace-insensitive: map positions through a normalised copy
    idx, buf, prev_space = [], [], False
    for pos, ch in enumerate(text):
        if ch.isspace():
            if prev_space:
                continue
            buf.append(" ")
            prev_space = True
        else:
            buf.append(ch.lower())
            prev_space = False
        idx.append(pos)
    flat = "".join(buf)
    for probe in (_norm(quote), _norm(quote)[:40]):
        if len(probe) < 12:
            continue
        j = flat.find(probe)
        if j >= 0:
            return idx[j], idx[min(j + len(probe), len(idx)) - 1] + 1
    return None


def set_paths(name: str = "") -> tuple[str, Path]:
    """Snapshot subfolder and pinned hash file of a hand-read set ("" = the first set)."""
    if not name:
        return "hand_videos", HAND_CSV
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise SystemExit(f"bad set name {name!r}")
    return f"hand_videos_{name}", HERE / f"hand_read_videos_{name}.csv"


def load_hand_csv(path: Path = HAND_CSV) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cmd_build(a) -> int:
    snap = Path(a.snap_dir)
    # Every video in the transcript files was read by hand in full, including
    # those where the hand list found nothing: their reader items are all extras.
    texts, groups = {}, {}
    for spec in a.transcripts:
        p, _, tgroup = spec.partition(":")
        for ln in open(p, encoding="utf-8"):
            if ln.strip():
                t = json.loads(ln)
                txt = t.get("text") or t.get("transcript")
                if t.get("video_id") and txt:
                    texts[t["video_id"]] = txt
                    groups[t["video_id"]] = t.get("group") or tgroup or ""
    items = []
    for spec in a.hand_list:
        path, _, group = spec.partition(":")
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                vid = r["video_id"]
                text = texts.get(vid)
                if text is None:
                    raise SystemExit(f"{vid}: no transcript given")
                off = int(r["char_offset"])
                if text[off:off + len(r["locator"])] != r["locator"]:
                    raise SystemExit(f"{vid}: locator not at char_offset {off}")
                groups[vid] = r.get("group") or group or groups.get(vid, "")
                items.append({"video_id": vid, "label": r["label"].strip().upper(),
                              "ticker": r.get("ticker", ""), "start": off,
                              "end": off + len(r["locator"]),
                              "direction": (r.get("direction") or "").strip().lower()})
    vids = sorted(groups)
    out = snap / set_paths(getattr(a, "set", "") or "")[0]
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "transcripts.jsonl", "w", encoding="utf-8") as f:
        for v in vids:
            f.write(json.dumps({"video_id": v, "text": texts[v]}, ensure_ascii=False) + "\n")
    with open(out / "items.jsonl", "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    print("video_id,group,text_sha,items_sha,items,hand_pc")
    for v in vids:
        its = [it for it in items if it["video_id"] == v]
        blob = json.dumps(sorted((it["start"], it["label"], it["ticker"]) for it in its))
        print(f"{v},{groups[v]},{sha12(texts[v])},{sha12(blob)},{len(its)},"
              f"{sum(it['label'] in REAL for it in its)}")
    return 0


def load_frozen(snap: Path, check: bool = True, name: str = ""):
    """Texts and hand items of the frozen hand-read videos, checked against the
    hashes in exam/hand_read_videos[_NAME].csv."""
    sub, pins = set_paths(name)
    hv = snap / sub
    texts = {}
    for ln in open(hv / "transcripts.jsonl", encoding="utf-8"):
        if ln.strip():
            t = json.loads(ln)
            texts[t["video_id"]] = t["text"]
    items = [json.loads(ln) for ln in open(hv / "items.jsonl", encoding="utf-8") if ln.strip()]
    pinned = load_hand_csv(pins)
    if check:
        if {p["video_id"] for p in pinned} != set(texts):
            raise SystemExit(f"{sub} in the snapshot differ from exam/{pins.name}")
        for p in pinned:
            its = [it for it in items if it["video_id"] == p["video_id"]]
            blob = json.dumps(sorted((it["start"], it["label"], it["ticker"]) for it in its))
            if sha12(texts[p["video_id"]]) != p["text_sha"] or sha12(blob) != p["items_sha"]:
                raise SystemExit(f"{p['video_id']}: frozen text or hand list changed")
    return texts, items


def exam_rows_on(snap: Path, vids: set) -> list[dict]:
    """Manual exam rows (hand-found passages) on these videos, with their place."""
    rows = ex.load_snapshot(snap)
    labels = {r["exam_id"]: r for r in ex.load_exam_set()}
    out = []
    for eid, r in rows.items():
        lab = labels.get(eid)
        if lab and ex.is_manual(lab) and r.get("video_id") in vids:
            out.append({**r, "label": lab["label"], "section": lab["section"]})
    return out


def item_rows(items: list) -> list[dict]:
    """Rows for a fresh hand-read set: every P/C item of the hand list is one real row.
    One sentence can hold calls on several tickers, so the id carries the ticker too
    (video@start alone let five tickers in one sentence collapse into one row)."""
    rows = [{"exam_id": f'{it["video_id"]}@{it["start"]}@{it["ticker"]}', "video_id": it["video_id"],
             "ticker": it["ticker"], "label": it["label"], "section": "fresh",
             "stored_direction": it.get("direction") if it.get("direction") in ("bullish", "bearish") else None,
             "span": (it["start"], it["end"])}
            for it in items if it["label"] in REAL]
    dup = [k for k, n in Counter(r["exam_id"] for r in rows).items() if n > 1]
    if dup:
        raise SystemExit(f"duplicate fresh exam ids (same video, start and ticker): {dup[:5]}")
    return rows


def score(texts: dict, items: list, rows: list, outputs: dict, candidates_fn) -> dict:
    tk = ex._norm_ticker
    placed = []
    for r in rows:
        span = r["span"] if r.get("span") else locate(texts[r["video_id"]], r.get("quote", ""))
        placed.append((r, span))
    cands = []
    unplaced = 0
    for vid, preds in outputs.items():
        if vid not in texts:
            continue
        for p in candidates_fn(preds):
            span = locate(texts[vid], p.get("verbatim_quote", ""))
            if span is None:
                unplaced += 1
            cands.append({"video_id": vid, "ticker": tk(p.get("ticker")),
                          "direction": (p.get("direction") or "").lower(), "span": span})

    def near(c, s0, s1):
        return c["span"] is not None and s0 - BEFORE <= c["span"][0] <= s1 + AFTER

    per_row, used = {}, set()
    for r, span in placed:
        if span is None:
            per_row[r["exam_id"]] = {"status": "row_quote_not_in_text"}
            continue
        hits = [i for i, c in enumerate(cands) if c["video_id"] == r["video_id"]
                and c["ticker"] == tk(r["ticker"]) and near(c, *span)]
        used.update(hits)
        dirs = {cands[i]["direction"] for i in hits}
        stored = r.get("stored_direction")
        if not hits:
            st = "missed"
        elif not stored or stored in dirs:
            st = "found"
        else:
            st = "other_direction"
        per_row[r["exam_id"]] = {"status": st, "label": r["label"], "section": r["section"]}
    extras = Counter()
    for i, c in enumerate(cands):
        if i in used:
            continue
        if c["span"] is None:
            extras["quote_not_in_text"] += 1
            continue
        best = None
        for it in items:
            if it["video_id"] == c["video_id"] and tk(it["ticker"]) == c["ticker"] \
                    and near(c, it["start"], it["end"]):
                d = abs(c["span"][0] - it["start"])
                if best is None or d < best[0]:
                    best = (d, it["label"])
        extras[f"hand_{best[1]}" if best else "not_on_hand_list"] += 1
    real = [v for v in per_row.values() if v.get("label") in REAL]
    return {
        "videos": len([v for v in outputs if v in texts]),
        "real_rows": len(real),
        "real_found": sum(v["status"] == "found" for v in real),
        "real_other_direction": sum(v["status"] == "other_direction" for v in real),
        "not_real_rows_found": sum(v["status"] != "missed" for v in per_row.values()
                                   if v.get("label") and v["label"] not in REAL),
        "candidates": len(cands),
        "candidates_quote_not_in_text": unplaced,
        "extras": sum(extras.values()),
        "extras_by_hand_label": dict(sorted(extras.items())),
        "rows": {str(k): v for k, v in sorted(per_row.items())},
    }


def cmd_score(a) -> int:
    from scripts import read_stored_transcripts as rsr
    snap, run = Path(a.snap_dir), Path(a.run_dir)
    texts, items = load_frozen(snap, check=not a.no_check, name=a.set)
    outputs = {}
    for ln in open(run / "reader_outputs.jsonl", encoding="utf-8"):
        if ln.strip():
            o = json.loads(ln)
            outputs[o["video_id"]] = o["predictions"]
    rows = item_rows(items) if a.set else exam_rows_on(snap, set(texts))
    rep = score(texts, items, rows, outputs, rsr.insert_candidates)
    (run / "hand_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k != "rows"}, indent=1))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("build"); s.add_argument("snap_dir")
    s.add_argument("--transcripts", action="append", required=True, help="JSONL[:group]")
    s.add_argument("--hand-list", action="append", required=True, help="CSV[:group]")
    s.add_argument("--set", default="", help="name of a fresh hand-read set (kept apart)")
    s.set_defaults(fn=cmd_build)
    s = sub.add_parser("score"); s.add_argument("snap_dir"); s.add_argument("run_dir")
    s.add_argument("--no-check", action="store_true", help="skip the hash check (tests only)")
    s.add_argument("--set", default="", help="name of a fresh hand-read set: rows = its P/C items")
    s.set_defaults(fn=cmd_score)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
