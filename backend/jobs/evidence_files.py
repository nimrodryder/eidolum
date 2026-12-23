"""Evidence that the video reader used to throw away, kept as plain files.

Two things were lost on every read (found 2026-12-23):

  1. The time of each caption line. The fetch returns every line with its
     start time, the reader uses the times once to find the second of a call,
     and only the plain text was stored. Once a video is removed nobody can
     say where in it a sentence was spoken.
  2. The history of a video's status. youtube_videos keeps one status per
     video and every retry replaces it and its date, so the day a video
     stopped being available is gone.

Both are written to files, never to the database, and only when the folder
is named in EVIDENCE_DIR. With EVIDENCE_DIR unset every function here returns
at once, so the reader behaves exactly as before: that is the way back.

Layout under EVIDENCE_DIR:
  segments/<first two chars of the id>/<video id>.json.gz
      first capture of a video. A later capture whose text differs is kept
      beside it as <video id>.<first 8 of the text's sha256>.json.gz, because
      changed captions are evidence too. The same text is never written twice.
  video_status_log.jsonl
      one line per recorded read of a video: the status and date it had
      before, and the status it has now. Append only.

Nothing here may raise into the reader: a full disk or a bad path costs a
log line, never a video.
"""
import gzip
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ENV_DIR = "EVIDENCE_DIR"
STATUS_LOG_NAME = "video_status_log.jsonl"
TAG = "[evidence-files]"


def evidence_dir() -> Path | None:
    """The folder to write to, or None when the feature is off."""
    raw = (os.environ.get(ENV_DIR) or "").strip()
    return Path(raw).expanduser() if raw else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(value)


def text_sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def save_segments(video_id: str, rich: dict | None) -> str | None:
    """Keep the timed caption lines of one fetched transcript.

    ``rich`` is the dict fetch_transcript_with_timestamps returns. Returns the
    path written, or None when nothing was written (feature off, no usable
    segments, the same text already kept, or a write error).
    """
    base = evidence_dir()
    if base is None:
        return None
    try:
        vid = (video_id or "").strip()
        segments = (rich or {}).get("segments") or []
        text = (rich or {}).get("text") or ""
        if not vid or not text or not segments:
            return None
        rows = []
        for seg in segments:
            line = (seg.get("text") or "").strip()
            if not line:
                continue
            rows.append([int(seg.get("start_ms") or 0),
                         int(seg.get("duration_ms") or 0), line])
        if not rows:
            return None

        sha = text_sha256(text)
        folder = base / "segments" / vid[:2]
        first = folder / f"{vid}.json.gz"
        target = first
        if first.exists():
            if _stored_sha(first) == sha:
                return None
            target = folder / f"{vid}.{sha[:8]}.json.gz"
            if target.exists():
                return None

        words = (rich or {}).get("words") or None
        record = {
            "video_id": vid,
            "captured_at": _iso((rich or {}).get("fetched_at")) or _now_iso(),
            "written_at": _now_iso(),
            "lang": (rich or {}).get("lang"),
            "is_generated": bool((rich or {}).get("is_generated")),
            "has_word_level": bool((rich or {}).get("has_word_level")),
            "text_sha256": sha,
            "text_chars": len(text),
            "segment_fields": ["start_ms", "duration_ms", "text"],
            "segments": rows,
            "word_fields": ["start_ms", "text"] if words else None,
            "words": ([[int(w.get("start_ms") or 0), w.get("text") or ""] for w in words]
                      if words else None),
        }
        folder.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + f".tmp{os.getpid()}")
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(record, fh, ensure_ascii=False)
        os.replace(tmp, target)
        return str(target)
    except Exception as e:  # never break the reader
        print(f"{TAG} save_segments failed for {video_id}: {type(e).__name__}: {e}", flush=True)
        return None


def _stored_sha(path: Path) -> str | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh).get("text_sha256")
    except Exception:
        return None


def previous_status(db, video_id: str):
    """(status, processed_at) the video has right now, or (None, None).

    A plain read. Returns (None, None) when the feature is off, so the reader
    sends no extra statement in that case.

    The read runs inside a savepoint. The caller's transaction may hold calls
    that were inserted and not yet committed; if this read fails, only the
    savepoint is undone and that work is untouched. This function never rolls
    the session back.
    """
    if evidence_dir() is None:
        return None, None
    try:
        from sqlalchemy import text as sql_text
        with db.begin_nested():
            row = db.execute(sql_text(
                "SELECT transcript_status, processed_at FROM youtube_videos "
                "WHERE youtube_video_id = :vid"
            ), {"vid": video_id}).first()
        if row is None:
            return None, None
        return row[0], row[1]
    except Exception as e:
        print(f"{TAG} previous_status failed for {video_id}: {type(e).__name__}: {e}", flush=True)
        return None, None


def log_status(video_id: str, new_status, prev_status, prev_at, *,
               seen_before: bool, transcript_chars=None, predictions=None,
               pipeline_version=None) -> bool:
    """Append one line saying what the video's status was and what it is now."""
    base = evidence_dir()
    if base is None:
        return False
    try:
        base.mkdir(parents=True, exist_ok=True)
        line = {
            "at": _now_iso(),
            "video_id": video_id,
            "seen_before": bool(seen_before),
            "old_status": prev_status,
            "old_at": _iso(prev_at),
            "new_status": new_status,
            "changed": (not seen_before) or (prev_status != new_status),
            "transcript_chars": transcript_chars,
            "predictions": predictions,
            "pipeline_version": pipeline_version,
        }
        with open(base / STATUS_LOG_NAME, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
        return True
    except Exception as e:
        print(f"{TAG} log_status failed for {video_id}: {type(e).__name__}: {e}", flush=True)
        return False
