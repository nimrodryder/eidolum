#!/usr/bin/env python3
"""Hourly housekeeping for the caption-time files. Files only: no database,
no network.

1. CHECK. Reads the video reader's own log and, for every video it finished
   reading in the last --hours, looks for that video's times file. A video
   that was read with no times on disk means the gate was bypassed: the
   script writes the alert file and exits 1. The result line always goes to
   the status file, with the time, so a stale status is visible too.
2. EXPORT (--export-dir). Writes each kept video once as <id>.json in the
   shape the timed-caption fetch uses ({segments: [{text, start, duration}],
   text}, seconds), so a page that needs the second of a quote does not ask
   YouTube again. A file that is already there is never replaced.

  python3 backend/scripts/evidence_hourly.py --worker-log PATH \
      --not-before "2026-12-25 16:00:00" \
      --status-file PATH --alert-file PATH --export-dir DIR
"""
import argparse
import gzip
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from jobs import evidence_files  # noqa: E402

# "2026-12-24 17:03:11 [recover] video=abc -> ok_inserted, 2 preds (attempt 1)"
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \[recover\] video=(\S+) -> ([^,\s]+)")
# Statuses that mean the video's words were read by the reader.
READ_STATUSES = {"ok_inserted", "ok_no_predictions", "classifier_error"}


def check(worker_log: Path, hours: float, now: datetime | None = None,
          not_before: datetime | None = None) -> dict:
    """``not_before``: ignore reads older than this (the moment the gate was
    switched on; videos read before it have no times and are not a fault)."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(hours=hours)
    if not_before is not None and not_before > since:
        since = not_before
    out = {"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "hours": hours, "read": 0,
           "with_times": 0, "missing": [], "held": 0, "problem": None}
    base = evidence_files.evidence_dir()
    if base is None:
        out["problem"] = "EVIDENCE_DIR is not set"
        return out
    try:
        lines = worker_log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        out["problem"] = f"cannot read the reader log: {type(e).__name__}"
        return out
    seen = set()
    for raw in lines:
        m = LINE.match(raw)
        if not m or m.group(3) not in READ_STATUSES:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        vid = m.group(2)
        if at < since or vid in seen:
            continue
        seen.add(vid)
        out["read"] += 1
        if evidence_files.has_times(vid):
            out["with_times"] += 1
        else:
            out["missing"].append(vid)
    try:
        with open(base / evidence_files.HELD_LOG_NAME, encoding="utf-8") as fh:
            for raw in fh:
                try:
                    at = datetime.strptime(json.loads(raw)["at"], "%Y-%m-%dT%H:%M:%SZ")
                    if at.replace(tzinfo=timezone.utc) >= since:
                        out["held"] += 1
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return out


def status_line(r: dict) -> str:
    if r["problem"]:
        return f"{r['at']} CANNOT CHECK: {r['problem']}"
    head = "ALERT" if r["missing"] else "ok"
    line = (f"{r['at']} {head}: last {r['hours']:g} h the reader read {r['read']} videos, "
            f"{r['with_times']} have their caption times on disk, {len(r['missing'])} do not; "
            f"{r['held']} held back by the gate")
    if r["missing"]:
        line += " | read without times: " + " ".join(r["missing"][:40])
    return line


def export(export_dir: Path) -> int:
    """Write kept videos in the timed-caption shape; returns how many."""
    base = evidence_files.evidence_dir()
    if base is None:
        return 0
    export_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    for path in sorted((base / "segments").glob("*/*.json.gz")):
        vid = path.name[:-len(".json.gz")]
        if "." in vid:            # a later capture with changed captions
            continue
        target = export_dir / f"{vid}.json"
        if target.exists():
            continue
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                rec = json.load(fh)
            segs = [{"text": t, "start": s / 1000.0, "duration": d / 1000.0}
                    for s, d, t in rec["segments"]]
            doc = {"video_id": vid, "lang": rec.get("lang"), "segments": segs,
                   "text": " ".join(s["text"] for s in segs),
                   "fetched_at": rec.get("captured_at"),
                   "source": "eidolum video reader (evidence_files)"}
            tmp = target.with_name(target.name + f".tmp{os.getpid()}")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, ensure_ascii=False)
            os.replace(tmp, target)
            n += 1
        except Exception as e:
            print(f"[evidence-hourly] export failed for {vid}: {type(e).__name__}: {e}", flush=True)
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker-log", required=True)
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--not-before", help='UTC, "YYYY-MM-DD HH:MM:SS": ignore older reads')
    ap.add_argument("--status-file")
    ap.add_argument("--alert-file")
    ap.add_argument("--export-dir")
    a = ap.parse_args(argv)

    nb = None
    if a.not_before:
        nb = datetime.strptime(a.not_before, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    r = check(Path(a.worker_log).expanduser(), a.hours, not_before=nb)
    line = status_line(r)
    print(line, flush=True)
    for name in filter(None, [a.status_file]):
        p = Path(name).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(line + "\n", encoding="utf-8")
    bad = bool(r["missing"]) or bool(r["problem"])
    if a.alert_file:
        p = Path(a.alert_file).expanduser()
        if bad:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    if a.export_dir:
        n = export(Path(a.export_dir).expanduser())
        print(f"[evidence-hourly] exported {n} new caption files", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
