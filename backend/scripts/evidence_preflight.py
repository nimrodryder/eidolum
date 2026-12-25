#!/usr/bin/env python3
"""Run by the launcher before a video reader starts. Exit 0 = may start.

The owner's rule (2026-12-25): video collection must not be able to run
without the time-keeping. This check lives outside the reader process, so a
reader file that was replaced, restored or updated without the gate cannot
start quietly:

  - EVIDENCE_DIR is set and can be written;
  - youtube_channel_monitor.py carries the gate in _process_one_video and
    _record_processed_video;
  - each reader script named with --reader carries its own gate lines and
    its own start check;
  - with --need-share, YT_SHARE_DIR is set (the PC shares its address with
    another YouTube fetch).

Reads files only. No database, no network. Prints one line and exits 78
(configuration error) when the reader may not start.

  python3 backend/scripts/evidence_preflight.py \
      --reader backend/scripts/cc_recover_classifier_errors.py --need-share
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

EXIT_REFUSED = 78
# What a reader script that fetches transcripts itself must contain.
READER_MARKS = ("evidence_files.require_ready(", "evidence_files.times_kept(::3")
SHARE_MARKS = ("yt_share.take_turn(::2",)


def check(readers, need_share: bool) -> str | None:
    """None when everything is in place, else the reason."""
    try:
        from jobs import evidence_files
    except Exception as e:
        return f"jobs/evidence_files.py cannot be loaded ({type(e).__name__}: {e})"
    if not evidence_files.gate_on():
        return (f"{evidence_files.ENV_GATE}=off is set. The launcher does not start a "
                f"video reader with the gate off.")
    try:
        evidence_files.require_ready("launcher")
        for path in readers:
            marks = READER_MARKS + (SHARE_MARKS if need_share else ())
            evidence_files.require_ready("launcher", own_source=path, own_marks=marks,
                                         check_reader_code=False)
    except evidence_files.EvidenceNotReady as e:
        return str(e)
    if need_share:
        try:
            from jobs import yt_share
        except Exception as e:
            return f"jobs/yt_share.py cannot be loaded ({type(e).__name__}: {e})"
        if yt_share.share_dir() is None:
            return f"{yt_share.ENV_DIR} is not set (this address is shared with another fetch)"
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reader", action="append", default=[])
    ap.add_argument("--need-share", action="store_true")
    a = ap.parse_args(argv)
    why = check(a.reader, a.need_share)
    if why:
        print(f"[evidence-preflight] REFUSED: video collection does not start. {why}", flush=True)
        return EXIT_REFUSED
    print("[evidence-preflight] ok: caption times will be kept", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
