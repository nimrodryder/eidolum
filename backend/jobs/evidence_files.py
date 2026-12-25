"""Evidence that the video reader used to throw away, kept as plain files.

Two things were lost on every read (found 2026-12-23):

  1. The time of each caption line. The fetch returns every line with its
     start time, the reader uses the times once to find the second of a call,
     and only the plain text was stored. Once a video is removed nobody can
     say where in it a sentence was spoken.
  2. The history of a video's status. youtube_videos keeps one status per
     video and every retry replaces it and its date, so the day a video
     stopped being available is gone.

Both are written to files, never to the database, in the folder named in
EVIDENCE_DIR.

The gate (2026-12-25, the owner's rule: "the collection must not be able to
happen without it"). Video collection may not run without the time-keeping:

  - require_ready() is called when a video reader starts. It raises when
    EVIDENCE_DIR is unset or cannot be written, or when the reader code that
    is about to run does not carry the gate lines. The reader then refuses to
    start.
  - times_kept() is called for every fetched transcript. When the times of
    the caption lines are not on disk afterwards, the video is not passed on
    to reading or to the database. It is written to held_no_times.jsonl and
    stays in the queue, so it is tried again.
  - A reader on a machine with no evidence folder at all (the server's
    channel monitor and history backfill) cannot keep times, so it reads no
    video: one it managed to fetch is recorded as "queued_pc" (held_status())
    and the collection machine's reader takes it from there. A fetch that
    failed is recorded with its error exactly as before the gate.

A video whose times are already on disk and that was never read (a restart
between the fetch and the reading) is taken from that file by load_rich(),
so YouTube is not asked twice for it.

The gate is on unless EVIDENCE_GATE=off. That switch is the way back and is
printed loudly at every start; with it off and EVIDENCE_DIR unset the reader
behaves exactly as it did before this file existed.

Layout under EVIDENCE_DIR:
  segments/<first two chars of the id>/<video id>.json.gz
      first capture of a video. A later capture whose text differs is kept
      beside it as <video id>.<first 8 of the text's sha256>.json.gz, because
      changed captions are evidence too. The same text is never written twice.
  video_status_log.jsonl
      one line per recorded read of a video: the status and date it had
      before, and the status it has now. Append only.
  held_no_times.jsonl
      one line per video the gate held back, with the reason. Append only.

Nothing here may raise into the reader except require_ready(), which is
meant to stop it. A full disk or a bad path never breaks a read half way:
with the gate on it holds the video back, whole, to be tried again.
"""
import gzip
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

ENV_DIR = "EVIDENCE_DIR"
ENV_GATE = "EVIDENCE_GATE"
ENV_REUSE = "EVIDENCE_REUSE"
STATUS_LOG_NAME = "video_status_log.jsonl"
HELD_LOG_NAME = "held_no_times.jsonl"
# What _process_one_video returns for a held video. It is never written to
# youtube_videos, so the video keeps the status it had and is read again.
HELD_STATUS = "times_not_kept"
# What a reader with no evidence folder at all (the server) records for a
# video it fetched and may not read. It is the status the collection
# machine's reader takes into its queue first, so the video is read there,
# with its times, and is not fetched here again every cycle.
HANDED_OVER_STATUS = "queued_pc"
TAG = "[evidence-files]"


class EvidenceNotReady(RuntimeError):
    """Video collection may not start: the time-keeping is missing or off."""


def gate_on() -> bool:
    """True unless EVIDENCE_GATE=off (the way back)."""
    return (os.environ.get(ENV_GATE) or "").strip().lower() != "off"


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


