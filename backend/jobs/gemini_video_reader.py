"""Server-side YouTube reader: Gemini watches the video, no PC needed.

Why this exists
---------------
Until now the YouTube queue (youtube_videos rows at 'classifier_error' or
the dead-proxy error) was read only by scripts/cc_recover_classifier_errors.py
on Nimrod's PC (`claude -p` + Apify transcripts). When the PC is off nothing
is read. This job runs inside the Railway worker and needs only a Gemini API
key: Google fetches the public video itself from the YouTube link, so we
never download captions from a cloud IP.

Per video (two Gemini calls, both on the free tier):
  1. VIDEO pass: the YouTube link goes to Gemini, which returns a timestamped
     transcript of what is said AND the stock calls it hears.
  2. TEXT pass: the same production prompt the PC worker sends Sonnet
     (build_cc_prompt, same flags) runs on that transcript.
  The two lists are merged (union on ticker + direction; a ticker called both
  bullish and bearish across the passes is dropped). In the 2026-12-16 test a
  video pass + a transcript pass together found 37 of Sonnet's 39 calls; each
  alone found ~30.

Then the video goes through the *production* _process_one_video path with
the transcript and the merged calls served from this job's cache (same
approach as the PC worker): same validation, dedup (source_platform_id per
video+ticker), timestamp hard gate (quotes matched against the Gemini
transcript), guards, forecaster resolution. Inserted rows get
generating_model = 'gemini_reader_v1:<model>' so they can be told apart,
counted, or removed. The PC's Haiku judge (prediction_judge) checks youtube
rows after insert, so Claude stays the checker.

Upload date: taken from the YouTube Data API (videos.list, 1 quota unit per
50 videos) when YOUTUBE_API_KEY is set, else from youtube_videos.publish_date.
A video with no known upload date is skipped, never dated "now". The date is
passed as "YYYY-MM-DDTHH:MM:SSZ", which every version of _parse_publish_date
accepts (see PR 151 for the naive-isoformat bug this avoids).

Free-tier limit: Gemini reads at most 8 hours of YouTube video per day per
project (ai.google.dev video-understanding docs). The job keeps a daily
budget (default 7.5 h, Pacific day, as Google's quotas reset at midnight
Pacific) in the config table and stops for the day on a 429.

Switches (Railway worker env):
  GEMINI_API_KEY                  required; unset => job does nothing
  GEMINI_READER_MODE              on (default when the key is set) | off
  GEMINI_READER_MODEL             default gemini-3.5-flash-lite
  GEMINI_READER_DAILY_VIDEO_HOURS default 7.5
  GEMINI_READER_MAX_PER_RUN       default 3 videos per hourly run
  GEMINI_READER_MAX_VIDEO_MINUTES default 75 (longer videos stay for the PC)

The job runs in a forked child (see worker.py) because it swaps functions
inside jobs.youtube_channel_monitor for the duration of the run.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests

GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models"
YT_API = "https://www.googleapis.com/youtube/v3/videos"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
READER_TAG = "gemini_reader_v1"
CLAIM_STATUS = "gemini_reading"
STALE_CLAIM_HOURS = 3
PROXY_ERROR_PREFIX = "error: ProxyError: HTTPSConnectionPool(host='www.youtube.com'%"
PROXY_ERROR_SINCE = "2026-10-13"
LOW_RES_TOKENS_PER_SECOND = 98  # 66 per frame at 1 fps + 32 audio (Google docs)
BEST_MIN_SAMPLE = 20
BEST_CHANNEL_FRACTION = 1 / 3

_FIELD_MAP = {
    "reasoning_quote": "verbatim_quote",
    "source_verbatim_quote": "verbatim_quote",
    "quote": "verbatim_quote",
    "target_price": "price_target",
    "conviction": "conviction_level",
    "timeframe": "timeframe_category",
    "timeframe_days": "inferred_timeframe_days",
}


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _log(msg: str) -> None:
    print(f"[gemini_reader] {msg}", flush=True)


# ── Settings ────────────────────────────────────────────────────────────────
def settings() -> dict:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    mode = os.environ.get("GEMINI_READER_MODE", "on" if key else "off").strip().lower()
    return {
        "key": key,
        "enabled": bool(key) and mode in ("on", "1", "true", "yes"),
        "model": os.environ.get("GEMINI_READER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
        "daily_seconds": _env_float("GEMINI_READER_DAILY_VIDEO_HOURS", 7.5) * 3600,
        "max_per_run": int(_env_float("GEMINI_READER_MAX_PER_RUN", 3)),
        "max_video_seconds": _env_float("GEMINI_READER_MAX_VIDEO_MINUTES", 75) * 60,
        "yt_key": os.environ.get("YOUTUBE_API_KEY", "").strip(),
        # below this many spoken words per minute of video the transcript is cut off
        "min_wpm": _env_float("GEMINI_READER_MIN_WPM", 110),
    }


# ── Prompts ─────────────────────────────────────────────────────────────────
def _cc_prompt(transcripts: dict) -> str:
    """The exact prompt + flags the PC worker sends Sonnet today."""
    from scripts.cc_recover_classifier_errors import build_cc_prompt
    return build_cc_prompt(transcripts, conditional=True,
                           long_horizon_rule=True, target_hygiene=True)


VIDEO_TASK = """

