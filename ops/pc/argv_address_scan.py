#!/usr/bin/env python3
"""Is a database address sitting in any process's arguments? Yes or no only.

Reads /proc/PID/cmdline of every process it may read and prints, for each one
whose arguments hold a database address, its id, its program name and whether
the address carries a password. It never prints, keeps or writes any part of
the arguments. Exit 0 when no process matches, 1 when at least one does.

What counts: the text of an address itself (postgres:// or postgresql://,
with or without a driver name). A variable's NAME alone does not count:
DATABASE_URL="$DATABASE_PUBLIC_URL" inside single quotes holds no address
(false alarm of 2026-12-27, when the bare text DATABASE_URL= was flagged).

  python3 argv_address_scan.py
"""
import glob
import os
import re
import sys

# The same two patterns as backend/scripts/evidence_hourly.py (a test keeps
# them equal).
ADDRESS = re.compile(rb"postgres(?:ql)?(?:\+\w+)?://[^\s\0'\"$]")
ADDRESS_WITH_PASSWORD = re.compile(rb"postgres(?:ql)?(?:\+\w+)?://[^\s\0/@:]+:[^\s\0/@]+@")


def scan(proc_root="/proc", me=None):
    """[(pid, program name, has_password)] for processes that hold an address."""
    me = os.getpid() if me is None else me
    hits = []
    for path in sorted(glob.glob(f"{proc_root}/[0-9]*/cmdline")):
        pid = int(path.split("/")[-2])
        if pid == me:
            continue
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        if not ADDRESS.search(data):
            continue
        try:
            with open(path.replace("cmdline", "comm"), encoding="utf-8", errors="replace") as fh:
                comm = fh.read().strip()
        except OSError:
            comm = "?"
        hits.append((pid, comm, bool(ADDRESS_WITH_PASSWORD.search(data))))
    return hits


def main() -> int:
    hits = scan()
    for pid, comm, has_password in hits:
        print(f"YES pid {pid} ({comm}): arguments hold a database address"
              f"{' WITH a password' if has_password else ', no password in it'}")
    print(f"processes with a database address in their arguments: {len(hits)}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
