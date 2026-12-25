#!/usr/bin/env python3
"""Put the hourly caption-time check's last result where the daily health
email can read it: one row of the config table, key evidence_hourly_last.

Run on the collection machine after evidence_hourly.py, under the command
that provides the database address in the environment (DATABASE_PUBLIC_URL,
else DATABASE_URL). One small upsert, nothing else is read or changed. The
address is never printed. Exit 0 when written, 1 when not.

  python3 backend/scripts/evidence_report.py --json PATH [--dry-run]
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

CONFIG_KEY = "evidence_hourly_last"
KEEP = ("at", "hours", "read", "with_times", "missing", "missing_n", "held", "problem", "reader")


def build_value(result: dict, now: datetime | None = None) -> str:
    """The JSON stored in the row: the check's own fields plus the time the
    row was written (so a check that stopped reporting shows as old)."""
    now = now or datetime.now(timezone.utc)
    row = {k: result.get(k) for k in KEEP}
    row["reported_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps(row, ensure_ascii=False)


def main(argv=None) -> int:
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
    if a.dry_run:
        print(f"[evidence-report] dry run, would store {len(value)} characters "
              f"under config key {CONFIG_KEY}", flush=True)
        return 0
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        print("[evidence-report] no database address in the environment", flush=True)
        return 1
    try:
        import psycopg2
        conn = psycopg2.connect(url, connect_timeout=20)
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
