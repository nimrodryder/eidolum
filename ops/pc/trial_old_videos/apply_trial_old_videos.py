#!/usr/bin/env python3
"""Old videos of trial channels: prepare the two edited files for the PC.

What it does to the reader (backend/scripts/cc_recover_classifier_errors.py):
a trial channel's video whose transcript fetch died on the server's proxy is
taken only when it was published in the last N days, where N is the new
setting RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS. Unset or 0 = no limit, as before.

What it does to the launcher (~/eidolum-ops/launch_worker.sh): adds
RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS=<days> next to RECOVERY_INCLUDE_PROXY_ERRORS=1.

It never edits a file in place and never starts or stops anything:
  --check   says what would change, writes nothing
  --write   writes PATH.new beside each file; installing is a copy by hand

The reader is changed only when its sha256 is the one this was built for.
"""
import argparse
import hashlib
import sys
from pathlib import Path

READER_BEFORE = "9e257b44f7ffceb7ce74a75971f84fe84b3f9878d2dc00e2c948c596dbb39668"
READER_AFTER = "933c7ac13c94ac88a8d694fdff047e1b09a799456e5432665dccb3406f0a5cbb"
SETTING = "RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS"
ANCHOR = "RECOVERY_INCLUDE_PROXY_ERRORS=1 "

EDITS = [
    ('''QUEUED_PC_STATUS = "queued_pc"
''',
     '''QUEUED_PC_STATUS = "queued_pc"
# RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS=N: for a trial channel, a video whose
# transcript fetch died on the server's proxy is taken only when it was
# published in the last N days. Why: the queue has no publish-date limit, and
# in the minutes before the server's seed sync switches a new trial channel
# off, its history job records the channel's oldest uploads (three years back)
# as proxy errors. Without this they would be read here, with the home
# address's daily requests, far outside the trial's window (found 2026-12-27:
# three videos of December 2023). Videos this machine queued itself
# (queued_pc) and best channels are not affected. Unset or 0 = no limit, as
# before. A value that is not a whole number stops the worker at start.


def _env_days(name: str) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return 0
    try:
        days = int(raw)
    except ValueError:
        days = -1
    if days < 0:
        raise SystemExit(f"{name} must be a whole number of days, 0 or more")
    return days


EXTRA_PROXY_MAX_AGE_DAYS = _env_days("RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS")
'''),
    ('''def _queue_where_sql() -> str:
    if INCLUDE_PROXY_ERRORS:
        return ("(transcript_status = 'classifier_error' OR "
                f"transcript_status = '{QUEUED_PC_STATUS}' OR "
                "(transcript_status LIKE :pxprefix AND processed_at >= :pxsince)) ")
    return f"transcript_status IN ('classifier_error', '{QUEUED_PC_STATUS}') "


def _queue_params() -> dict:
    return ({"pxprefix": _PROXY_ERROR_PREFIX, "pxsince": PROXY_ERROR_SINCE}
            if INCLUDE_PROXY_ERRORS else {})
''',
     '''def _extra_proxy_limit_on() -> bool:
    return bool(INCLUDE_PROXY_ERRORS and EXTRA_CHANNELS and EXTRA_PROXY_MAX_AGE_DAYS)


def _queue_where_sql() -> str:
    if INCLUDE_PROXY_ERRORS:
        q = ("(transcript_status = 'classifier_error' OR "
             f"transcript_status = '{QUEUED_PC_STATUS}' OR "
             "(transcript_status LIKE :pxprefix AND processed_at >= :pxsince)) ")
        if _extra_proxy_limit_on():
            # a trial channel's server-side proxy failure: recent uploads only
            q += ("AND NOT (channel_name = ANY(:xtra) AND transcript_status LIKE :pxprefix "
                  "AND (publish_date IS NULL OR publish_date < :xmin)) ")
        return q
    return f"transcript_status IN ('classifier_error', '{QUEUED_PC_STATUS}') "


def _queue_params() -> dict:
    if not INCLUDE_PROXY_ERRORS:
        return {}
    params = {"pxprefix": _PROXY_ERROR_PREFIX, "pxsince": PROXY_ERROR_SINCE}
    if _extra_proxy_limit_on():
        params["xtra"] = list(EXTRA_CHANNELS)
        params["xmin"] = datetime.utcnow() - timedelta(days=EXTRA_PROXY_MAX_AGE_DAYS)
    return params
'''),
    ('''    if APIFY_MODE:
        _log(f"[recover] transcript source: APIFY actor {APIFY_YT_ACTOR} (no home-IP "''',
     '''    _log(f"[recover] trial channels: {len(EXTRA_CHANNELS)} | their proxy-failed videos: "
         + (f"only if published in the last {EXTRA_PROXY_MAX_AGE_DAYS} days"
            if _extra_proxy_limit_on() else "no publish-date limit"))
    if APIFY_MODE:
        _log(f"[recover] transcript source: APIFY actor {APIFY_YT_ACTOR} (no home-IP "'''),
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_reader(data: bytes):
    """(new bytes, problem). Only the exact file this was built for is changed."""
    now = sha(data)
    if now == READER_AFTER:
        return None, "already has the change"
    if now != READER_BEFORE:
        return None, f"is not the file this was built for (sha256 {now[:12]}...)"
    s = data.decode("utf-8")
    for old, new in EDITS:
        if s.count(old) != 1:
            return None, "a place to edit was not found exactly once"
        s = s.replace(old, new)
    out = s.encode("utf-8")
    if sha(out) != READER_AFTER:
        return None, f"the result is not the expected file (sha256 {sha(out)[:12]}...)"
    return out, None


def new_launcher(data: bytes, days: int):
    """(new bytes, problem). The setting goes right after ANCHOR, once."""
    s = data.decode("utf-8")
    if SETTING in s:
        return None, "already names the setting"
    if s.count(ANCHOR) != 1:
        return None, f"'{ANCHOR.strip()}' was not found exactly once"
    return s.replace(ANCHOR, f"{ANCHOR}{SETTING}={days} ").encode("utf-8"), None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reader", required=True)
    ap.add_argument("--launcher", required=True)
    ap.add_argument("--days", type=int, default=30)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    if a.days < 1:
        print("--days must be 1 or more")
        return 2

    reader, launcher = Path(a.reader), Path(a.launcher)
    r_new, r_problem = new_reader(reader.read_bytes())
    l_new, l_problem = new_launcher(launcher.read_bytes(), a.days)
    print(f"reader   {reader.name}: sha256 now {sha(reader.read_bytes())}")
    print(f"reader   : {'would change to ' + READER_AFTER if r_new else 'NOT changed, it ' + r_problem}")
    print(f"launcher {launcher.name}: sha256 now {sha(launcher.read_bytes())}")
    print(f"launcher : {'would change to ' + sha(l_new) + f' ({SETTING}={a.days})' if l_new else 'NOT changed, it ' + l_problem}")
    ok = bool(r_new) and bool(l_new)
    if a.check or not ok:
        print("RESULT:", "ready, nothing written" if ok else "STOP, nothing written")
        return 0 if ok else 1
    for path, data in ((reader, r_new), (launcher, l_new)):
        out = path.with_name(path.name + ".new")
        out.write_bytes(data)
        print(f"wrote {out} sha256 {sha(data)}")
    print("RESULT: two .new files written; nothing installed, nothing restarted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