def load_rich(video_id: str) -> dict | None:
    """The transcript of an earlier fetch, rebuilt from the times file on disk
    in the shape fetch_transcript_with_timestamps returns, or None.

    For a video that was fetched and then never read (a restart between the
    fetch and the reading): the reader takes this instead of asking YouTube a
    second time. The file does not hold the joined text, so it is rebuilt
    from the caption lines the same way the fetch builds it and compared with
    the stored sha256 and length; any difference, an unreadable file or a
    file without real line times gives None and the reader fetches as usual.
    Only the first capture of a video is used. Off with EVIDENCE_REUSE=off.
    Never raises.
    """
    base = evidence_dir()
    vid = (video_id or "").strip()
    if base is None or not vid:
        return None
    if (os.environ.get(ENV_REUSE) or "").strip().lower() == "off":
        return None
    path = base / "segments" / vid[:2] / f"{vid}.json.gz"
    try:
        if not path.is_file():
            return None
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            rec = json.load(fh)
        if rec.get("video_id") != vid:
            return None
        segments = [{"start_ms": int(r[0]), "duration_ms": int(r[1]), "text": str(r[2])}
                    for r in (rec.get("segments") or [])]
        text = re.sub(r"\s+", " ", " ".join(seg["text"] for seg in segments)).strip()
        if (not text or text_sha256(text) != rec.get("text_sha256")
                or len(text) != rec.get("text_chars")):
            return None
        words = rec.get("words") or None
        if words:
            words = [{"start_ms": int(w[0]), "text": str(w[1])} for w in words]
        try:
            fetched_at = datetime.strptime(rec.get("captured_at") or "", "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            fetched_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(tzinfo=None)
        rich = {"text": text, "lang": rec.get("lang"), "status": "ok",
                "segments": segments, "words": words,
                "has_word_level": bool(rec.get("has_word_level")) and bool(words),
                "is_generated": bool(rec.get("is_generated")),
                "fetched_at": fetched_at, "reused_from_disk": True}
        return rich if _real_times(rich) else None
    except Exception as e:
        print(f"{TAG} load_rich failed for {vid}: {type(e).__name__}: {e}", flush=True)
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


# ── The gate ────────────────────────────────────────────────────────────────

def has_times(video_id: str) -> bool:
    """True when a file with this video's caption times is on disk."""
    base = evidence_dir()
    vid = (video_id or "").strip()
    if base is None or not vid:
        return False
    try:
        first = base / "segments" / vid[:2] / f"{vid}.json.gz"
        return first.is_file() and first.stat().st_size > 0
    except OSError:
        return False


def _real_times(rich: dict | None) -> bool:
    """The fetch came with usable times: at least one spoken line, and when
    there are several, at least one that does not start at zero."""
    starts = [int(seg.get("start_ms") or 0) for seg in ((rich or {}).get("segments") or [])
              if (seg.get("text") or "").strip()]
    if not starts:
        return False
    return len(starts) == 1 or any(s > 0 for s in starts)


def held_status() -> str:
    """The status a reader returns for a video the gate did not let through.

    HELD_STATUS on a machine that has an evidence folder (the video is not
    recorded and is tried again, e.g. after a full disk). HANDED_OVER_STATUS
    on a machine with no folder at all: that reader can never keep the
    times, so the video is recorded for the collection machine instead of
    being fetched again and again here.
    """
    if gate_on() and evidence_dir() is None:
        return HANDED_OVER_STATUS
    return HELD_STATUS


def hold(video_id: str, reason: str) -> None:
    """Write down that a video was held back. Never raises."""
    base = evidence_dir()
    if base is None:
        print(f"{TAG} NOT READ HERE video={video_id}: {reason}. This reader has no "
              f"evidence folder; the video is recorded as {HANDED_OVER_STATUS} for "
              f"the collection machine.", flush=True)
        return
    print(f"{TAG} HELD video={video_id}: {reason}. Not read, not written to the "
          f"database; it stays queued and is tried again.", flush=True)
    try:
        base.mkdir(parents=True, exist_ok=True)
        with open(base / HELD_LOG_NAME, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": _now_iso(), "video_id": video_id,
                                 "reason": reason}, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"{TAG} hold log failed for {video_id}: {type(e).__name__}: {e}", flush=True)


def times_kept(video_id: str, rich: dict | None) -> bool:
    """Keep the caption times of a fetched transcript and say whether the
    video may go on to reading.

    With the gate on, True only when a file with this video's times is on
    disk after the call (written now, or kept from an earlier fetch). False
    means: hold the video back. With the gate off (EVIDENCE_GATE=off) the
    times are still saved when EVIDENCE_DIR is set, and the answer is True.
    """
    if not gate_on():
        save_segments(video_id, rich)
        return True
    if evidence_dir() is None:
        hold(video_id, "EVIDENCE_DIR is not set")
        return False
    if _real_times(rich):
        save_segments(video_id, rich)
    if has_times(video_id):
        return True
    hold(video_id, "the fetch came without line times" if not _real_times(rich)
         else "the times file could not be written")
    return False