THIS REQUEST IS DIFFERENT FROM THE TEXT ABOVE IN ONE WAY: you are given the video itself (attached), not a transcript. Do two things:

1. "transcript": write down everything that is said in the video, in order, word for word in the spoken language (do not summarize, do not translate, skip music and silence). Split it into segments of one or two sentences. Each segment is {"t": <second in the video where it starts, integer>, "text": "<the words>"}.
2. "results": the JSON array described above, with exactly one entry whose video_id is the id given below. Apply every rule above. Each verbatim_quote MUST be copied exactly from your own transcript text. Also give each prediction "source_timestamp_seconds": the t of the segment where its quote starts.

Return ONE JSON object and nothing else: {"transcript": [...], "results": [...]}
"""


def video_prompt(video: dict) -> str:
    vid = video["video_id"]
    base = _cc_prompt({vid: "(no transcript: watch the attached video)"})
    head = (f"\nVideo id: {vid}\nChannel: {video.get('channel_name') or ''}\n"
            f"Title: {video.get('title') or ''}\n"
            f"Published: {(video.get('publish_iso') or '')[:10]}\n")
    return base + VIDEO_TASK + head


def text_prompt(video: dict, transcript_text: str) -> str:
    return _cc_prompt({video["video_id"]: transcript_text})


# ── Gemini calls ────────────────────────────────────────────────────────────
class QuotaExhausted(Exception):
    """Free daily quota (requests or video hours) is used up."""


class VideoRejected(Exception):
    """Gemini refused this video (private, removed, too long...)."""


def _parse_json(text: str):
    s = (text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?", "", s)
        s = re.sub(r"\n?```\s*$", "", s).strip()
    try:
        return json.loads(s)
    except Exception:
        m = re.search(r"[\[{].*[\]}]", s, re.S)
        if not m:
            raise ValueError("no JSON in Gemini answer")
        return json.loads(m.group(0))


def gemini_generate(key: str, model: str, parts: list, *, video: bool,
                    timeout: int = 600, retries: int = 4) -> tuple:
    """One generateContent call. Returns (parsed_json, usageMetadata).
    429 with a daily-quota message -> QuotaExhausted; 400 on the video ->
    VideoRejected; 5xx / per-minute 429 -> backoff + retry."""
    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json",
                             "temperature": 0, "maxOutputTokens": 65536},
    }
    if video:
        body["generationConfig"]["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
    last = None
    for attempt in range(retries + 1):
        try:
            r = requests.post(f"{GEMINI_API}/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=body, timeout=timeout)
        except requests.RequestException as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(20 * (attempt + 1))
            continue
        if r.status_code == 200:
            j = r.json()
            cands = j.get("candidates") or []
            if not cands or not (cands[0].get("content") or {}).get("parts"):
                reason = (cands[0].get("finishReason") if cands else None) or \
                    (j.get("promptFeedback") or {}).get("blockReason")
                raise VideoRejected(f"empty answer ({reason})")
            text = "".join(p.get("text", "") for p in cands[0]["content"]["parts"])
            try:
                return _parse_json(text), j.get("usageMetadata", {})
            except ValueError as e:
                # Broken JSON (seen once on a long transcript): ask again with
                # a little randomness so the retry is not byte-identical.
                last = f"bad JSON: {e}"
                body["generationConfig"]["temperature"] = 0.3
                if attempt >= 1:
                    raise RuntimeError(f"Gemini returned broken JSON twice: {e}")
                continue
        msg = r.text[:600]
        if r.status_code == 429:
            low = msg.lower()
            if "perday" in low.replace(" ", "").replace("_", "") or "per day" in low \
                    or "daily" in low or "hours of youtube" in low or "8 hours" in low:
                raise QuotaExhausted(msg[:300])
            last = f"HTTP 429: {msg[:200]}"
            time.sleep(60 * (attempt + 1))
            continue
        if r.status_code in (500, 502, 503, 504):
            last = f"HTTP {r.status_code}: {msg[:200]}"
            time.sleep(30 * (attempt + 1))
            continue
        if r.status_code in (400, 403, 404) and video:
            raise VideoRejected(f"HTTP {r.status_code}: {msg[:300]}")
        raise RuntimeError(f"HTTP {r.status_code}: {msg[:300]}")
    raise RuntimeError(f"Gemini gave up after retries: {last}")


def _entry_predictions(results, video_id: str) -> list:
    if isinstance(results, dict):
        results = [results]
    out = []
    for e in results or []:
        if isinstance(e, dict) and (e.get("video_id") in (None, "", video_id)):
            out.extend(p for p in (e.get("predictions") or []) if isinstance(p, dict))
    return out


QUOTES_ONLY_TASK = """

