"""Lines for the daily health email about the video collection.

Two sources, both read-only:

  1. The database itself: when a YouTube video was last read. Red when that
     is more than HEALTH_YT_SILENT_HOURS ago (default 24). Needs nothing
     from the collection machine, so it also catches a machine that is off.
  2. The row the collection machine's hourly check writes
     (config key evidence_hourly_last, scripts/evidence_report.py): videos
     read without their caption times on disk, a reader gone for more than
     two hours, the shared YouTube stop file, a database address sitting
     in a process's arguments, and a check that stopped reporting. No row yet means that report is not switched on: no lines.

health_lines() returns (name, ok, detail) like the other checks and never
raises; a failed read is rolled back and gives no line.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text as sql_text

CONFIG_KEY = "evidence_hourly_last"
READ_STATUSES = ("ok_inserted", "ok_no_predictions")
YT_SILENT_HOURS = float(os.getenv("HEALTH_YT_SILENT_HOURS", "24"))
REPORT_STALE_HOURS = float(os.getenv("HEALTH_EVIDENCE_REPORT_STALE_HOURS", "4"))
READER_DOWN_HOURS = 2.0


def _naive_utc(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if text[-1:] in ("Z", "z"):
            text = text[:-1] + "+00:00"
        try:
            value = datetime.fromisoformat(text)
        except ValueError:
            return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _hours(now: datetime, then: datetime) -> float:
    return (now - then).total_seconds() / 3600


def _last_read_line(db, now: datetime):
    last = _naive_utc(db.execute(sql_text(
        "SELECT MAX(processed_at) FROM youtube_videos "
        "WHERE transcript_status IN ('ok_inserted', 'ok_no_predictions')")).scalar())
    name = "יוטיוב: סרטון אחרון שנקרא"
    if last is None:
        return (name, False, "לא נמצא אף סרטון שנקרא")
    age = _hours(now, last)
    return (name, age <= YT_SILENT_HOURS,
            f"{last:%Y-%m-%d %H:%M} UTC, לפני {age:.0f} שעות (אדום מעל {YT_SILENT_HOURS:g})")


def _report_lines(db, now: datetime):
    row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"),
                     {"k": CONFIG_KEY}).first()
    if not row or not row[0]:
        return []
    try:
        rep = json.loads(row[0])
    except ValueError:
        return [("בדיקת זמני הכתוביות במחשב", False, "הדיווח האחרון אינו קריא")]
    out = []
    at = _naive_utc(rep.get("reported_at") or rep.get("at"))
    age = _hours(now, at) if at else None
    if age is None or age > REPORT_STALE_HOURS:
        when = f"{at:%Y-%m-%d %H:%M} UTC" if at else "לא ידוע"
        out.append(("בדיקת זמני הכתוביות במחשב", False,
                    f"דיווח אחרון {when}: המחשב כבוי, בהשהיה, או שהבדיקה השעתית הפסיקה לרוץ"))
        return out
    if rep.get("problem"):
        out.append(("בדיקת זמני הכתוביות במחשב", False, f"לא הצליחה לבדוק: {rep['problem']}"))
    else:
        missing = int(rep.get("missing_n") or len(rep.get("missing") or []))
        ids = ", ".join((rep.get("missing") or [])[:5])
        detail = (f"ב-{rep.get('hours', 24):g} שעות נקראו {rep.get('read', 0)} סרטונים, "
                  f"ל-{rep.get('with_times', 0)} יש זמני כתוביות שמורים, {missing} בלי; "
                  f"{rep.get('held', 0)} הוחזקו בשער")
        if missing and ids:
            detail += f". בלי זמנים: {ids}"
        out.append(("יוטיוב: סרטונים שנקראו בלי זמני כתוביות", missing == 0, detail))
    rd = rep.get("reader") or {}
    if rd:
        name = "העובד של יוטיוב במחשב"
        down = rd.get("down_hours")
        if rd.get("alive"):
            out.append((name, True, "רץ"))
        elif rd.get("alive") is None:
            out.append((name, False, "הבדיקה לא הצליחה לקרוא את רשימת התהליכים"))
        elif rd.get("stopped_on_purpose"):
            out.append((name, True, f"עצור בכוונה (קובץ העצירה קיים), {down} שעות"))
        else:
            out.append((name, down is not None and down <= READER_DOWN_HOURS,
                        f"לא רץ כבר {down} שעות (אדום מעל {READER_DOWN_HOURS:g}); "
                        f"נראה לאחרונה {rd.get('last_seen') or 'לא ידוע'}"))
        if rd.get("yt_blocked_since"):
            out.append(("יוטיוב: קובץ עצירה משותף", False,
                        f"קיים מאז {rd['yt_blocked_since']}: כל הבקשות ליוטיוב מהמחשב "
                        f"ממתינות עד שאדם מסיר אותו"))
    ad = rep.get("arguments")
    if isinstance(ad, dict):
        name = "מחשב: כתובת מסד הנתונים בפרטי תהליך"
        now_n, seen = ad.get("now"), int(ad.get("samples") or 0)
        if now_n is None:
            out.append((name, False, "הבדיקה לא הצליחה לקרוא את רשימת התהליכים"))
        elif not now_n and not seen and not ad.get("unreadable_lines"):
            out.append((name, True, f"לא נמצאה ב-{ad.get('hours', 24):g} השעות האחרונות"))
        else:
            parts = []
            if now_n:
                parts.append(f"עכשיו ב-{now_n} תהליכים ({ad.get('with_password_now') or 0} "
                             f"עם סיסמה; תוכנות: "
                             f"{', '.join(ad.get('programs_now') or []) or 'לא ידוע'})")
            if seen:
                parts.append(f"נראתה ב-{seen} דגימות של דקה ב-{ad.get('hours', 24):g} השעות "
                             f"האחרונות, אחרונה {ad.get('last_seen') or 'לא ידוע'} "
                             f"({ad.get('samples_with_password') or 0} עם סיסמה; תוכנות: "
                             f"{', '.join(ad.get('programs_seen') or []) or 'לא ידוע'})")
            if ad.get("unreadable_lines"):
                parts.append(f"{ad['unreadable_lines']} שורות בקובץ הדגימות אינן קריאות")
            out.append((name, False, "; ".join(parts)))
    return out


def health_lines(db, now: datetime | None = None) -> list[tuple[str, bool, str]]:
    now = now or datetime.utcnow()
    out = []
    for part in (_last_read_line, _report_lines):
        try:
            got = part(db, now)
            out.extend(got if isinstance(got, list) else [got])
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
    return out
