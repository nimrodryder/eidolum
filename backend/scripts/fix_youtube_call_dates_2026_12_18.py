"""Re-date YouTube calls to the day their video came out (2026-12-18).

Why: the recovery worker (scripts/cc_recover_classifier_errors.py) passed the
video's publish time as a zone-less ISO string, the parser in
jobs/youtube_channel_monitor.py did not read that form, and the call was
dated "now", the moment it was processed. Found on Parkev Tatevosian: a
batch of ~80 calls dated 2026-05-19..21 whose videos were out weeks to 7
months earlier. A wrong date moves the entry price and the whole 13-week
result. The parser is fixed in the same change; this script fixes the rows
already stored.

What it does:
  1. Every YouTube call with a video id (predictions.transcript_video_id, else
     the id in source_url).
  2. The true publish time from youtube_videos.publish_date; for videos not
     there, the YouTube Data API (YOUTUBE_API_KEY, 1 unit per 50 videos).
  3. A call is misdated when its date is more than 36 hours from the publish
     time. Dry run (default) writes the list and a summary, changes nothing.
  4. --apply, in one transaction, for each misdated call: prediction_date =
     publish time, evaluation_date = publish time + window_days, and the old
     result is cleared so the evaluator scores it again from the right day
     (outcome 'pending' unless it was not a scored outcome, entry_price,
     actual_return, sp500_return, alpha, current_return, and for scored
     calls only evaluated_at and evaluation_summary; a call that was never
     scored keeps its note, which says why it is hidden or held). Its 13-week row in prediction_alpha_13w is deleted;
     jobs/refresh_alpha_13w.py measures it again on its next run.
     Before writing, every touched row (both tables) goes to backup.json.gz.
  5. --undo puts the backup back.

After --apply: add an entry to services/record_corrections.py (the locked
record shows these calls as changed) and re-run the verdict diff
(scripts/whole_record_diff_2026_12_18.py).

Usage (needs DATABASE_PUBLIC_URL; YOUTUBE_API_KEY optional):
  python3 fix_youtube_call_dates_2026_12_18.py <out_dir>                 # dry run
  python3 fix_youtube_call_dates_2026_12_18.py <out_dir> --forecaster 9906
  python3 fix_youtube_call_dates_2026_12_18.py <out_dir> --apply
  python3 fix_youtube_call_dates_2026_12_18.py <out_dir> --undo
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

TOLERANCE = timedelta(hours=36)
SCORED = ("hit", "near", "miss", "correct", "incorrect", "no_data", "delisted")
CLEARED = ("entry_price", "actual_return", "sp500_return", "alpha", "current_return",
           "evaluated_at", "evaluation_summary")
# A call that was never scored keeps its note and time: on those rows the
# summary is the reason it is hidden, held or re-checked (judge, guards,
# "rechecking:" labels), and an undo of an earlier change matches on it.
# Only a scored result is cleared, because it was measured from the wrong day.
KEEP_UNLESS_SCORED = ("evaluated_at", "evaluation_summary")


def _cleared_sql(col: str) -> str:
    if col in KEEP_UNLESS_SCORED:
        return f"CASE WHEN outcome IN %s THEN NULL ELSE {col} END"
    return "NULL"


_VID = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})")


def video_id(transcript_vid: str | None, url: str | None) -> str | None:
    if transcript_vid and len(transcript_vid.strip()) == 11:
        return transcript_vid.strip()
    m = _VID.search(url or "")
    return m.group(1) if m else None


def to_naive_utc(v) -> datetime | None:
    if v is None:
        return None
    if isinstance(v, str):
        t = v.strip()
        if t.endswith("Z"):
            t = t[:-1] + "+00:00"
        try:
            v = datetime.fromisoformat(t)
        except ValueError:
            return None
    if v.tzinfo is not None:
        v = v.astimezone(timezone.utc).replace(tzinfo=None)
    return v


def misdated(stored: datetime | None, published: datetime | None) -> bool:
    if stored is None or published is None:
        return False
    return abs(to_naive_utc(stored) - published) > TOLERANCE


def youtube_api_dates(ids: list[str], key: str) -> dict[str, datetime]:
    out = {}
    for i in range(0, len(ids), 50):
        q = urllib.parse.urlencode({"part": "snippet", "id": ",".join(ids[i:i + 50]), "key": key})
        with urllib.request.urlopen(f"https://www.googleapis.com/youtube/v3/videos?{q}", timeout=30) as r:
            for item in json.load(r).get("items", []):
                d = to_naive_utc(item.get("snippet", {}).get("publishedAt"))
                if d:
                    out[item["id"]] = d
    return out


def _json_default(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", action="store_true")
    ap.add_argument("--forecaster", type=int)
    a = ap.parse_args(argv)
    os.makedirs(a.out_dir, exist_ok=True)
    backup = os.path.join(a.out_dir, "backup.json.gz")

    import psycopg2
    conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
    cur = conn.cursor()

    if a.undo:
        with gzip.open(backup, "rt") as f:
            b = json.load(f)
        cols = b["prediction_columns"]
        for row in b["predictions"]:
            sets = ", ".join(f"{c} = %s" for c in cols if c != "id")
            cur.execute(f"UPDATE predictions SET {sets} WHERE id = %s",
                        [row[c] for c in cols if c != "id"] + [row["id"]])
        acols = b["alpha_columns"]
        for row in b["alpha"]:
            cur.execute(f"INSERT INTO prediction_alpha_13w ({', '.join(acols)}) VALUES "
                        f"({', '.join(['%s'] * len(acols))}) ON CONFLICT (prediction_id) DO NOTHING",
                        [row[c] for c in acols])
        conn.commit()
        print(f"undone: {len(b['predictions'])} calls, {len(b['alpha'])} 13-week rows put back")
        return 0

    one = "AND p.forecaster_id = %s" if a.forecaster else ""
    cur.execute(f"""
        SELECT p.id, p.forecaster_id, f.name, p.ticker, p.direction, p.prediction_date,
               p.window_days, p.outcome, p.transcript_video_id, p.source_url
        FROM predictions p LEFT JOIN forecasters f ON f.id = p.forecaster_id
        WHERE (p.source_type = 'youtube' OR p.source_url ILIKE '%%youtu%%') {one}
    """, [a.forecaster] if a.forecaster else [])
    calls = cur.fetchall()
    vids = {c[0]: video_id(c[8], c[9]) for c in calls}
    ids = sorted({v for v in vids.values() if v})
    published: dict[str, datetime] = {}
    for i in range(0, len(ids), 5000):
        cur.execute("SELECT youtube_video_id, publish_date FROM youtube_videos "
                    "WHERE youtube_video_id = ANY(%s) AND publish_date IS NOT NULL", [ids[i:i + 5000]])
        published.update({r[0]: to_naive_utc(r[1]) for r in cur.fetchall()})
    missing = [v for v in ids if v not in published]
    api_found = 0
    if missing and os.environ.get("YOUTUBE_API_KEY"):
        got = youtube_api_dates(missing, os.environ["YOUTUBE_API_KEY"])
        api_found = len(got)
        published.update(got)

    bad = []
    for c in calls:
        pub = published.get(vids[c[0]] or "")
        if misdated(c[5], pub):
            bad.append({"id": c[0], "forecaster_id": c[1], "forecaster": c[2], "ticker": c[3],
                        "direction": c[4], "stored_date": to_naive_utc(c[5]), "published": pub,
                        "days_off": round((to_naive_utc(c[5]) - pub).total_seconds() / 86400, 1),
                        "window_days": c[6], "outcome": c[7], "video_id": vids[c[0]]})

    with open(os.path.join(a.out_dir, "misdated_calls.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(bad[0].keys()) if bad else ["id"])
        w.writeheader()
        w.writerows(bad)
    per = Counter((b["forecaster_id"], b["forecaster"]) for b in bad)
    days = sorted(b["days_off"] for b in bad)
    summary = {
        "youtube_calls": len(calls), "with_video_id": sum(1 for v in vids.values() if v),
        "videos": len(ids), "publish_date_from_db": len(ids) - len(missing),
        "publish_date_from_api": api_found,
        "no_publish_date": len(ids) - len(published),
        "misdated_calls": len(bad),
        "misdated_scored": sum(1 for b in bad if b["outcome"] in SCORED),
        "stored_later_than_video": sum(1 for d in days if d > 0),
        "days_off_median": days[len(days) // 2] if days else None,
        "days_off_max": days[-1] if days else None,
        "top_forecasters": [{"id": k[0], "name": k[1], "calls": n} for k, n in per.most_common(25)],
    }
    by_month = defaultdict(int)
    for b in bad:
        by_month[b["stored_date"].strftime("%Y-%m")] += 1
    summary["misdated_by_stored_month"] = dict(sorted(by_month.items()))
    with open(os.path.join(a.out_dir, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2, default=_json_default)
    print(json.dumps(summary, indent=2, default=_json_default))

    if not a.apply or not bad:
        print("dry run: nothing written to the database" if not a.apply else "nothing to fix")
        return 0

    bad_ids = [b["id"] for b in bad]
    pcols = ["id", "prediction_date", "evaluation_date", "outcome", *CLEARED]
    cur.execute(f"SELECT {', '.join(pcols)} FROM predictions WHERE id = ANY(%s)", [bad_ids])
    prows = [dict(zip(pcols, r)) for r in cur.fetchall()]
    acols = ["prediction_id", "forecaster_id", "alpha_13w", "stock_return", "spy_return",
             "entry_date", "window_close"]
    cur.execute(f"SELECT {', '.join(acols)} FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)",
                [bad_ids])
    arows = [dict(zip(acols, r)) for r in cur.fetchall()]
    with gzip.open(backup, "wt") as f:
        json.dump({"made": datetime.utcnow().isoformat(), "prediction_columns": pcols,
                   "predictions": prows, "alpha_columns": acols, "alpha": arows},
                  f, default=_json_default)
    print(f"backup: {backup} ({len(prows)} calls, {len(arows)} 13-week rows)")

    for b in bad:
        cur.execute(f"""
            UPDATE predictions SET
                prediction_date = %s,
                evaluation_date = %s + make_interval(days => COALESCE(window_days, 30)),
                outcome = CASE WHEN outcome IN %s THEN 'pending' ELSE outcome END,
                {", ".join(f"{c} = {_cleared_sql(c)}" for c in CLEARED)}
            WHERE id = %s
        """, [b["published"], b["published"], SCORED,
              *([SCORED] * len(KEEP_UNLESS_SCORED)), b["id"]])
    cur.execute("DELETE FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)", [bad_ids])
    conn.commit()
    print(f"applied: {len(bad)} calls re-dated, {len(arows)} 13-week rows cleared")
    return 0


if __name__ == "__main__":
    sys.exit(main())