THIS REQUEST IS DIFFERENT FROM THE TEXT ABOVE IN ONE WAY: you are given the video itself (attached), not a transcript. Return the JSON array described above, with exactly one entry whose video_id is the id given below. Apply every rule above. verbatim_quote = the speaker's words for the call (keep it short, one sentence). Also give each prediction "source_timestamp_seconds": the second in the video where its quote starts.
"""


def _quotes_only_prompt(video: dict) -> str:
    return video_prompt(video).replace(VIDEO_TASK, QUOTES_ONLY_TASK)


def read_video(key: str, model: str, video: dict) -> dict:
    """VIDEO pass. Returns {"segments", "predictions", "usage", "quotes_only"}.

    Gemini sometimes refuses to write out a full transcript (finishReason
    RECITATION). Then it is asked again for the calls only, each with its
    second in the video; the "transcript" becomes those quotes at those
    seconds, so the timestamp gate uses Gemini's own timing."""
    uri = {"file_data": {"file_uri": f"https://www.youtube.com/watch?v={video['video_id']}"}}
    try:
        ans, usage = gemini_generate(key, model, [uri, {"text": video_prompt(video)}], video=True)
    except VideoRejected as e:
        if "RECITATION" not in str(e):
            raise
        time.sleep(4)
        ans, usage = gemini_generate(key, model, [uri, {"text": _quotes_only_prompt(video)}],
                                     video=True)
        preds = _entry_predictions(ans, video["video_id"])
        segs = []
        for p in preds:
            q = str(p.get("verbatim_quote") or "").strip()
            try:
                t = int(float(p.get("source_timestamp_seconds")))
            except (TypeError, ValueError):
                continue
            if q:
                segs.append({"t": max(0, t), "text": q})
        segs.sort(key=lambda s: s["t"])
        return {"segments": segs, "predictions": preds, "usage": usage, "quotes_only": True}
    if isinstance(ans, list):  # model skipped the wrapper object
        ans = {"transcript": [], "results": ans}
    segs = []
    for s in ans.get("transcript") or []:
        if not isinstance(s, dict):
            continue
        text = str(s.get("text") or "").strip()
        try:
            t = int(float(s.get("t") or 0))
        except (TypeError, ValueError):
            continue
        if text:
            segs.append({"t": max(0, t), "text": text})
    segs.sort(key=lambda s: s["t"])
    return {"segments": segs,
            "predictions": _entry_predictions(ans.get("results"), video["video_id"]),
            "usage": usage, "quotes_only": False}


