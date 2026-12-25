"""Put the X "no stated time = not scored" change on the PC's own code copy.

The PC runs X intake (scripts/x_scout.py, scripts/x_ingest.py) from its own
tree, ~/quantanalytics, not from this repo. This copies the three changed
files from a checkout of this branch into that tree, but only when each PC
file is still byte-identical to main before the change (sha256 below). If a
PC file differs, nothing is copied and the script names the file.

  python3 patch_pc_x_no_stated_time.py SRC_TREE ~/quantanalytics            # dry run
  python3 patch_pc_x_no_stated_time.py SRC_TREE ~/quantanalytics --apply    # backup + copy + compile
  python3 patch_pc_x_no_stated_time.py SRC_TREE ~/quantanalytics --undo BACKUP_DIR

SRC_TREE is a checkout of the branch that carries the change. Running jobs
keep the old code until they start again. X_SCORE_ONLY_STATED_TIME=0 in the
job's environment turns the rule off.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import py_compile
import shutil
import sys
from datetime import datetime, timezone

# sha256 of each file on main before the change (main 0087d25).
BEFORE = {
    "backend/jobs/x_scraper.py": "57e5997ba71bac9c8c27834d3cbbd0fe267331141f1c3543be216c2d5190296b",
    "backend/scripts/x_ingest.py": "461b2c2ebd5ef4f9fa0b1beebc16cf69dff6bb77a2a110def38ffa001f2d5c6d",
    "backend/scripts/x_scout.py": "4bcb49e9833544fb1a1d3b5c0808d710c6c2ebfd3f1a9faacc400b76a11e043b",
}
MARK = "X_SCORE_ONLY_STATED_TIME"


def sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def plan(src: str, dst: str) -> tuple[list[str], list[str], list[str]]:
    """Return (to_copy, already_done, problems)."""
    to_copy, done, problems = [], [], []
    for rel, before in BEFORE.items():
        s, d = os.path.join(src, rel), os.path.join(dst, rel)
        if not os.path.isfile(s):
            problems.append(f"missing in source: {rel}")
            continue
        if not os.path.isfile(d):
            problems.append(f"missing on PC: {rel}")
            continue
        if sha(d) == sha(s):
            done.append(rel)
        elif sha(d) == before:
            to_copy.append(rel)
        else:
            problems.append(f"PC file differs from main before the change: {rel}")
    src_scraper = os.path.join(src, "backend/jobs/x_scraper.py")
    if os.path.isfile(src_scraper) and MARK not in open(src_scraper).read():
        problems.append("source tree does not carry the change")
    return to_copy, done, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("tree")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", metavar="BACKUP_DIR")
    a = ap.parse_args()
    src, dst = os.path.expanduser(a.src), os.path.expanduser(a.tree)

    if a.undo:
        bdir = os.path.expanduser(a.undo)
        for rel in BEFORE:
            b = os.path.join(bdir, rel)
            if os.path.isfile(b):
                print(f"restore {rel}")
                if a.apply:
                    shutil.copy2(b, os.path.join(dst, rel))
        if not a.apply:
            print("(dry run: add --apply to restore)")
        return 0

    to_copy, done, problems = plan(src, dst)
    for rel in done:
        print(f"already changed: {rel}")
    for p in problems:
        print(f"STOP: {p}")
    if problems:
        return 2
    print(f"{len(to_copy)} file(s) to copy")
    for rel in to_copy:
        print(f"  {rel}")
    if not a.apply or not to_copy:
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bdir = os.path.expanduser(f"~/eidolum-ops/backup_x_no_stated_time_{stamp}")
    for rel in to_copy:
        d = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(os.path.join(bdir, rel)), exist_ok=True)
        shutil.copy2(d, os.path.join(bdir, rel))
    for rel in to_copy:
        shutil.copy2(os.path.join(src, rel), os.path.join(dst, rel))
        py_compile.compile(os.path.join(dst, rel), doraise=True)
    print(f"backup: {bdir}")
    print(f"undo:   python3 {os.path.abspath(sys.argv[0])} {a.src} {a.tree} --undo {bdir} --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
