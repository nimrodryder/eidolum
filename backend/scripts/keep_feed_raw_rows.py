"""Keep the raw rows of the analyst-ratings feed as files, before they expire.

The feed job (jobs/analyst_feed.py) buys rating rows from an actor, keeps a
few fields of the rows it accepts and throws the rest away: the previous
target, the previous rating, the analyst's name as its own field, and every
row it skips (non-US, non-USD, same-day repeats). The seller's platform keeps
each run's full output for a limited time only. This script copies that
output to files while it is still there.

It buys nothing: it never starts the actor. It lists the runs that already
happened and downloads what each one returned. It reads no database.

    EVIDENCE_DIR=~/eidolum-ops/evidence python scripts/keep_feed_raw_rows.py
    ... --dry-run        list what would be saved, write nothing
    ... --limit 50       how many of the newest runs to look at (default 50)

Layout under EVIDENCE_DIR:
  analyst_feed_raw/<run start, UTC>_<run id>.jsonl.gz
      line 1  {"_header": true, run id, start, finish, status, the run's
               input (which tells the daily feed from a ticker history run),
               row count, sha256 of the rows}
      then    one line per row, exactly as returned
A run that is already saved is never downloaded or written again.

Needs APIFY_API_TOKEN (the same one the collectors use) and EVIDENCE_DIR.
Cost: a few storage reads per new run, listed at $0.0004 per 1,000 reads.
"""
import argparse
import gzip
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import httpx

from jobs import evidence_files as ef
from jobs.analyst_feed import ACTOR, APIFY, _apify_headers

SUBDIR = "analyst_feed_raw"
TAG = "[feed-raw]"


def list_runs(limit: int) -> list[dict]:
    r = httpx.get(f"{APIFY}/acts/{ACTOR}/runs", headers=_apify_headers(),
                  params={"desc": 1, "limit": int(limit)}, timeout=30)
    r.raise_for_status()
    return (r.json().get("data") or {}).get("items") or []


def fetch_rows(dataset_id: str) -> list:
    r = httpx.get(f"{APIFY}/datasets/{dataset_id}/items", headers=_apify_headers(),
                  params={"format": "json", "clean": 0}, timeout=120)
    r.raise_for_status()
    rows = r.json()
    if not isinstance(rows, list):
        raise RuntimeError(f"unexpected dataset output: {str(rows)[:200]}")
    return rows


def fetch_input(store_id: str):
    """What the run was asked for. Best effort: None when it cannot be read."""
    if not store_id:
        return None
    try:
        r = httpx.get(f"{APIFY}/key-value-stores/{store_id}/records/INPUT",
                      headers=_apify_headers(), timeout=30)
        if r.status_code != 200:
            return None
        return r.json()
    except Exception:
        return None


def _name(run: dict) -> str:
    started = "".join(c for c in str(run.get("startedAt") or "unknown") if c.isalnum())[:15]
    return f"{started}_{run['id']}.jsonl.gz"


def already_saved(folder: Path, run_id: str) -> bool:
    return folder.exists() and any(folder.glob(f"*_{run_id}.jsonl.gz"))


def hit_row_cap(rows: list, run_input) -> bool:
    """True when the run returned exactly as many rows as it was allowed to.

    Such a run was probably cut at the cap, so that day's rows may be
    incomplete. The file cannot hold rows the run never returned; the flag
    only makes the cut visible.
    """
    try:
        cap = int((run_input or {}).get("maxItems") or 0)
    except (TypeError, ValueError, AttributeError):
        return False
    return cap > 0 and len(rows) >= cap


def save_run(folder: Path, run: dict, rows: list, run_input) -> Path:
    body = [json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows]
    header = {
        "_header": True,
        "run_id": run["id"],
        "actor": ACTOR,
        "started_at": run.get("startedAt"),
        "finished_at": run.get("finishedAt"),
        "status": run.get("status"),
        "input": run_input,
        "rows": len(rows),
        "hit_row_cap": hit_row_cap(rows, run_input),
        "rows_sha256": hashlib.sha256("\n".join(body).encode("utf-8")).hexdigest(),
        "saved_at": ef._now_iso(),
    }
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / _name(run)
    tmp = target.with_name(target.name + f".tmp{os.getpid()}")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(header, ensure_ascii=False) + "\n")
        for line in body:
            fh.write(line + "\n")
    os.replace(tmp, target)
    return target


def run(limit: int = 50, dry_run: bool = False) -> dict:
    base = ef.evidence_dir()
    if base is None:
        return {"status": "off", "reason": f"{ef.ENV_DIR} not set"}
    folder = base / SUBDIR
    out = {"status": "ok", "seen": 0, "saved": [], "already": 0, "not_finished": 0,
           "failed": [], "hit_row_cap": [], "dry_run": bool(dry_run), "folder": str(folder)}
    for r in list_runs(limit):
        out["seen"] += 1
        if r.get("status") != "SUCCEEDED":
            out["not_finished"] += 1
            continue
        if already_saved(folder, r["id"]):
            out["already"] += 1
            continue
        if dry_run:
            out["saved"].append({"run_id": r["id"], "started_at": r.get("startedAt"), "rows": None})
            continue
        try:
            rows = fetch_rows(r["defaultDatasetId"])
            run_input = fetch_input(r.get("defaultKeyValueStoreId"))
            path = save_run(folder, r, rows, run_input)
            capped = hit_row_cap(rows, run_input)
            if capped:
                out["hit_row_cap"].append(r["id"])
            out["saved"].append({"run_id": r["id"], "started_at": r.get("startedAt"),
                                 "rows": len(rows), "hit_row_cap": capped, "file": path.name})
        except Exception as e:          # one bad run must not stop the others
            out["failed"].append({"run_id": r.get("id"), "error": f"{type(e).__name__}: {str(e)[:160]}"})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    try:
        res = run(limit=args.limit, dry_run=args.dry_run)
    except Exception as e:
        print(f"{TAG} " + json.dumps({"status": "error", "error": f"{type(e).__name__}: {str(e)[:200]}"}), flush=True)
        return 1
    print(f"{TAG} " + json.dumps(res, ensure_ascii=False), flush=True)
    return 0 if res["status"] == "ok" and not res["failed"] else (0 if res["status"] == "off" else 1)


if __name__ == "__main__":
    sys.exit(main())
