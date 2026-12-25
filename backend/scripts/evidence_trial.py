"""Trial of jobs/evidence_files.save_segments on a few real videos.

Fetches the captions of the given videos the same way the reader does,
writes the timed lines to a TRIAL folder (never the live one) and checks
what was written. No database, no model call, nothing inserted anywhere.

    python scripts/evidence_trial.py --dir ~/eidolum-ops/evidence-trial ID [ID ...]
    python scripts/evidence_trial.py --dir ~/eidolum-ops/evidence-trial --ids-file ids.txt

Checks per video (all must hold for "ok"):
  file        a file was written on the first pass
  same_text   the lines put together give the transcript text the reader stores
  times       start times never go backwards and no line has a negative length
  reread      the file reads back with the same number of lines
  no_rewrite  a second save of the same captions writes nothing

Exit code 0 when every fetched video passes, 1 otherwise. Videos whose
captions could not be fetched are listed and do not count as passes.
"""
import argparse
import gzip
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import evidence_files as ef


def _squash(s: str) -> str:
    return " ".join((s or "").split())


def check_one(video_id: str, rich: dict) -> dict:
    """Save one fetched transcript and report on the file. EVIDENCE_DIR must be set."""
    out = {"video_id": video_id, "status": rich.get("status"), "ok": False}
    path = ef.save_segments(video_id, rich)
    out["file"] = bool(path)
    if not path:
        return out
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        rec = json.load(fh)
    rows = rec["segments"]
    joined = _squash(" ".join(r[2] for r in rows))
    text = _squash(rich.get("text") or "")
    # the stored text may be cut at a length cap; the lines are never cut
    out["same_text"] = bool(text) and (joined == text or joined.startswith(text))
    starts = [r[0] for r in rows]
    out["times"] = all(b >= a for a, b in zip(starts, starts[1:])) and all(r[1] >= 0 for r in rows)
    out["reread"] = len(rows) == len([s for s in rich["segments"] if (s.get("text") or "").strip()])
    out["no_rewrite"] = ef.save_segments(video_id, rich) is None
    out["lines"] = len(rows)
    out["words"] = len(rec["words"]) if rec.get("words") else 0
    out["last_start_s"] = round(starts[-1] / 1000) if starts else 0
    out["bytes"] = Path(path).stat().st_size
    out["text_chars"] = rec["text_chars"]
    out["ok"] = all(out[k] for k in ("file", "same_text", "times", "reread", "no_rewrite"))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--ids-file")
    ap.add_argument("--dir", required=True, help="trial folder; must not be the live EVIDENCE_DIR")
    args = ap.parse_args(argv)

    ids = list(args.ids)
    if args.ids_file:
        ids += [l.strip() for l in Path(args.ids_file).read_text().splitlines() if l.strip()]
    if not ids:
        ap.error("no video ids given")

    trial = Path(args.dir).expanduser().resolve()
    live = ef.evidence_dir()
    if live is not None and live.resolve() == trial:
        ap.error("--dir is the live EVIDENCE_DIR; pick a separate trial folder")
    os.environ[ef.ENV_DIR] = str(trial)

    from jobs.youtube_classifier import fetch_transcript_with_timestamps

    results = []
    for vid in ids:
        rich = fetch_transcript_with_timestamps(vid)
        if rich.get("status") != "ok" or not rich.get("text"):
            results.append({"video_id": vid, "status": rich.get("status"), "ok": False, "fetched": False})
            continue
        r = check_one(vid, rich)
        r["fetched"] = True
        results.append(r)
        print(json.dumps(r), flush=True)

    fetched = [r for r in results if r.get("fetched")]
    passed = [r for r in fetched if r["ok"]]
    summary = {
        "asked": len(ids), "fetched": len(fetched), "passed": len(passed),
        "not_fetched": [(r["video_id"], r["status"]) for r in results if not r.get("fetched")],
        "failed": [r["video_id"] for r in fetched if not r["ok"]],
        "with_word_times": sum(1 for r in fetched if r.get("words")),
        "bytes_total": sum(r.get("bytes", 0) for r in fetched),
        "bytes_per_video": round(sum(r.get("bytes", 0) for r in fetched) / len(fetched)) if fetched else 0,
        "trial_dir": str(trial),
    }
    print("SUMMARY " + json.dumps(summary), flush=True)
    return 0 if fetched and len(passed) == len(fetched) else 1


if __name__ == "__main__":
    sys.exit(main())