def classify_text(key: str, model: str, video: dict, transcript_text: str) -> tuple:
    """TEXT pass on the transcript. Returns (predictions, usage)."""
    ans, usage = gemini_generate(key, model, [{"text": text_prompt(video, transcript_text)}],
                                 video=False, timeout=300)
    if isinstance(ans, dict) and "results" in ans:
        ans = ans["results"]
    return _entry_predictions(ans, video["video_id"]), usage


def merge_predictions(video_preds: list, text_preds: list) -> list:
    """Union on (ticker, direction). Video-pass entries win ties (they carry a
    timestamp). A ticker called bullish in one pass and bearish in the other
    is dropped, like the prompt's own contradictory-pair rule."""
    def k(p):
        return (str(p.get("ticker") or "").strip().upper(),
                str(p.get("direction") or "").strip().lower())
    merged: dict = {}
    for p in list(video_preds) + list(text_preds):
        key = k(p)
        if not key[0] or key[1] not in ("bullish", "bearish"):
            # sector / macro / pair calls etc.: keep, the validator decides
            merged.setdefault((key[0] or json.dumps(p, sort_keys=True)[:200], key[1]), p)
            continue
        merged.setdefault(key, p)
    dirs = defaultdict(set)
    for (t, d) in merged:
        if d in ("bullish", "bearish"):
            dirs[t].add(d)
    return [p for (t, d), p in merged.items()
            if not (d in ("bullish", "bearish") and len(dirs[t]) > 1)]


def build_transcript_data(segments: list) -> dict:
    """Shape of youtube_classifier.fetch_transcript_with_timestamps."""
    segs = []
    for i, s in enumerate(segments):
        nxt = segments[i + 1]["t"] if i + 1 < len(segments) else s["t"] + 5
        segs.append({"start_ms": s["t"] * 1000,
                     "duration_ms": max(1000, (nxt - s["t"]) * 1000),
                     "text": s["text"]})
    text = " ".join(s["text"] for s in segments)
    return {"text": text, "lang": "en", "status": "ok" if text else "empty_transcript",
            "segments": segs, "words": None, "has_word_level": False,
            "is_generated": True, "fetched_at": datetime.utcnow()}


def normalize_for_validator(preds: list) -> list:
    out = []
    for p in preds:
        p = dict(p)
        for src, dst in _FIELD_MAP.items():
            if src in p and dst not in p:
                p[dst] = p[src]
        p.setdefault("timeframe_source", "inferred")
        out.append(p)
    return out


# ── YouTube Data API: real upload date + length ─────────────────────────────
_DUR = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def iso_duration_seconds(s: str) -> int | None:
    m = _DUR.fullmatch(s or "")
    if not m or not any(m.groups()):
        return None
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def youtube_details(yt_key: str, video_ids: list) -> dict:
    """{video_id: {"published": "YYYY-MM-DDTHH:MM:SSZ", "seconds": int|None,
    "live": bool}}. Missing ids = private/removed. {} if no key or on error
    (callers then fall back to the stored date)."""
    if not yt_key or not video_ids:
        return {}
    out = {}
    for i in range(0, len(video_ids), 50):
        chunk = video_ids[i:i + 50]
        try:
            r = requests.get(YT_API, params={"part": "snippet,contentDetails",
                                             "id": ",".join(chunk), "key": yt_key},
                             timeout=30)
            if r.status_code != 200:
                _log(f"YouTube Data API HTTP {r.status_code}: {r.text[:150]}")
                return {}
            for it in r.json().get("items") or []:
                sn = it.get("snippet") or {}
                out[it["id"]] = {
                    "published": (sn.get("publishedAt") or "")[:19] + "Z"
                    if sn.get("publishedAt") else None,
                    "seconds": iso_duration_seconds((it.get("contentDetails") or {}).get("duration")),
                    "live": sn.get("liveBroadcastContent") in ("live", "upcoming"),
                }
        except Exception as e:
            _log(f"YouTube Data API failed: {type(e).__name__}: {e}")
            return {}
    out["__checked__"] = set(video_ids)
    return out


