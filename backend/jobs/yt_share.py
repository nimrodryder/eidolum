"""One shared allowance for YouTube transcript requests from one address.

On the collection PC two programs ask YouTube for transcripts from the same
home address: the video reader and a slow fetch of timed captions. YouTube
blocks an address that asks too fast (it did on 2026-12-08), and a block
stops both. So both follow the same three rules, kept in plain files in the
folder named in YT_SHARE_DIR:

  YT_BLOCKED
      Whoever gets a block or an HTTP 429 creates this file. While it exists
      nobody sends a request. Only a person removes it.
  yt_requests/<UTC date>.jsonl
      One line appended just before every request:
      {"at": "<UTC time>", "who": "worker" | "captions", "video_id": "..."}.
      The time is read in either spelling: "...Z" or "...+00:00".
      Gap rule: no request until MIN_GAP_S seconds after the last line.
      Budget rule: at most DAILY_BUDGET lines per UTC day, both together.
  YT_PRIORITY_LEFT
      One whole number kept by the caption fetch: the priority videos it
      still has to fetch. While it is above zero the reader leaves that room
      in the day's budget. At zero (or with no file) the reader goes first.

Both programs take the lock file yt_requests/.lock (flock) while they check
and write the day's file, so a line is never lost between them.

With YT_SHARE_DIR unset every function says "go ahead" and writes nothing,
so a machine with its own address is not affected. Nothing here raises.
"""
import contextlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ENV_DIR = "YT_SHARE_DIR"
BLOCK_FILE = "YT_BLOCKED"
PRIORITY_FILE = "YT_PRIORITY_LEFT"
REQUESTS_DIR = "yt_requests"
TAG = "[yt-share]"
SLOT_S = 600          # the caption fetch asks about once per this many seconds


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def daily_budget() -> int:
    return _int_env("YT_SHARE_DAILY_BUDGET", 150)


def min_gap_s() -> int:
    return _int_env("YT_SHARE_MIN_GAP_S", 60)


def share_dir() -> Path | None:
    raw = (os.environ.get(ENV_DIR) or "").strip()
    return Path(raw).expanduser() if raw else None


@contextlib.contextmanager
def _locked(base: Path):
    """Hold yt_requests/.lock, the same lock the caption fetch takes."""
    import fcntl
    folder = base / REQUESTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _day_file(base: Path, day: datetime) -> Path:
    return base / REQUESTS_DIR / f"{day.strftime('%Y-%m-%d')}.jsonl"


def _parse_at(raw) -> datetime | None:
    """The time of a request line, in UTC, or None when it cannot be read.

    The two programs write the time differently: the reader ends it in "Z",
    the caption fetch writes Python's isoformat ("+00:00", sometimes with
    fractions of a second). Both must be understood, or the gap rule would
    silently ignore the other program's requests."""
    try:
        text = str(raw).strip()
        if text[-1:] in ("Z", "z"):
            text = text[:-1] + "+00:00"
        at = datetime.fromisoformat(text)
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.astimezone(timezone.utc)
    except Exception:
        return None


def _read_day(base: Path, day: datetime) -> list:
    """The lines of one day, as (time, who). Unreadable lines still count as
    a request (time None): better to count one too many than one too few."""
    out = []
    try:
        with open(_day_file(base, day), encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                    out.append((_parse_at(row["at"]), row.get("who")))
                except Exception:
                    out.append((None, None))
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f"{TAG} cannot read the request log: {type(e).__name__}: {e}", flush=True)
        raise
    return out


def blocked() -> bool:
    base = share_dir()
    return base is not None and (base / BLOCK_FILE).exists()


