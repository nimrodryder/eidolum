"""Turn videos people asked about into work for the YouTube pipeline.

Why (2026-12-15): every question to the plug-in (or the site's /check page)
about a YouTube video Eidolum has not covered puts the video's public id on
the request list (services/video_requests.py). Until now nothing read that
list. Once a day this job takes the most-asked videos, up to a daily cap,
and adds them to the normal YouTube queue (youtube_videos rows with
transcript_status='classifier_error', the set the PC classifier works
through). A marker in the config table ("video_queued:<id>") lets the
classifier take requested videos first, and lets this job report later how
many were read and how many calls they gave.

Nothing a user typed is used: only the video id. Title, channel and date
come from YouTube's own API; the calls come from Eidolum's normal
transcript reading and checks.

Switches (worker env):
  PLUGIN_VIDEO_PICKUP          on (default) | off
  PLUGIN_VIDEO_PICKUP_PER_DAY  how many requested videos to queue a day (20)
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

import httpx
from sqlalchemy import text as sql_text

YOUTUBE_API = "https://www.googleapis.com/youtube/v3"
QUEUED_PREFIX = "video_queued:"
PIPELINE_TAG = "plugin_request"
DEFAULT_PER_DAY = 20


def _enabled() -> bool:
    return os.getenv("PLUGIN_VIDEO_PICKUP", "on").strip().lower() not in {"off", "0", "false", "no"}


def _per_day() -> int:
    try:
        return max(0, min(200, int(os.getenv("PLUGIN_VIDEO_PICKUP_PER_DAY", DEFAULT_PER_DAY))))
    except ValueError:
        return DEFAULT_PER_DAY


def _iso(ts: datetime) -> str:
    return ts.replace(microsecond=0).isoformat() + "Z"


def fetch_snippets(video_ids: list[str], api_key: str | None = None) -> dict[str, dict]:
    """videos.list (1 quota unit per 50 ids): id -> {channel, title, description,
    published}. Missing ids are private, deleted or not videos."""
    key = api_key if api_key is not None else os.getenv("YOUTUBE_API_KEY", "")
    if not video_ids or not key:
        return {}
    out: dict[str, dict] = {}
    for i in range(0, len(video_ids), 50):
        chunk = video_ids[i:i + 50]
        try:
            r = httpx.get(f"{YOUTUBE_API}/videos", params={
                "part": "snippet", "id": ",".join(chunk), "key": key}, timeout=15)
            if r.status_code != 200:
                print(f"[PluginPickup] videos.list HTTP {r.status_code}: {r.text[:200]}", flush=True)
                continue
            for it in r.json().get("items", []):
                sn = it.get("snippet") or {}
                if not it.get("id") or not sn.get("channelTitle"):
                    continue
                out[it["id"]] = {
                    "channel": sn.get("channelTitle"),
                    "title": sn.get("title") or "",
                    "description": sn.get("description") or "",
                    "published": sn.get("publishedAt"),
                }
        except Exception as e:
            print(f"[PluginPickup] videos.list error: {e}", flush=True)
    return out


def _parse_published(s: str | None):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _queued_today(db, now: datetime) -> int:
    day = now.date().isoformat()
    rows = db.execute(sql_text("SELECT value FROM config WHERE key LIKE :p"),
                      {"p": QUEUED_PREFIX + "%"}).fetchall()
    n = 0
    for (v,) in rows:
        try:
            if str(json.loads(v).get("queued", ""))[:10] == day:
                n += 1
        except (TypeError, ValueError, AttributeError):
            pass
    return n


def settle_queued(db, now: datetime | None = None) -> dict:
    """Requested videos the classifier has finished: count them and the calls
    they gave, and drop their markers. Markers older than 60 days whose video
    is still waiting are dropped too (they no longer jump the queue)."""
    now = now or datetime.utcnow()
    rows = db.execute(sql_text("SELECT key, value FROM config WHERE key LIKE :p"),
                      {"p": QUEUED_PREFIX + "%"}).fetchall()
    if not rows:
        return {"done": 0, "with_calls": 0, "calls": 0}
    ids = {k[len(QUEUED_PREFIX):]: v for k, v in rows}
    status = {r[0]: (r[1], r[2]) for r in db.execute(sql_text(
        "SELECT youtube_video_id, transcript_status, predictions_extracted "
        "FROM youtube_videos WHERE youtube_video_id = ANY(:ids)"
        if db.bind.dialect.name == "postgresql" else
        "SELECT youtube_video_id, transcript_status, predictions_extracted FROM youtube_videos"),
        {"ids": list(ids)}).fetchall() if r[0] in ids}
    stale = _iso(now - timedelta(days=60))
    done = with_calls = calls = 0
    for vid, raw in ids.items():
        st = status.get(vid)
        try:
            queued = str(json.loads(raw).get("queued", ""))
        except (TypeError, ValueError, AttributeError):
            queued = ""
        finished = st is not None and st[0] != "classifier_error"
        if finished or st is None or queued < stale:
            if finished:
                done += 1
                n = int(st[1] or 0)
                calls += n
                with_calls += 1 if n else 0
            db.execute(sql_text("DELETE FROM config WHERE key = :k"), {"k": QUEUED_PREFIX + vid})
    db.commit()
    return {"done": done, "with_calls": with_calls, "calls": calls}


def run_pickup(db, now: datetime | None = None, api_key: str | None = None) -> dict:
    """Queue today's share of the most-asked videos. Never raises."""
    from services import video_requests

    now = now or datetime.utcnow()
    if not _enabled():
        return {"skipped": "off"}
    out: dict = {"queued": 0, "already_known": 0, "unavailable": 0}
    try:
        out["settled"] = settle_queued(db, now)
        room = _per_day() - _queued_today(db, now)
        reqs = video_requests.pending(db, limit=500)
        ids = [r["video_id"] for r in reqs]
        if not ids:
            return out
        known = {r[0] for r in db.execute(sql_text(
            "SELECT youtube_video_id FROM youtube_videos WHERE youtube_video_id = ANY(:ids)"
            if db.bind.dialect.name == "postgresql" else
            "SELECT youtube_video_id FROM youtube_videos"), {"ids": ids}).fetchall()
            if r[0] in set(ids)}
        for vid in known:  # already queued or read: nothing more to do
            video_requests.forget(db, vid)
        out["already_known"] = len(known)
        todo = [r for r in reqs if r["video_id"] not in known][:max(0, room)]
        if not todo:
            return out
        meta = fetch_snippets([r["video_id"] for r in todo], api_key)
        if not meta:  # API down or no key: keep the requests for tomorrow
            out["note"] = "no video details from YouTube; requests kept"
            return out
        for r in todo:
            vid = r["video_id"]
            m = meta.get(vid)
            if m is None:
                out["unavailable"] += 1
                video_requests.forget(db, vid)
                continue
            db.execute(sql_text("""
                INSERT INTO youtube_videos
                    (youtube_video_id, channel_name, title, description, publish_date,
                     predictions_extracted, pipeline_version, transcript_status, transcript_chars)
                VALUES (:vid, :ch, :title, :desc, :pub, 0, :pv, 'classifier_error', 0)
                ON CONFLICT (youtube_video_id) DO NOTHING
            """), {"vid": vid, "ch": m["channel"][:200], "title": m["title"][:500],
                   "desc": m["description"][:2000], "pub": _parse_published(m["published"]),
                   "pv": PIPELINE_TAG})
            db.execute(sql_text("DELETE FROM config WHERE key = :k"), {"k": QUEUED_PREFIX + vid})
            db.execute(sql_text("INSERT INTO config (key, value) VALUES (:k, :v)"),
                       {"k": QUEUED_PREFIX + vid,
                        "v": json.dumps({"queued": _iso(now), "asks": r["asks"]})})
            db.commit()
            video_requests.forget(db, vid)
            out["queued"] += 1
        return out
    except Exception as e:
        print(f"[PluginPickup] failed: {e}", flush=True)
        try:
            db.rollback()
        except Exception:
            pass
        out["error"] = str(e)[:200]
        return out