# ── Daily budget (config table, Pacific day) ────────────────────────────────
def _pacific_day() -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")
    except Exception:
        return (datetime.utcnow() - timedelta(hours=8)).strftime("%Y-%m-%d")


def _usage_key() -> str:
    return f"gemini_reader_usage:{_pacific_day()}"


def load_usage(db) -> dict:
    from sqlalchemy import text as sql_text
    row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"),
                     {"k": _usage_key()}).fetchone()
    base = {"video_seconds": 0, "videos": 0, "inserted": 0, "requests": 0,
            "errors": 0, "exhausted": False}
    if row and row[0]:
        try:
            base.update(json.loads(row[0]))
        except Exception:
            pass
    return base


def save_usage(db, usage: dict) -> None:
    from sqlalchemy import text as sql_text
    db.execute(sql_text(
        "INSERT INTO config (key, value) VALUES (:k, :v) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"),
        {"k": _usage_key(), "v": json.dumps(usage)})
    db.commit()


# ── Queue ───────────────────────────────────────────────────────────────────
_REQUESTED_SQL = ("EXISTS (SELECT 1 FROM config c "
                  "WHERE c.key = 'video_queued:' || youtube_videos.youtube_video_id)")


def release_stale_claims(db) -> int:
    from sqlalchemy import text as sql_text
    n = db.execute(sql_text(
        "UPDATE youtube_videos SET transcript_status = 'classifier_error' "
        "WHERE transcript_status = :c AND processed_at < NOW() - make_interval(hours => :h)"),
        {"c": CLAIM_STATUS, "h": STALE_CLAIM_HOURS}).rowcount
    db.commit()
    return n or 0


def best_channels(db) -> list:
    from sqlalchemy import text as sql_text
    rows = db.execute(sql_text(
        "SELECT channel_name, coalesce(sum(predictions_extracted),0)::float / count(*) AS ppv "
        "FROM youtube_videos WHERE transcript_status IN ('ok_inserted','ok_no_predictions') "
        "AND channel_name IS NOT NULL GROUP BY channel_name HAVING count(*) >= :mn "
        "ORDER BY ppv DESC"), {"mn": BEST_MIN_SAMPLE}).fetchall()
    keep = max(1, int(len(rows) * BEST_CHANNEL_FRACTION))
    return [r[0] for r in rows[:keep]]


def candidate_videos(db, limit: int) -> list:
    """Same queue as the PC worker (classifier_error + dead-proxy errors),
    requested videos first, then best channels, newest first, no Shorts."""
    from sqlalchemy import text as sql_text
    q = (
        "SELECT youtube_video_id, channel_name, title, description, publish_date, "
        "transcript_status FROM youtube_videos "
        "WHERE (transcript_status = 'classifier_error' OR "
        "(transcript_status LIKE :px AND processed_at >= :pxs)) "
        f"AND ((channel_name = ANY(:best) AND coalesce(title,'') NOT ILIKE '%#short%') "
        f"OR {_REQUESTED_SQL}) "
        f"ORDER BY {_REQUESTED_SQL} DESC, publish_date DESC NULLS LAST LIMIT :lim")
    rows = db.execute(sql_text(q), {"px": PROXY_ERROR_PREFIX, "pxs": PROXY_ERROR_SINCE,
                                    "best": best_channels(db), "lim": limit}).fetchall()
    return [{"video_id": r[0], "channel_name": r[1], "title": r[2] or "",
             "description": r[3] or "", "stored_publish": r[4], "old_status": r[5]}
            for r in rows]


def claim(db, video_id: str, old_status: str) -> bool:
    from sqlalchemy import text as sql_text
    n = db.execute(sql_text(
        "UPDATE youtube_videos SET transcript_status = :c, processed_at = NOW() "
        "WHERE youtube_video_id = :v AND transcript_status = :old"),
        {"c": CLAIM_STATUS, "v": video_id, "old": old_status}).rowcount
    db.commit()
    return bool(n)