def mark_blocked(who: str, video_id: str, detail: str) -> None:
    """Create the stop file (the first writer wins). Never raises."""
    base = share_dir()
    if base is None:
        return
    try:
        base.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"at": _utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "who": who,
                           "video_id": video_id, "detail": (detail or "")[:300]})
        fd = os.open(base / BLOCK_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(line + "\n")
        print(f"{TAG} YouTube blocked a request ({who}, video={video_id}). Stop file "
              f"written: nobody asks YouTube again until a person removes "
              f"{base / BLOCK_FILE}", flush=True)
    except FileExistsError:
        pass
    except Exception as e:
        print(f"{TAG} could not write the stop file: {type(e).__name__}: {e}", flush=True)


def priority_left() -> int:
    """Priority caption videos still to fetch; 0 when there is no file."""
    base = share_dir()
    if base is None:
        return 0
    try:
        raw = (base / PRIORITY_FILE).read_text(encoding="utf-8").strip()
        return max(0, int(raw.split()[0])) if raw else 0
    except FileNotFoundError:
        return 0
    except Exception as e:
        # A file that is there but unreadable must not free the budget.
        print(f"{TAG} cannot read {PRIORITY_FILE} ({type(e).__name__}); "
              f"treating the whole budget as taken by the priority fetch", flush=True)
        return daily_budget()


def may_request(who: str, now: datetime | None = None) -> tuple:
    """(allowed, reason, seconds to wait before asking again).

    Reasons: "off", "ok", "blocked", "gap", "budget", "error".
    """
    base = share_dir()
    if base is None:
        return True, "off", 0.0
    now = now or _utcnow()
    try:
        if (base / BLOCK_FILE).exists():
            return False, "blocked", 300.0
        today = _read_day(base, now)
        if today and today[-1][0] is None:
            # The newest line cannot be read, so nobody knows when the last
            # request went out. Do not ask until a readable line follows.
            print(f"{TAG} the newest line of today's request log has no readable "
                  f"time; not asking YouTube", flush=True)
            return False, "error", 300.0
        times = [t for t, _ in today if t is not None]
        if not times:
            times = [t for t, _ in _read_day(base, now - timedelta(days=1)) if t is not None]
        if times:
            since = (now - max(times)).total_seconds()
            if since < min_gap_s():
                return False, "gap", max(1.0, min_gap_s() - since)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        left_today = (midnight - now).total_seconds()
        reserve = 0
        if who != "captions":
            reserve = min(priority_left(), int(left_today // SLOT_S))
        if len(today) + reserve >= daily_budget():
            return False, "budget", min(600.0, max(1.0, left_today))
        return True, "ok", 0.0
    except Exception as e:
        # Fail closed: if the shared files cannot be read, do not ask YouTube.
        print(f"{TAG} check failed ({type(e).__name__}: {e}); not asking YouTube", flush=True)
        return False, "error", 300.0


def _append_line(base: Path, who: str, video_id: str, now: datetime) -> None:
    path = _day_file(base, now)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "who": who,
                       "video_id": video_id})
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def note_request(who: str, video_id: str, now: datetime | None = None) -> bool:
    """Append the line for a request that is about to be sent."""
    base = share_dir()
    if base is None:
        return True
    try:
        with _locked(base):
            _append_line(base, who, video_id, now or _utcnow())
        return True
    except Exception as e:
        print(f"{TAG} could not write the request line: {type(e).__name__}: {e}", flush=True)
        return False


def _check_and_note(who: str, video_id: str) -> tuple:
    """Check the rules and, when allowed, write the line, under one lock."""
    base = share_dir()
    try:
        with _locked(base):
            ok, reason, wait = may_request(who)
            if ok:
                _append_line(base, who, video_id, _utcnow())
            return ok, reason, wait
    except Exception as e:
        print(f"{TAG} could not take a turn: {type(e).__name__}: {e}", flush=True)
        return False, "error", 300.0


def take_turn(who: str, video_id: str, *, max_wait_s: float = 90.0,
              stop=lambda: False, sleep=time.sleep) -> bool:
    """Wait out the short gap, then write the request line. True = send the
    request now. False = do not send it (blocked, budget spent, stop asked,
    or the line could not be written); the caller leaves the video queued."""
    if share_dir() is None:
        return True
    waited = 0.0
    while True:
        if stop():
            return False
        ok, reason, wait = _check_and_note(who, video_id)
        if ok:
            return True
        if reason != "gap" or waited + wait > max_wait_s:
            return False
        step = min(wait, 10.0)
        sleep(step)
        waited += step


def wait_until_free(who: str, *, stop=lambda: False, sleep=time.sleep, log=print,
                    every_s: float = 600.0) -> bool:
    """Sleep until a request would be allowed (stop file gone, budget open).
    Takes no turn. Returns False when stop() asked to end."""
    if share_dir() is None:
        return True
    last_said = None
    while True:
        if stop():
            return False
        ok, reason, wait = may_request(who)
        if ok or reason == "gap":
            return True
        mono = time.monotonic()
        if last_said is None or mono - last_said >= every_s:
            last_said = mono
            why = {"blocked": "the stop file YT_BLOCKED is there (a person must remove it)",
                   "budget": "today's shared YouTube budget is used or kept for the "
                             "priority caption fetch",
                   "error": "the shared files cannot be read"}.get(reason, reason)
            log(f"{TAG} {who} waits: {why}")
        sleep(min(wait, 30.0))
