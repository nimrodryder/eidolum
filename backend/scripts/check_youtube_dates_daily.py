"""Daily read-only check: new YouTube calls must carry their video's day.

Counts YouTube calls written in the last --hours (default 26) whose
prediction_date is more than 36 hours from youtube_videos.publish_date
(same rule as fix_youtube_call_dates_2026_12_24.py). Prints the count and up
to 20 ids; exit 1 when any are found, so a cron wrapper can alert.

Why: on 2026-12-24 we found 526 calls the PC worker had dated at reading
time for three days, because PR 151's parser fix never reached the PC tree.
Nothing noticed until a person looked at one call.

  python3 check_youtube_dates_daily.py [--hours 26]   # needs DATABASE_PUBLIC_URL
Draft: not scheduled anywhere yet.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.fix_youtube_call_dates_2026_12_18 import to_naive_utc, video_id  # noqa: E402
from scripts.fix_youtube_call_dates_2026_12_24 import classify  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=26)
    a = ap.parse_args(argv)
    import psycopg2
    conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
    conn.set_session(readonly=True)
    cur = conn.cursor()
    cur.execute("""
        SELECT p.id, p.prediction_date, p.transcript_video_id, p.source_url
        FROM predictions p
        WHERE (p.source_type = 'youtube' OR p.source_url ILIKE '%%youtu%%')
          AND p.created_at > NOW() AT TIME ZONE 'UTC' - make_interval(hours => %s)
    """, [a.hours])
    calls = cur.fetchall()
    vids = {c[0]: video_id(c[2], c[3]) for c in calls}
    pub = {}
    if vids:
        cur.execute("SELECT youtube_video_id, publish_date FROM youtube_videos "
                    "WHERE youtube_video_id = ANY(%s)", [sorted({v for v in vids.values() if v})])
        pub = {r[0]: to_naive_utc(r[1]) for r in cur.fetchall()}
    bad = [c[0] for c in calls if classify(c[1], pub.get(vids[c[0]] or ""))]
    no_date = [c[0] for c in calls if pub.get(vids[c[0]] or "") is None]
    print(json.dumps({"hours": a.hours, "new_youtube_calls": len(calls), "misdated": len(bad),
                      "misdated_ids": sorted(bad)[:20], "no_publish_date": len(no_date)}))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