def unclaim(db, video_id: str, status: str = "classifier_error") -> None:
    from sqlalchemy import text as sql_text
    try:
        db.rollback()
    except Exception:
        pass
    db.execute(sql_text(
        "UPDATE youtube_videos SET transcript_status = :s "
        "WHERE youtube_video_id = :v AND transcript_status = :c"),
        {"s": status, "v": video_id, "c": CLAIM_STATUS})
    db.commit()


# ── Production write path (cache-served, like the PC worker) ────────────────
_TRANSCRIPT_CACHE: dict = {}
_PRED_CACHE: dict = {}


def _shim_fetch_rich(video_id: str) -> dict:
    return _TRANSCRIPT_CACHE.get(video_id) or {
        "text": "", "lang": None, "status": "no_transcript", "segments": [],
        "words": None, "has_word_level": False, "is_generated": False,
        "fetched_at": datetime.utcnow()}


def _shim_fetch_plain(video_id: str) -> tuple:
    d = _TRANSCRIPT_CACHE.get(video_id) or {}
    return (d.get("text") or None), (d.get("status") or "no_transcript")


def _shim_classify_video(channel_name, title, publish_date, transcript,
                         video_id=None, db=None, lang=None):
    from jobs.youtube_classifier import (_validate_and_dedupe_predictions,
                                         MAX_PREDICTIONS_PER_VIDEO)
    telem = {"chunks": 0, "input_tokens": 0, "output_tokens": 0, "cache_create": 0,
             "cache_read": 0, "estimated_cost_usd": 0.0, "haiku_retries": 0,
             "predictions_raw": 0, "predictions_validated": 0, "rejections": [],
             "prompt_variant": READER_TAG, "last_status": None}
    if video_id not in _PRED_CACHE:
        telem["error"] = "gemini_reader: video missing from cache"
        return [], telem
    norm = normalize_for_validator(_PRED_CACHE[video_id])
    telem["predictions_raw"] = len(norm)
    valid = _validate_and_dedupe_predictions(norm)[:MAX_PREDICTIONS_PER_VIDEO]
    telem["predictions_validated"] = len(valid)
    return valid, telem


def install_shims() -> None:
    """Only ever call inside the forked child (worker runs this job isolated)."""
    import jobs.youtube_channel_monitor as ycm
    ycm.fetch_transcript_with_timestamps = _shim_fetch_rich
    ycm.fetch_transcript = _shim_fetch_plain
    ycm.classify_video = _shim_classify_video


def write_video(db, video: dict, transcript_data: dict, preds: list, model: str,
                quotes_only: bool = False) -> tuple:
    """Run the production path. Returns (inserted, status).

    quotes_only: Gemini gave calls + seconds but no full transcript. Then the
    evidence store is skipped (its first capture is permanent and must stay a
    real transcript), and a video with no calls is just marked read."""
    from sqlalchemy import text as sql_text
    from jobs.youtube_channel_monitor import _process_one_video, _record_processed_video
    import jobs.video_transcript_store as vts
    vid = video["video_id"]
    if quotes_only and not transcript_data.get("text"):
        _record_processed_video(db, vid, video["channel_name"], video["title"],
                                video["description"], video["publish_iso"],
                                "ok_no_predictions", 0, 0)
        db.commit()
        return 0, "ok_no_predictions"
    real_capture = vts.capture_transcript
    if quotes_only:
        vts.capture_transcript = lambda *a, **k: None
    _TRANSCRIPT_CACHE[vid] = transcript_data
    _PRED_CACHE[vid] = preds
    chan = db.execute(sql_text(
        "SELECT youtube_channel_id FROM youtube_channels WHERE channel_name = :c LIMIT 1"),
        {"c": video["channel_name"]}).fetchone()
    try:
        inserted, tchars, status = _process_one_video(
            db, video["channel_name"], chan[0] if chan else None, vid, video["title"],
            video["publish_iso"], defaultdict(int))
    finally:
        vts.capture_transcript = real_capture
    _record_processed_video(db, vid, video["channel_name"], video["title"],
                            video["description"], video["publish_iso"], status, tchars,
                            inserted)
    if inserted:
        db.execute(sql_text(
            "UPDATE predictions SET generating_model = :gm "
            "WHERE transcript_video_id = :vid AND generating_model IS NULL"),
            {"gm": f"{READER_TAG}:{model}", "vid": vid[:11]})
    db.commit()
    got = db.execute(sql_text(
        "SELECT transcript_status FROM youtube_videos WHERE youtube_video_id = :v"),
        {"v": vid}).fetchone()
    if not got or got[0] != status:
        raise RuntimeError(f"status did not persist (want {status}, got {got})")
    _TRANSCRIPT_CACHE.pop(vid, None)
    _PRED_CACHE.pop(vid, None)
    return inserted, status