def withheld(rich: dict | None = None) -> dict:
    """What a reader puts in place of a held video's transcript, so that
    nothing further down can read it: no text, no lines, a status that is
    neither "ok" nor a fetch error."""
    return {"text": "", "lang": None, "status": HELD_STATUS, "segments": [],
            "words": None, "has_word_level": False, "is_generated": False,
            "fetched_at": (rich or {}).get("fetched_at")}


def text_without_times(video_id: str) -> bool:
    """For a transcript that arrived as plain text (no line times at all):
    True when the video may still go on, which is only when its times are
    already on disk from an earlier fetch, or the gate is off."""
    if not gate_on() or has_times(video_id):
        return True
    hold(video_id, "plain text only, no line times")
    return False


# Lines the reader code must carry. require_ready() looks for them in the
# code that is about to run, so a reader file that was replaced or restored
# without the gate cannot start quietly.
_GATE_MARKS = {
    "_process_one_video": ("times_kept(", "text_without_times("),
    "_record_processed_video": ("HELD_STATUS",),
}


def _check_reader_code() -> None:
    """Read youtube_channel_monitor.py as text (no import) and make sure the
    two functions carry the gate lines."""
    import ast
    path = Path(__file__).with_name("youtube_channel_monitor.py")
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError) as e:
        raise EvidenceNotReady(f"cannot read {path.name}: {type(e).__name__}: {e}") from e
    bodies = {node.name: (ast.get_source_segment(source, node) or "")
              for node in tree.body if isinstance(node, ast.FunctionDef)}
    for name, marks in _GATE_MARKS.items():
        missing = [m for m in marks if m not in bodies.get(name, "")]
        if missing:
            raise EvidenceNotReady(
                f"{path.name}: {name} does not carry the time-keeping gate "
                f"({', '.join(missing)} not found)")


def require_ready(who: str = "video reader", *, own_source: str | None = None,
                  own_marks: tuple = (), check_reader_code: bool = True):
    """Refuse to start video collection without the time-keeping.

    Returns the evidence folder. Raises EvidenceNotReady when EVIDENCE_DIR is
    unset or not writable, or when the reader code lacks the gate lines.
    ``own_source`` / ``own_marks``: the caller's own file and the strings it
    must contain (each "name:count" or plain text), for readers that fetch
    transcripts themselves. With EVIDENCE_GATE=off nothing is checked; a loud
    line is printed and None is returned.
    """
    if not gate_on():
        print(f"{TAG} GATE OFF ({ENV_GATE}=off): {who} runs WITHOUT the rule that every "
              f"video keeps its caption times. This needs the owner's word.", flush=True)
        return None
    base = evidence_dir()
    if base is None:
        raise EvidenceNotReady(
            f"{who}: {ENV_DIR} is not set, so caption times would not be kept. "
            f"Video collection does not start.")
    try:
        seg = base / "segments"
        seg.mkdir(parents=True, exist_ok=True)
        probe = seg / f".probe{os.getpid()}"
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
    except OSError as e:
        raise EvidenceNotReady(
            f"{who}: cannot write to {base} ({type(e).__name__}: {e}). "
            f"Video collection does not start.") from e
    if check_reader_code:
        _check_reader_code()
    if own_source:
        try:
            with open(own_source, encoding="utf-8") as fh:
                own = fh.read()
        except OSError as e:
            raise EvidenceNotReady(f"{who}: cannot read {own_source}: {e}") from e
        for mark in own_marks:
            text_, _, n = mark.partition("::")
            need = int(n) if n else 1
            if own.count(text_) < need:
                raise EvidenceNotReady(
                    f"{who}: {os.path.basename(own_source)} does not carry the "
                    f"time-keeping gate ({text_!r} found {own.count(text_)} times, "
                    f"needs {need})")
    return base
