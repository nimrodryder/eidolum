#!/usr/bin/env python3
"""Copy the PC collectors' state files into the config table, so the server
copies (jobs/server_collectors.py) carry on exactly where the PC stopped.

Run once on the PC (WSL), when it is back on, before or right after a server
collector is switched on. Dry run by default; --commit writes.

    DATABASE_PUBLIC_URL=... python3 scripts/server_state_push.py            # show
    DATABASE_PUBLIC_URL=... python3 scripts/server_state_push.py --commit   # write

What it copies (only files that exist):
  x_scout           ~/quantanalytics/.x_scout_state.json   (all 94 accounts, last scans)
                    ~/eidolum-ops/x_account_tiers.json      (daily / rotate / skip)
  prediction_judge  ~/eidolum-ops/prediction_judge/state.json, enforce_snapshot.jsonl
                    (the cursor, and the undo list for --revert)
  free_sources      ~/eidolum-ops/free_sources/*_state.json (feeds seen, Bluesky accounts)

The server reads these under the same names on its next run. Server files that
already exist are replaced only with --commit.
"""
import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from jobs import server_collectors as sc  # noqa: E402

HOME = Path(os.path.expanduser("~"))
PLAN = {
    "x_scout": {"quantanalytics/.x_scout_state.json": HOME / "quantanalytics/.x_scout_state.json",
                "eidolum-ops/x_account_tiers.json": HOME / "eidolum-ops/x_account_tiers.json"},
    "prediction_judge": {
        "eidolum-ops/prediction_judge/state.json": HOME / "eidolum-ops/prediction_judge/state.json",
        "eidolum-ops/prediction_judge/enforce_snapshot.jsonl":
            HOME / "eidolum-ops/prediction_judge/enforce_snapshot.jsonl"},
    "free_sources": {f"eidolum-ops/free_sources/{p.name}": p
                     for p in sorted((HOME / "eidolum-ops/free_sources").glob("*_state.json"))},
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--commit", action="store_true")
    args = ap.parse_args(argv)
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    url = os.environ.get("DATABASE_PUBLIC_URL", "").strip()
    if not url:
        raise SystemExit("set DATABASE_PUBLIC_URL")
    db = sessionmaker(bind=create_engine(url.replace("postgres://", "postgresql://", 1)))()
    try:
        for job, files in PLAN.items():
            names = []
            for rel, src in files.items():
                if not src.is_file():
                    print(f"  {job}: {src} missing, skipped")
                    continue
                body = src.read_text(encoding="utf-8")
                had = sc.kv_get(db, sc._file_key(job, rel)) is not None
                print(f"  {job}: {rel} ({len(body)} bytes){' replaces server copy' if had else ''}")
                if args.commit:
                    sc.kv_set(db, sc._file_key(job, rel), body)
                names.append(rel)
            if args.commit and names:
                import json
                old = json.loads(sc.kv_get(db, sc._index_key(job)) or "[]")
                sc.kv_set(db, sc._index_key(job), json.dumps(sorted(set(old) | set(names))))
        if args.commit:
            db.commit()
            print("written")
        else:
            print("dry run: nothing written (add --commit)")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