# ── The job ─────────────────────────────────────────────────────────────────
def read_one(cfg: dict, video: dict) -> dict:
    """Both Gemini passes for one video. No DB. Returns the pieces."""
    v = read_video(cfg["key"], cfg["model"], video)
    text = " ".join(s["text"] for s in v["segments"])
    text_preds, text_usage = ([], {})
    if text and not v.get("quotes_only"):
        time.sleep(4)  # stay far under the per-minute request limit
        text_preds, text_usage = classify_text(cfg["key"], cfg["model"], video, text)
    return {"segments": v["segments"], "video_preds": v["predictions"],
            "text_preds": text_preds, "quotes_only": bool(v.get("quotes_only")),
            "merged": merge_predictions(v["predictions"], text_preds),
            "usage": [v["usage"], text_usage]}


def words_per_minute(segments: list, seconds) -> float | None:
    """Spoken words per minute of video in a Gemini transcript, or None when
    the video length is unknown. Normal speech is ~130-170 wpm."""
    if not seconds or seconds < 60:
        return None
    words = sum(len((s.get("text") or "").split()) for s in segments or [])
    return words / (seconds / 60.0)


def transcript_cut_off(got: dict, seconds, min_wpm: float) -> bool:
    """True when the transcript is far too short for the video (Gemini stopped
    early). Such a read must never be stored as 'no calls'."""
    if got.get("quotes_only"):
        return False  # calls-only fallback has no full transcript by design
    wpm = words_per_minute(got.get("segments"), seconds)
    return wpm is not None and wpm < min_wpm


def video_seconds_from_usage(usage: dict) -> int:
    for d in usage.get("promptTokensDetails") or []:
        if d.get("modality") == "VIDEO":
            # VIDEO tokens at low resolution include the audio: ~98 per second
            return int(d.get("tokenCount", 0) / LOW_RES_TOKENS_PER_SECOND)
    return 0


