"""Re-date YouTube calls the PC worker dated at reading time (2026-12-24).

Why: the 12-21 fix (fix_youtube_call_dates_2026_12_18.py, 6,574 calls) cleaned
the stored rows and PR 151 fixed the parser on main, but the PC worker runs
its own code line (youtube-trial-channels) without PR 151. It kept sending a
zone-less publish string, the old parser returned None, and each new call was
dated the moment it was read. Example: 784071 (NVDA to $140 by end of week,
video 2026-11-24) dated 2026-12-21. Worker fix: branch youtube-date-fix-pc.

Same rule and same write as the 12-21 script (imported from it), plus:
  * a fuller dry run: how many are scored, have a 13-week row, are visible
    on the site (services.prediction_visibility.visible_where_sql), were
    written after the 12-21 fix, or in the June recovery runs;
  * calls stored EARLIER than their video are listed apart and are not
    changed (a call cannot come before its video; those need a hand look);
  * the write needs --confirm <sha256 of the id list> and --expect <count>
    from the dry run, so it changes exactly the rows that were shown;
  * one bulk UPDATE from a VALUES list (execute_values), one transaction;
  * --undo is a dry run unless --apply is given; --check is the after-check.

Usage (DATABASE_PUBLIC_URL from Railway at run time; never saved):
  python3 fix_youtube_call_dates_2026_12_24.py OUT                       # dry run
  python3 fix_youtube_call_dates_2026_12_24.py OUT --prev-backup <12-21 backup.json.gz>
  python3 fix_youtube_call_dates_2026_12_24.py OUT --apply --confirm SHA --expect N
  python3 fix_youtube_call_dates_2026_12_24.py OUT --check
  python3 fix_youtube_call_dates_2026_12_24.py OUT --undo            # dry run
  python3 fix_youtube_call_dates_2026_12_24.py OUT --undo --apply

After --apply: entry in services/record_corrections.py, then
scripts/whole_record_diff_2026_12_18.py for who enters/leaves "proven",
then the evaluator + jobs/refresh_alpha_13w.py re-score the cleared rows.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.fix_youtube_call_dates_2026_12_18 import (  # noqa: E402
    CLEARED, SCORED, TOLERANCE, _json_default, to_naive_utc, video_id, youtube_api_dates,
)

# The 12-21 re-date finished ~12:50 UTC; anything written after it is new.
LAST_FIX = datetime(2026, 12, 21, 12, 50)
EXAMPLE_ID = 784071
PCOLS = ["id", "prediction_date", "evaluation_date", "outcome", *CLEARED]
ACOLS = ["prediction_id", "forecaster_id", "alpha_13w", "stock_return", "spy_return",
         "entry_date", "window_close"]


def id_sha(ids) -> str:
    return hashlib.sha256(",".join(str(i) for i in sorted(ids)).encode()).hexdigest()


def classify(stored, published):
    """'later' / 'earlier' when more than 36 h off, else None."""
    if stored is None or published is None:
        return None
    d = to_naive_utc(stored) - published
    if abs(d) <= TOLERANCE:
        return None
    return "later" if d.total_seconds() > 0 else "earlier"


def summarize(rows: list[dict], prev_ids: set[int] | None = None) -> dict:
    later = [r for r in rows if r["kind"] == "later"]
    earlier = [r for r in rows if r["kind"] == "earlier"]
    days = sorted(r["days_off"] for r in later)

    def month(r, k):
        v = r.get(k)
        return v.strftime("%Y-%m") if v else "none"

    s = {
        "to_fix_later_than_video": len(later),
        "held_earlier_than_video": len(earlier),
        "scored": sum(1 for r in later if r["outcome"] in SCORED),
        "with_13w_row": sum(1 for r in later if r["has_13w"]),
        "visible": sum(1 for r in later if r["visible"]),
        "visible_and_scored": sum(1 for r in later if r["visible"] and r["outcome"] in SCORED),
        "written_after_12_21_fix": sum(1 for r in later if r["created_at"] and r["created_at"] > LAST_FIX),
        "written_in_june_2026": sum(1 for r in later if month(r, "created_at") == "2026-06"),
        "days_off_median": days[len(days) // 2] if days else None,
        "days_off_max": days[-1] if days else None,
        "by_created_month": dict(sorted(Counter(month(r, "created_at") for r in later).items())),
        "by_stored_month": dict(sorted(Counter(month(r, "stored_date") for r in later).items())),
        "by_outcome": dict(Counter(r["outcome"] or "none" for r in later).most_common()),
        "by_generating_model": dict(Counter(r["generating_model"] or "none" for r in later).most_common(10)),
        "top_forecasters": [{"id": k[0], "name": k[1], "calls": n} for k, n in
                            Counter((r["forecaster_id"], r["forecaster"]) for r in later).most_common(20)],
    }
    if prev_ids is not None:
        s["also_redated_on_12_21"] = sum(1 for r in later if r["id"] in prev_ids)
    return s


def fetch(cur, use_api: bool):
    from services.prediction_visibility import visible_where_sql
    cur.execute(f"""
        SELECT p.id, p.forecaster_id, f.name, p.ticker, p.direction, p.prediction_date,
               p.window_days, p.outcome, p.transcript_video_id, p.source_url, p.created_at,
               to_jsonb(p) ->> 'generating_model', {visible_where_sql('p')} AS visible,
               EXISTS (SELECT 1 FROM prediction_alpha_13w a WHERE a.prediction_id = p.id) AS has_13w
        FROM predictions p LEFT JOIN forecasters f ON f.id = p.forecaster_id
        WHERE (p.source_type = 'youtube' OR p.source_url ILIKE '%%youtu%%')
    """)
    calls = cur.fetchall()
    vids = {c[0]: video_id(c[8], c[9]) for c in calls}
    ids = sorted({v for v in vids.values() if v})
    published: dict[str, datetime] = {}
    for i in range(0, len(ids), 5000):
        cur.execute("SELECT youtube_video_id, publish_date FROM youtube_videos "
                    "WHERE youtube_video_id = ANY(%s) AND publish_date IS NOT NULL", [ids[i:i + 5000]])
        published.update({r[0]: to_naive_utc(r[1]) for r in cur.fetchall()})
    missing = [v for v in ids if v not in published]
    if missing and use_api and os.environ.get("YOUTUBE_API_KEY"):
        published.update(youtube_api_dates(missing, os.environ["YOUTUBE_API_KEY"]))
    rows = []
    for c in calls:
        pub = published.get(vids[c[0]] or "")
        kind = classify(c[5], pub)
        if not kind:
            continue
        rows.append({"id": c[0], "forecaster_id": c[1], "forecaster": c[2], "ticker": c[3],
                     "direction": c[4], "stored_date": to_naive_utc(c[5]), "published": pub,
                     "days_off": round((to_naive_utc(c[5]) - pub).total_seconds() / 86400, 1),
                     "window_days": c[6], "outcome": c[7], "video_id": vids[c[0]],
                     "created_at": to_naive_utc(c[10]), "generating_model": c[11],
                     "visible": bool(c[12]), "has_13w": bool(c[13]), "kind": kind})
    meta = {"youtube_calls": len(calls), "videos": len(ids),
            "videos_without_publish_date": len(ids) - len(published)}
    return rows, meta


def write_csv(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["id"])
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--confirm", help="sha256 of the id list printed by the dry run")
    ap.add_argument("--expect", type=int, help="number of calls printed by the dry run")
    ap.add_argument("--undo", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--api", action="store_true", help="ask the YouTube API for videos missing a date")
    ap.add_argument("--prev-backup", help="12-21 backup.json.gz, to count calls re-dated twice")
    a = ap.parse_args(argv)
    os.makedirs(a.out_dir, exist_ok=True)
    backup = os.path.join(a.out_dir, "backup.json.gz")

    import psycopg2
    from psycopg2.extras import execute_values
    conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
    cur = conn.cursor()

    if a.undo:
        with gzip.open(backup, "rt") as f:
            b = json.load(f)
        print(f"undo would put back {len(b['predictions'])} calls and "
              f"{len(b['alpha'])} 13-week rows (backup made {b['made']})")
        if not a.apply:
            print("dry run: nothing written (add --apply to undo)")
            return 0
        cols = [c for c in b["prediction_columns"] if c != "id"]
        execute_values(cur, f"""
            UPDATE predictions p SET {', '.join(f'{c} = v.{c}' for c in cols)}
            FROM (VALUES %s) AS v(id, {', '.join(cols)}) WHERE p.id = v.id
        """, [[r["id"], *[r[c] for c in cols]] for r in b["predictions"]],
            template="(%s::int, %s::timestamp, %s::timestamp, %s::text, %s::float8, %s::float8, "
                     "%s::float8, %s::float8, %s::float8, %s::timestamp, %s::text)")
        acols = b["alpha_columns"]
        if b["alpha"]:
            execute_values(cur, f"INSERT INTO prediction_alpha_13w ({', '.join(acols)}) VALUES %s "
                                "ON CONFLICT (prediction_id) DO NOTHING",
                           [[r[c] for c in acols] for r in b["alpha"]])
        conn.commit()
        print(f"undone: {len(b['predictions'])} calls, {len(b['alpha'])} 13-week rows put back")
        return 0

    prev_ids = None
    if a.prev_backup:
        with gzip.open(a.prev_backup, "rt") as f:
            prev_ids = {r["id"] for r in json.load(f)["predictions"]}

    rows, meta = fetch(cur, a.api)
    later = [r for r in rows if r["kind"] == "later"]
    fix_ids = sorted(r["id"] for r in later)
    sha = id_sha(fix_ids)

    if a.check:
        with gzip.open(backup, "rt") as f:
            touched = {r["id"] for r in json.load(f)["predictions"]}
        left = [i for i in fix_ids if i in touched]
        print(json.dumps({"backed_up_calls": len(touched), "still_misdated_of_those": len(left),
                          "misdated_now_overall": len(fix_ids)}, indent=2))
        return 0 if not left else 1

    summary = {**meta, **summarize(rows, prev_ids), "id_list_sha256": sha}
    ex = next((r for r in rows if r["id"] == EXAMPLE_ID), None)
    summary["example_784071"] = (
        {k: ex[k] for k in ("stored_date", "published", "days_off", "kind", "visible", "outcome")}
        if ex else "not misdated (or not found)")
    write_csv(os.path.join(a.out_dir, "misdated_calls.csv"), later)
    write_csv(os.path.join(a.out_dir, "held_earlier_than_video.csv"),
              [r for r in rows if r["kind"] == "earlier"])
    write_csv(os.path.join(a.out_dir, "sample20.csv"),
              random.Random(20261224).sample(later, min(20, len(later))))
    with open(os.path.join(a.out_dir, "ids.txt"), "w") as f:
        f.write("\n".join(str(i) for i in fix_ids))
    with open(os.path.join(a.out_dir, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2, default=_json_default)
    print(json.dumps(summary, indent=2, default=_json_default))

    if not a.apply:
        print(f"dry run: nothing written. To apply: --apply --confirm {sha} --expect {len(fix_ids)}")
        return 0
    if a.confirm != sha or a.expect != len(fix_ids):
        print(f"refused: the list changed since the dry run (now {len(fix_ids)} calls, sha {sha})")
        return 2
    if not fix_ids:
        print("nothing to fix")
        return 0

    cur.execute(f"SELECT {', '.join(PCOLS)} FROM predictions WHERE id = ANY(%s)", [fix_ids])
    prows = [dict(zip(PCOLS, r)) for r in cur.fetchall()]
    cur.execute(f"SELECT {', '.join(ACOLS)} FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)",
                [fix_ids])
    arows = [dict(zip(ACOLS, r)) for r in cur.fetchall()]
    with gzip.open(backup, "wt") as f:
        json.dump({"made": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), "id_list_sha256": sha,
                   "prediction_columns": PCOLS, "predictions": prows,
                   "alpha_columns": ACOLS, "alpha": arows}, f, default=_json_default)
    print(f"backup: {backup} ({len(prows)} calls, {len(arows)} 13-week rows)")

    scored_sql = "(" + ", ".join(f"'{o}'" for o in SCORED) + ")"   # fixed constants
    execute_values(cur, f"""
        UPDATE predictions p SET
            prediction_date = v.pub,
            evaluation_date = v.pub + make_interval(days => COALESCE(p.window_days, 30)),
            outcome = CASE WHEN p.outcome IN {scored_sql} THEN 'pending' ELSE p.outcome END,
            {", ".join(f"{c} = NULL" for c in CLEARED)}
        FROM (VALUES %s) AS v(id, pub) WHERE p.id = v.id
    """, [(r["id"], r["published"]) for r in later], template="(%s::int, %s::timestamp)",
        page_size=1000)
    cur.execute("DELETE FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)", [fix_ids])
    conn.commit()
    print(f"applied: {len(fix_ids)} calls re-dated, {len(arows)} 13-week rows cleared")
    return 0


if __name__ == "__main__":
    sys.exit(main())
