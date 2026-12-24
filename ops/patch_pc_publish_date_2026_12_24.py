"""Patch the live PC worker tree so YouTube calls get the video's publish day.

The PC tree (~/quantanalytics, an old local 'main', 6195e390 on 12-24 plus
local edits) is not any GitHub branch, so a checkout would throw away its
local changes. This script changes only three spots, with backups:

  backend/jobs/youtube_channel_monitor.py  _parse_publish_date -> reads the
  backend/jobs/youtube_backfill.py         zone-less ISO form too (PR 151)
  backend/scripts/cc_recover_classifier_errors.py  publish string sent as
                                           "%Y-%m-%dT%H:%M:%SZ" (ed9ba2c)

Either change alone fixes the bug; both together are belt and braces.

  python3 patch_pc_publish_date_2026_12_24.py ~/quantanalytics            # dry run: show what changes
  python3 patch_pc_publish_date_2026_12_24.py ~/quantanalytics --apply    # backup + write + self-check
  python3 patch_pc_publish_date_2026_12_24.py ~/quantanalytics --undo BACKUP_DIR

The running worker keeps the old code until it restarts (ensure.sh brings it
back within 15 min after a clean stop).
"""
from __future__ import annotations

import argparse
import difflib
import os
import py_compile
import re
import shutil
import sys
from datetime import datetime, timezone

NEW_PARSER = '''def _parse_publish_date(s):
    """A video's publish time as naive UTC, or None. Reads "...Z", an offset,
    the zone-less form datetime.isoformat() gives, a bare date, or a datetime
    (patched 2026-12-24: the zone-less form used to give None, and the call
    was then dated at reading time)."""
    from datetime import datetime as _dt, timezone as _tz
    if not s:
        return None
    if isinstance(s, _dt):
        d = s
    else:
        t = str(s).strip()
        if t.endswith("Z"):
            t = t[:-1] + "+00:00"
        try:
            d = _dt.fromisoformat(t)
        except ValueError:
            return None
    if d.tzinfo is not None:
        d = d.astimezone(_tz.utc).replace(tzinfo=None)
    return d
'''
# old parser: "def _parse_publish_date(...)" up to the first line that is exactly "    return None"
OLD_PARSER = re.compile(r"def _parse_publish_date\(s(?:: str)?\):\n(?:.*\n)*?    return None\n")
OLD_PUB = 'm["publish"].isoformat() if m["publish"] else ""'
NEW_PUB = 'm["publish"].strftime("%Y-%m-%dT%H:%M:%SZ") if m["publish"] else ""'
FILES = {
    "backend/jobs/youtube_channel_monitor.py": "parser",
    "backend/jobs/youtube_backfill.py": "parser",
    "backend/scripts/cc_recover_classifier_errors.py": "pub",
}


def patched(text: str, kind: str) -> tuple[str, int]:
    if kind == "parser":
        if "fromisoformat(t)" in text and "def _parse_publish_date" in text:
            return text, 0                                 # already the new parser
        return OLD_PARSER.subn(lambda _m: NEW_PARSER, text, count=1)
    return text.replace(OLD_PUB, NEW_PUB), text.count(OLD_PUB)


def self_check(src: str) -> None:
    ns: dict = {}
    exec(NEW_PARSER, ns)
    f = ns["_parse_publish_date"]
    pub = datetime(2026, 11, 24, 18, 33, 14)
    assert f(pub.isoformat()) == pub
    assert f(pub.strftime("%Y-%m-%dT%H:%M:%SZ")) == pub
    assert f("2026-11-24T20:33:14+02:00") == pub
    assert f("") is None and f("garbage") is None
    assert "def _parse_publish_date(s):" in src


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo")
    a = ap.parse_args(argv)
    tree = os.path.expanduser(a.tree)

    if a.undo:
        for rel in FILES:
            b = os.path.join(a.undo, rel)
            if os.path.exists(b):
                shutil.copy2(b, os.path.join(tree, rel))
                print(f"restored {rel}")
        return 0

    changes = {}
    for rel, kind in FILES.items():
        p = os.path.join(tree, rel)
        if not os.path.exists(p):
            print(f"missing (skipped): {rel}")
            continue
        old = open(p).read()
        new, n = patched(old, kind)
        print(f"{rel}: {n} change(s)")
        if n:
            changes[rel] = (old, new)
            sys.stdout.writelines(difflib.unified_diff(
                old.splitlines(True), new.splitlines(True), rel, rel + " (patched)", n=1))
    if not changes:
        print("nothing to change")
        return 0
    if not a.apply:
        print("dry run: nothing written (add --apply)")
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bdir = os.path.expanduser(f"~/eidolum-ops/backup_publish_date_{stamp}")
    for rel, (old, new) in changes.items():
        os.makedirs(os.path.dirname(os.path.join(bdir, rel)), exist_ok=True)
        shutil.copy2(os.path.join(tree, rel), os.path.join(bdir, rel))
    for rel, (old, new) in changes.items():
        p = os.path.join(tree, rel)
        with open(p, "w") as f:
            f.write(new)
        py_compile.compile(p, doraise=True)
        if FILES[rel] == "parser":
            self_check(new)
    print(f"applied; backup {bdir}")
    print(f"undo: python3 {sys.argv[0]} {a.tree} --undo {bdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
