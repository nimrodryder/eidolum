#!/usr/bin/env python3
"""Queue new videos from a few hand-picked "trial" YouTube channels for the
PC classifier worker (cc_recover_classifier_errors.py).

Why this exists (2026-12-10)
----------------------------
The Railway worker still runs a June build whose TARGET_CHANNELS list is the
only way a channel gets discovered, and its seed sync switches off any
channel that is not in that list. Redeploying Railway for two channels is not
worth the risk, so trial channels are fed from the PC instead:

  1. Resolve each handle in the config file via the YouTube Data API
     (channels.list forHandle, 1 unit).
  2. Make sure a youtube_channels row exists for it (looked up by channel id)
     and a forecaster row (find_or_create_youtube_forecaster).
  3. List its newest uploads (playlistItems on the uploads playlist, 1 unit),
     drop Shorts / still-live streams / anything older than the look-back,
     and insert the rest into youtube_videos with
     transcript_status='queued_pc'. Existing rows are never touched.

The PC worker picks 'queued_pc' rows up like any other queued video, as long
as the channel name is listed in RECOVERY_EXTRA_CHANNELS (so it passes the
best-channels filter). Transcripts and classification then follow the normal
caps (daily video cap, Apify real-meter stop, home-caption pacing).

Default is a dry run that writes nothing. --live writes.

Config (default ~/eidolum-ops/extra_channels.json):
  {"channels": [{"handle": "@earlyseatobi"}, {"handle": "@OBIfrmMEM"}],
   "lookback_days": 14, "max_per_channel": 10}

Usage:
  python3 scripts/pc_extra_channels.py            # dry run
  python3 scripts/pc_extra_channels.py --live
Env: DATABASE_URL or DATABASE_PUBLIC_URL, YOUTUBE_API_KEY.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

YOUTUBE_API = "https://www.googleapis.com/youtube/v3"
QUEUED_STATUS = "queued_pc"
MIN_SECONDS = 180          # Shorts and tiny clips carry no gradeable calls
DEFAULT_CONFIG = "~/eidolum-ops/extra_channels.json"


def parse_iso_duration(s: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    d, h, mi, se = (int(x) if x else 0 for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def keep_video(item: dict, since: datetime) -> bool:
    """item = videos.list entry (snippet + contentDetails)."""
    sn = item.get("snippet") or {}
    if sn.get("liveBroadcastContent") in ("live", "upcoming"):
        return False
    if "#short" in (sn.get("title") or "").lower():
        return False
    if parse_iso_duration((item.get("contentDetails") or {}).get("duration", "")) < MIN_SECONDS:
        return False
    pub = sn.get("publishedAt")
    if not pub:
        return False
    return datetime.fromisoformat(pub.replace("Z", "+00:00")) >= since


def _get(path: str, key: str, **params) -> dict:
    r = httpx.get(f"{YOUTUBE_API}/{path}", params={**params, "key": key}, timeout=15)
    r.raise_for_status()
    return r.json()


def resolve_channel(handle: str, key: str):
    items = _get("channels", key, part="snippet,contentDetails",
                 forHandle=handle.lstrip("@")).get("items") or []
    if not items:
        return None
    it = items[0]
    return {"id": it["id"], "name": it["snippet"]["title"].strip(),
            "uploads": it["contentDetails"]["relatedPlaylists"]["uploads"]}


def recent_videos(uploads: str, key: str, since: datetime, limit: int) -> list:
    ids = [p["contentDetails"]["videoId"] for p in
           _get("playlistItems", key, part="contentDetails", playlistId=uploads,
                maxResults=25).get("items") or []]
    if not ids:
        return []
    vids = _get("videos", key, part="snippet,contentDetails",
                id=",".join(ids)).get("items") or []
    vids = [v for v in vids if keep_video(v, since)]
    vids.sort(key=lambda v: v["snippet"]["publishedAt"], reverse=True)
    return vids[:limit]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="write to the DB")
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    args = ap.parse_args()

    key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
    if not key or not url:
        print("missing YOUTUBE_API_KEY or DATABASE_URL", file=sys.stderr)
        return 2
    with open(os.path.expanduser(args.config)) as f:
        cfg = json.load(f)
    since = datetime.now(timezone.utc) - timedelta(days=int(cfg.get("lookback_days", 14)))
    limit = int(cfg.get("max_per_channel", 10))

    from sqlalchemy import create_engine, text as sql_text
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(url.replace("postgres://", "postgresql://", 1), pool_pre_ping=True)
    db = sessionmaker(bind=engine)()
    mode = "LIVE" if args.live else "DRY-RUN"
    total_new = 0
    names = []
    try:
        for ch in cfg.get("channels", []):
            info = resolve_channel(ch["handle"], key)
            if not info:
                print(f"[{mode}] {ch['handle']}: not found, skipped")
                continue
            names.append(info["name"])
            row = db.execute(sql_text(
                "SELECT id, channel_name, is_active FROM youtube_channels "
                "WHERE youtube_channel_id = :cid ORDER BY id LIMIT 1"),
                {"cid": info["id"]}).fetchone()
            if row is None:
                print(f"[{mode}] {info['name']} ({info['id']}): new youtube_channels row")
                if args.live:
                    db.execute(sql_text(
                        "INSERT INTO youtube_channels (channel_name, youtube_channel_id, "
                        "is_active, catalog_complete) VALUES (:n, :cid, TRUE, TRUE)"),
                        {"n": info["name"], "cid": info["id"]})
            elif row[1] != info["name"]:
                # The worker matches on channel_name; keep using the stored one.
                info["name"] = row[1]
                names[-1] = row[1]
            if args.live:
                from jobs.youtube_classifier import find_or_create_youtube_forecaster
                find_or_create_youtube_forecaster(info["name"], info["id"], db)
                db.commit()

            vids = recent_videos(info["uploads"], key, since, limit)
            have = {r[0] for r in db.execute(sql_text(
                "SELECT youtube_video_id FROM youtube_videos "
                "WHERE youtube_video_id = ANY(:ids)"),
                {"ids": [v["id"] for v in vids] or [""]}).fetchall()}
            new = [v for v in vids if v["id"] not in have]
            for v in new:
                sn = v["snippet"]
                print(f"[{mode}]   queue {v['id']} {sn['publishedAt'][:10]} "
                      f"{sn['title'][:70]!r}")
                if args.live:
                    db.execute(sql_text(
                        "INSERT INTO youtube_videos (youtube_video_id, channel_name, "
                        "title, description, publish_date, predictions_extracted, "
                        "transcript_status) VALUES (:vid, :ch, :t, :d, :p, 0, :st) "
                        "ON CONFLICT (youtube_video_id) DO NOTHING"),
                        {"vid": v["id"], "ch": info["name"], "t": sn["title"][:500],
                         "d": (sn.get("description") or "")[:2000],
                         "p": datetime.fromisoformat(
                             sn["publishedAt"].replace("Z", "+00:00")).replace(tzinfo=None),
                         "st": QUEUED_STATUS})
            if args.live:
                db.commit()
            print(f"[{mode}] {info['name']}: {len(vids)} recent, {len(new)} new queued")
            total_new += len(new)
    finally:
        db.close()
    print(f"[{mode}] done: {total_new} videos queued. "
          f"RECOVERY_EXTRA_CHANNELS should list: {','.join(names)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
