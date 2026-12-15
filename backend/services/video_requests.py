"""Requested YouTube videos that Eidolum has not checked yet.

When someone checks a video Eidolum does not have (the site's /check page or
the AI plug-in's video tool), its public video id is saved here so the
YouTube pipeline can pick the most-asked videos up later. Nothing about the
person asking is stored: only the video id, when it was first and last
asked for, and how many times.

Storage: one row per video in the existing key/value `config` table (no
migration), capped so the list can't grow without bound. A video that later
turns up in Eidolum's data is dropped from the list.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from sqlalchemy import text as sql_text
from sqlalchemy.exc import IntegrityError

KEY_PREFIX = "video_request:"
MAX_REQUESTS = 5000
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def _now_iso(now=None) -> str:
    return (now or datetime.utcnow()).replace(microsecond=0).isoformat() + "Z"


def _load(raw) -> dict:
    try:
        data = json.loads(raw) if isinstance(raw, str) else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def record(db, video_id: str, now=None) -> bool:
    """Count one request for a video. False when nothing was written (bad id,
    or the list is full and this video is not on it yet). Never raises."""
    if not isinstance(video_id, str) or not _VIDEO_ID.match(video_id):
        return False
    key, ts = f"{KEY_PREFIX}{video_id}", _now_iso(now)
    try:
        for _attempt in range(2):
            try:
                row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"),
                                 {"k": key}).first()
                if row is None:
                    n = db.execute(sql_text("SELECT COUNT(*) FROM config WHERE key LIKE :p"),
                                   {"p": KEY_PREFIX + "%"}).scalar() or 0
                    if n >= MAX_REQUESTS:
                        return False
                    db.execute(sql_text("INSERT INTO config (key, value) VALUES (:k, :v)"),
                               {"k": key, "v": json.dumps({"first": ts, "last": ts, "asks": 1})})
                else:
                    data = _load(row[0])
                    data.update(last=ts, asks=int(data.get("asks") or 0) + 1)
                    data.setdefault("first", ts)
                    db.execute(sql_text("UPDATE config SET value = :v WHERE key = :k"),
                               {"k": key, "v": json.dumps(data, sort_keys=True)})
                db.commit()
                return True
            except IntegrityError:
                db.rollback()  # two first requests raced on the INSERT; retry as UPDATE
        return False
    except Exception as e:  # saving a request must never break the check itself
        print(f"[video_requests] record failed: {e}", flush=True)
        try:
            db.rollback()
        except Exception:
            pass
        return False


def forget(db, video_id: str) -> None:
    """The video is in Eidolum's data now: drop it from the list. Never raises."""
    if not isinstance(video_id, str) or not _VIDEO_ID.match(video_id):
        return
    try:
        db.execute(sql_text("DELETE FROM config WHERE key = :k"), {"k": f"{KEY_PREFIX}{video_id}"})
        db.commit()
    except Exception as e:
        print(f"[video_requests] forget failed: {e}", flush=True)
        try:
            db.rollback()
        except Exception:
            pass


def pending(db, limit: int = 200) -> list[dict]:
    """Requested videos, most asked first, then most recent."""
    rows = db.execute(sql_text("SELECT key, value FROM config WHERE key LIKE :p"),
                      {"p": KEY_PREFIX + "%"}).fetchall()
    out = []
    for key, value in rows:
        data = _load(value)
        vid = key[len(KEY_PREFIX):]
        out.append({"video_id": vid, "url": f"https://www.youtube.com/watch?v={vid}",
                    "asks": int(data.get("asks") or 0),
                    "first_asked": data.get("first"), "last_asked": data.get("last")})
    out.sort(key=lambda r: r["last_asked"] or "", reverse=True)  # newest first...
    out.sort(key=lambda r: r["asks"], reverse=True)  # ...within the same ask count
    return out[:limit]