def run_gemini_reader(db=None, max_videos: int | None = None) -> dict:
    cfg = settings()
    if not cfg["enabled"]:
        _log("off (GEMINI_API_KEY unset or GEMINI_READER_MODE=off)")
        return {"skipped": "off"}
    own = db is None
    if own:
        from database import BgSessionLocal
        db = BgSessionLocal()
    try:
        install_shims()
        freed = release_stale_claims(db)
        if freed:
            _log(f"released {freed} stale claims")
        usage = load_usage(db)
        if usage.get("exhausted"):
            _log(f"free quota used up for Pacific day {_pacific_day()}; waiting")
            return {"skipped": "exhausted", "usage": usage}
        want = max_videos or cfg["max_per_run"]
        pool = candidate_videos(db, max(10, want * 4))
        details = youtube_details(cfg["yt_key"], [p["video_id"] for p in pool])
        done = 0
        for video in pool:
            if done >= want:
                break
            left = cfg["daily_seconds"] - usage["video_seconds"]
            vid = video["video_id"]
            if vid in usage.setdefault("failed_ids", []):
                continue  # failed once today: don't burn quota on it again
            d = details.get(vid)
            if details and d is None and vid in details.get("__checked__", ()):
                # Data API does not return it: private / removed.
                if claim(db, vid, video["old_status"]):
                    unclaim(db, vid, "video_unavailable")
                _log(f"{vid}: not public on YouTube -> video_unavailable")
                continue
            seconds = (d or {}).get("seconds")
            if d and d.get("live"):
                continue
            if seconds and seconds > cfg["max_video_seconds"]:
                continue  # long livestream: leave it for the PC worker
            if seconds and seconds > left:
                continue
            if left < 600:
                break
            published = (d or {}).get("published") or (
                video["stored_publish"].strftime("%Y-%m-%dT%H:%M:%SZ")
                if video["stored_publish"] else None)
            if not published:
                _log(f"{vid}: no upload date known, skipped")
                continue
            video["publish_iso"] = published
            if not claim(db, vid, video["old_status"]):
                continue  # the PC worker took it meanwhile
            try:
                got = read_one(cfg, video)
            except QuotaExhausted as e:
                unclaim(db, vid, video["old_status"])
                usage["exhausted"] = True
                save_usage(db, usage)
                _log(f"daily quota reached: {e}")
                break
            except VideoRejected as e:
                unclaim(db, vid, "video_unavailable" if "not public" in str(e).lower()
                        or "private" in str(e).lower() else video["old_status"])
                usage["errors"] += 1
                usage["failed_ids"] = (usage["failed_ids"] + [vid])[-200:]
                save_usage(db, usage)
                _log(f"{vid}: Gemini refused the video: {str(e)[:200]}")
                continue
            except Exception as e:
                unclaim(db, vid, video["old_status"])
                usage["errors"] += 1
                usage["failed_ids"] = (usage["failed_ids"] + [vid])[-200:]
                save_usage(db, usage)
                _log(f"{vid}: read failed: {type(e).__name__}: {str(e)[:200]}")
                continue
            used = seconds or video_seconds_from_usage(got["usage"][0])
            usage["video_seconds"] += int(used or 0)
            usage["requests"] += 2
            if got["segments"] and transcript_cut_off(got, seconds, cfg["min_wpm"]):
                # Cut-off transcript (seen on ~1 in 4 videos in the 2026-12-23
                # channel tryout): retry once, else leave the video unread.
                _log(f"{vid}: transcript cut off "
                     f"({words_per_minute(got['segments'], seconds):.0f} wpm), retrying once")
                try:
                    again = read_one(cfg, video)
                    usage["video_seconds"] += int(used or 0)
                    usage["requests"] += 2
                except Exception as e:
                    again = None
                    _log(f"{vid}: retry failed: {type(e).__name__}: {str(e)[:200]}")
                if again is None or transcript_cut_off(again, seconds, cfg["min_wpm"]):
                    unclaim(db, vid, "short_transcript")
                    usage["errors"] += 1
                    usage["failed_ids"] = (usage["failed_ids"] + [vid])[-200:]
                    save_usage(db, usage)
                    _log(f"{vid}: transcript still cut off -> short_transcript (not 'no calls')")
                    continue
                got = again
            if not got["segments"] and not got.get("quotes_only"):
                unclaim(db, vid, "empty_transcript")
                usage["errors"] += 1
                save_usage(db, usage)
                continue
            try:
                inserted, status = write_video(db, video, build_transcript_data(got["segments"]),
                                               got["merged"], cfg["model"],
                                               quotes_only=got.get("quotes_only", False))
            except Exception as e:
                unclaim(db, vid, video["old_status"])
                usage["errors"] += 1
                usage["failed_ids"] = (usage["failed_ids"] + [vid])[-200:]
                save_usage(db, usage)
                _log(f"{vid}: write failed: {type(e).__name__}: {str(e)[:200]}")
                continue
            usage["videos"] += 1
            usage["inserted"] += inserted
            save_usage(db, usage)
            done += 1
            _log(f"{vid} ({video['channel_name']}): video pass {len(got['video_preds'])}, "
                 f"text pass {len(got['text_preds'])}, merged {len(got['merged'])}, "
                 f"inserted {inserted}, status {status}, ~{used}s of video")
        _log(f"run done: {done} videos; today {usage['videos']} videos, "
             f"{usage['inserted']} calls, {usage['video_seconds'] / 3600:.1f} h of video")
        return {"videos": done, "usage": usage}
    finally:
        if own:
            db.close()


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    n = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    print(json.dumps(run_gemini_reader(max_videos=n), default=str, indent=1))