def run_pickup_job():
    """Worker entry point (daily)."""
    from database import BgSessionLocal

    db = BgSessionLocal()
    try:
        res = run_pickup(db)
        print(f"[PluginPickup] {res}", flush=True)
        _remember_last_run(db, res)
    finally:
        db.close()


def _remember_last_run(db, res: dict) -> None:
    """Keep the last result for the health email (config key, no migration)."""
    try:
        db.execute(sql_text("DELETE FROM config WHERE key = 'plugin_pickup_last'"))
        db.execute(sql_text("INSERT INTO config (key, value) VALUES ('plugin_pickup_last', :v)"),
                   {"v": json.dumps({"at": _iso(datetime.utcnow()), **res}, default=str)})
        db.commit()
    except Exception as e:
        print(f"[PluginPickup] save last run failed: {e}", flush=True)
        try:
            db.rollback()
        except Exception:
            pass


def summary_line(db) -> str | None:
    """One Hebrew line for the health email from the last daily run."""
    raw = db.execute(sql_text("SELECT value FROM config WHERE key = 'plugin_pickup_last'")).scalar()
    if not raw:
        return None
    try:
        last = json.loads(raw)
    except ValueError:
        return None
    if last.get("skipped"):
        return "כבוי (PLUGIN_VIDEO_PICKUP=off)"
    waiting = db.execute(sql_text("SELECT COUNT(*) FROM config WHERE key LIKE :p"),
                         {"p": QUEUED_PREFIX + "%"}).scalar() or 0
    s = last.get("settled") or {}
    line = (f"בריצה האחרונה ({str(last.get('at', ''))[:10]}) נכנסו לתור {last.get('queued', 0)} "
            f"סרטונים שביקשו; {waiting} מחכים לקריאה. "
            f"נקראו מאז הריצה הקודמת: {s.get('done', 0)}, "
            f"עם קריאות: {s.get('with_calls', 0)} ({s.get('calls', 0)} קריאות)")
    if last.get("error") or last.get("note"):
        line += f". הערה: {last.get('error') or last.get('note')}"
    return line
