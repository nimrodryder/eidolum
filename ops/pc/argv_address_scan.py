#!/usr/bin/env python3
"""Is a database address sitting in any process's arguments? Yes or no only.

Reads /proc/PID/cmdline of every process it may read and prints, for each one
that holds a tell-tale text, its id, its program name and WHICH text matched.
It never prints, keeps or writes any part of the arguments. Exit 0 when no
process matches, 1 when at least one does.

  python3 argv_address_scan.py
"""
import glob
import os
import sys

TEXTS = (b"RECOVERY_DATABASE_URL=", b"DATABASE_URL=", b"postgresql://", b"postgres://")


def scan(proc_root="/proc", me=None):
    me = os.getpid() if me is None else me
    hits = []
    for path in sorted(glob.glob(f"{proc_root}/[0-9]*/cmdline")):
        pid = int(path.split("/")[-2])
        if pid == me:
            continue
        try:
            with open(path, "rb") as fh:
                data = fh.read()
            with open(path.replace("cmdline", "comm"), encoding="utf-8") as fh:
                comm = fh.read().strip()
        except OSError:
            continue
        found = [t.decode() for t in TEXTS if t in data]
        if found:
            hits.append((pid, comm, found))
    return hits


def main() -> int:
    hits = scan()
    for pid, comm, found in hits:
        print(f"YES pid {pid} ({comm}): arguments hold {', '.join(found)}")
    print(f"processes with a database address in their arguments: {len(hits)}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
