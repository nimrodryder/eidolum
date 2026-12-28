#!/usr/bin/env python3
"""Put the hourly caption-time check's last result where the daily health
email can read it: one row of the config table, key evidence_hourly_last.

Run on the collection machine after evidence_hourly.py, under the command
that provides the database address in the environment (DATABASE_PUBLIC_URL,
else DATABASE_URL). One small upsert, nothing else is read or changed. The
address is never printed. Exit 0 when written, 1 when not.

  python3 backend/scripts/evidence_report.py --json PATH [--dry-run]

--dry-run writes nothing but does everything else the real run does: it
needs the same address and opens the same connection (read only, SELECT 1),
so a command that cannot reach the database fails here and not every hour
afterwards. An address that only works inside the hosting network is
refused with a plain message in both modes.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from urllib.parse import urlsplit

CONFIG_KEY = "evidence_hourly_last"
KEEP = ("at", "hours", "read", "with_times", "missing", "missing_n", "held", "problem", "reader",
        "arguments")


def build_value(result: dict, now: datetime | None = None) -> str:
    """The JSON stored in the row: the check's own fields plus the time the
    row was written (so a check that stopped reporting shows as old)."""
    now = now or datetime.now(timezone.utc)
    row = {k: result.get(k) for k in KEEP}
    row["reported_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps(row, ensure_ascii=False)


INTERNAL_SUFFIXES = (".railway.internal", ".internal")


def pick_address(env=None) -> tuple[str | None, str | None]:
    """(address, problem). The public address wins. An address whose host
    exists only inside the hosting network cannot be reached from the
    collection machine, so it is refused instead of timing out each hour.
    The problem text never holds the address or its host."""
    env = os.environ if env is None else env
    public = (env.get("DATABASE_PUBLIC_URL") or "").strip()
    url = public or (env.get("DATABASE_URL") or "").strip()
    if not url:
        return None, "no database address in the environment"
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return None, "the database address cannot be read"
    if host.endswith(INTERNAL_SUFFIXES):
        which = "DATABASE_PUBLIC_URL" if public else "DATABASE_URL (there is no DATABASE_PUBLIC_URL)"
        return None, (f"{which} is an address inside the hosting network, not reachable "
                      "from this machine; run under the command that provides the public one")
    return url, None


def _connect(url):
    import psycopg2
    return psycopg2.connect(url, connect_timeout=20)


def main(argv=None, connect=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        with open(os.path.expanduser(a.json), encoding="utf-8") as fh:
            value = build_value(json.load(fh))
    except (OSError, ValueError) as e:
        print(f"[evidence-report] cannot read the result file: {type(e).__name__}", flush=True)
        return 1
    url, problem = pick_address()
    if problem:
        print(f"[evidence-report] not written: {problem}", flush=True)
        return 1
    connect = connect or _connect
    if a.dry_run:
        try:
            conn = connect(url)
            try:
                with conn, conn.cursor() as cur:
                    cur.execute("SET default_transaction_read_only = on")
                    cur.execute("SET statement_timeout = '15s'")
                    cur.execute("SELECT 1")
                    cur.fetchone()
            finally:
                conn.close()
        except Exception as e:  # the address may be inside the message: name only
            print(f"[evidence-report] dry run FAILED, the database did not answer: "
                  f"{type(e).__name__}", flush=True)
            return 1
        print(f"[evidence-report] dry run, the database answered, would store {len(value)} "
              f"characters under config key {CONFIG_KEY}", flush=True)
        return 0
    try:
        conn = connect(url)
        try:
            with conn, conn.cursor() as cur:
                cur.execute("SET statement_timeout = '15s'")
                cur.execute(
                    "INSERT INTO config (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    (CONFIG_KEY, value))
        finally:
            conn.close()
    except Exception as e:  # the address may be inside the message: name only
        print(f"[evidence-report] not written: {type(e).__name__}", flush=True)
        return 1
    print(f"[evidence-report] stored under config key {CONFIG_KEY}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
