"""Daily data-health check: email the owner when the data stops flowing.

Why (2026-12-09): every data source died in June 2026 when payments lapsed,
and nobody noticed for months. Calls stopped arriving, prices went stale, and
jobs that read "no price" as "stock is gone" marked ~37k live calls delisted.

Runs once a day on the worker. Reads only (no writes). Sends an email when
any check is red; when all is green it sends a short "all OK" note once a
week (Sunday) so silence never means "the alert itself broke".

Env:
  HEALTH_ALERT_MODE   email (default) | log | off
  HEALTH_ALERT_EMAIL  recipient (default: SUPER_ADMIN_EMAIL)
  HEALTH_MIN_CALLS_3D fewest new calls in 3 days before it is red (default 30)
Cost: one Resend email a day at most (free tier is 3,000/month).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, date
from html import escape

from sqlalchemy import text as sql_text

from services.data_health import (
    MARKET_BAR_MAX_AGE_DAYS, MARKET_PROXY_TICKER, MAX_DELISTED_PER_RUN, market_data_fresh,
)

log = logging.getLogger(__name__)

MIN_CALLS_3D = int(os.getenv("HEALTH_MIN_CALLS_3D", "30"))
MIN_TICKERS_PER_DAY = 3000          # Massive grouped-daily covers ~10-12k US tickers
OVERDUE_RED = 100                   # overdue pending calls with zero scored in 48h
SOURCE_SILENT_HOURS = 48            # a source that ran but inserted nothing this long
HEARTBEAT_WEEKDAY = 6               # Sunday (Mon=0)
SCORED = "('hit','near','miss','correct','incorrect')"


def _one(db, q, **p):
    try:
        return db.execute(sql_text(q), p).scalar()
    except Exception as e:
        log.warning(f"[HealthAlert] query failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return None


def _check(name, ok, detail):
    return {"name": name, "ok": bool(ok), "detail": detail}


def build_report(db, now: datetime | None = None) -> dict:
    now = now or datetime.utcnow()
    today = now.date()
    checks = []

    # 1. Market prices are fresh (the outage brake keys off the same test).
    fresh, last, age = market_data_fresh(db, today)
    checks.append(_check(
        "מחירי שוק", fresh,
        f"המחיר האחרון של {MARKET_PROXY_TICKER} מ-{last} (לפני {age} ימים, מותר עד {MARKET_BAR_MAX_AGE_DAYS})"
        if last else f"אין מחירים של {MARKET_PROXY_TICKER} בכלל"))

    # 2. Price coverage on that day (a partial feed looks fresh for SPY only).
    if last:
        n_t = _one(db, "SELECT COUNT(*) FROM price_bars WHERE bar_date = :d", d=last) or 0
        checks.append(_check("כיסוי מחירים", n_t >= MIN_TICKERS_PER_DAY,
                             f"{n_t:,} מניות עם מחיר ב-{last} (צריך לפחות {MIN_TICKERS_PER_DAY:,})"))

    # 3. New calls keep arriving.
    recent = _one(db, "SELECT COUNT(*) FROM predictions WHERE prediction_date >= :a",
                  a=now - timedelta(days=3)) or 0
    base = _one(db, "SELECT COUNT(*) FROM predictions WHERE prediction_date >= :a AND prediction_date < :b",
                a=now - timedelta(days=33), b=now - timedelta(days=3)) or 0
    base_3d = base / 10.0
    ok_calls = recent >= MIN_CALLS_3D and (base_3d == 0 or recent >= 0.25 * base_3d)
    checks.append(_check("קריאות חדשות", ok_calls,
                         f"{recent:,} ב-3 הימים האחרונים (ממוצע קודם: {base_3d:,.0f} ל-3 ימים, מינימום {MIN_CALLS_3D})"))

    # 4. Calls get scored.
    scored = _one(db, f"SELECT COUNT(*) FROM predictions WHERE outcome IN {SCORED} AND evaluated_at >= :a",
                  a=now - timedelta(hours=48)) or 0
    overdue = _one(db, "SELECT COUNT(*) FROM predictions WHERE outcome = 'pending' "
                       "AND evaluation_date < :a AND COALESCE(evaluation_deferred, FALSE) = FALSE",
                   a=now - timedelta(days=3)) or 0
    checks.append(_check("דירוג קריאות", not (overdue >= OVERDUE_RED and scored == 0),
                         f"{scored:,} דורגו ב-48 שעות, {overdue:,} ממתינות יותר מ-3 ימים אחרי מועד הבדיקה"))

    # 5. No flood of "delisted" marks (the sign of the June bug).
    dl = _one(db, "SELECT COUNT(*) FROM predictions WHERE outcome = 'delisted' AND evaluated_at >= :a",
              a=now - timedelta(hours=24)) or 0
    held = _one(db, "SELECT COUNT(*) FROM predictions WHERE outcome = 'no_data' AND retry_count >= 5") or 0
    checks.append(_check("סימוני 'נמחקה'", dl <= MAX_DELISTED_PER_RUN,
                         f"{dl:,} סומנו ב-24 שעות; {held:,} מחכות (לא סומנו כי הבלם עצר או שהמניה עדיין נסחרת)"))

    # 6. Each source that is still scheduled actually inserts something.
    try:
        rows = db.execute(sql_text("""
            SELECT source,
                   MAX(started_at) AS last_run,
                   MAX(started_at) FILTER (WHERE items_inserted > 0) AS last_insert,
                   (ARRAY_AGG(error_message ORDER BY started_at DESC))[1] AS last_error
            FROM scraper_runs
            WHERE started_at >= :a
            GROUP BY source ORDER BY source
        """), {"a": now - timedelta(days=30)}).fetchall()
    except Exception as e:
        log.warning(f"[HealthAlert] scraper_runs read failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        rows = []
    for src, last_run, last_ins, err in rows:
        silent = last_ins is None or (now - last_ins) > timedelta(hours=SOURCE_SILENT_HOURS)
        detail = f"ריצה אחרונה {last_run:%Y-%m-%d %H:%M}, הכנסה אחרונה " + (
            f"{last_ins:%Y-%m-%d %H:%M}" if last_ins else "אין ב-30 יום")
        if err:
            detail += f". שגיאה אחרונה: {str(err)[:160]}"
        checks.append(_check(f"מקור: {src}", not silent, detail + " (UTC)"))

    # 7. The AI plug-in: no tool failing on more than 10% of its calls
    # yesterday (outcome counts since plug-in 0.24.2).
    try:
        from services.mcp_usage import failing_check
        ok_tools, detail = failing_check(db, today)
        checks.append(_check("תוסף ה-AI: כלים שנכשלים", ok_tools, detail))
    except Exception as e:
        log.warning(f"[HealthAlert] plug-in outcome read failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass

    # 8. price_bars sanity (weekend rows, repeated days, missing days, SPY vs a
    # second source). Added 2026-12-25 after a two-week one-day shift.
    try:
        from services.price_bars_check import health_lines
        for name, ok, detail in health_lines(db):
            checks.append(_check(name, ok, detail))
    except Exception as e:
        log.warning(f"[HealthAlert] price_bars check read failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass

    # 9. Nightly replay check (jobs/replay_check.py): verdicts follow from
    # their stored numbers, no Wall St copies, headlines and quotes about
    # the stored stock. Read from its last result; added 2026-12-25.
    try:
        from jobs.replay_check import health_lines as replay_lines
        for name, ok, detail in replay_lines(db, now):
            checks.append(_check(name, ok, detail))
    except Exception as e:
        log.warning(f"[HealthAlert] replay check read failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass

    # 10. Video collection (jobs/evidence_health.py): when a YouTube video
    # was last read, and, once the collection machine reports it, videos
    # read without caption times and a reader that is down. Added 2026-12-25.
    try:
        from jobs.evidence_health import health_lines as evidence_lines
        for name, ok, detail in evidence_lines(db, now):
            checks.append(_check(name, ok, detail))
    except Exception as e:
        log.warning(f"[HealthAlert] video collection read failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass

    red = [c for c in checks if not c["ok"]]
    info = []
    # Info only (never red): is anyone using the AI-assistant plug-in?
    try:
        from services.mcp_usage import summary_line
        line = summary_line(db, today)
        if line:
            info.append({"name": "שימוש בתוסף ה-AI", "detail": line})
    except Exception as e:
        log.warning(f"[HealthAlert] mcp usage read failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
    # Info only: what plug-in users asked for that Eidolum does not cover yet.
    try:
        from services.plugin_demand import summary_line as gaps_line
        line = gaps_line(db, now)
        if line:
            info.append({"name": "מה ביקשו בתוסף ואין לנו", "detail": line})
        from jobs.plugin_demand_pickup import summary_line as pickup_line
        line = pickup_line(db)
        if line:
            info.append({"name": "סרטונים שביקשו -> תור היוטיוב", "detail": line})
        from services.plugin_failures import summary_line as cases_line
        line = cases_line(db, now)
        if line:
            info.append({"name": "קריאות שנכשלו -> בדיקה חוזרת", "detail": line})
    except Exception as e:
        log.warning(f"[HealthAlert] plug-in gaps read failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
    return {"generated_at": now, "checks": checks, "red": red, "ok": not red, "info": info}


def render(report: dict) -> tuple[str, str]:
    n = len(report["red"])
    subject = (f"Eidolum: {n} בעיות בנתונים" if n else "Eidolum: הכול תקין (סיכום שבועי)")
    items = "".join(
        f'<li style="margin:6px 0"><b>{"✅" if c["ok"] else "🔴"} {escape(c["name"])}</b>: {escape(c["detail"])}</li>'
        for c in sorted(report["checks"], key=lambda c: c["ok"]))
    info = "".join(
        f'<li style="margin:6px 0"><b>ℹ️ {escape(i["name"])}</b>: {escape(i["detail"])}</li>'
        for i in report.get("info", []))
    html = (f'<div dir="rtl" style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5">'
            f'<p>{"נמצאו בעיות שצריך לבדוק:" if n else "כל הבדיקות עברו."}</p>'
            f'<ul style="padding-right:18px">{items}</ul>'
            + (f'<ul style="padding-right:18px">{info}</ul>' if info else '') +
            f'<p style="color:#888;font-size:12px">בדיקה יומית אוטומטית, '
            f'{report["generated_at"]:%Y-%m-%d %H:%M} UTC. רק קריאה, בלי שינויים.</p></div>')
    return subject, html


def _recipient() -> str:
    to = os.getenv("HEALTH_ALERT_EMAIL") or os.getenv("SUPER_ADMIN_EMAIL")
    if not to:
        try:
            from routers.admin_panel import SUPER_ADMIN_EMAIL as to
        except Exception:
            to = ""
    return to


HEALTH_ALERT_LAST_KEY = "health_alert_last"


def _remember(db, result: dict, now: datetime | None) -> dict:
    """Keep the outcome in config['health_alert_last'] for the admin page.

    12-26: the email had never gone out (no RESEND_API_KEY on the worker),
    and nothing showed it: the only trace was one log line a day. The admin
    overview now shows when the last email went out, or why none did."""
    try:
        import json
        rec = dict(result, at=(now or datetime.utcnow()).isoformat(timespec="seconds") + "Z")
        db.execute(sql_text(
            "INSERT INTO config (key, value) VALUES (:k, :v) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"),
            {"k": HEALTH_ALERT_LAST_KEY, "v": json.dumps(rec)})
        db.commit()
    except Exception as e:      # never let the record break the alert itself
        try:
            db.rollback()
        except Exception:
            pass
        log.warning(f"[HealthAlert] could not record the outcome: {e}")
    return result


def run_health_alert(db, now: datetime | None = None, force_send: bool = False) -> dict:
    return _remember(db, _run_health_alert(db, now, force_send), now)


def _run_health_alert(db, now: datetime | None = None, force_send: bool = False) -> dict:
    mode = os.getenv("HEALTH_ALERT_MODE", "email").lower()
    if mode == "off":
        return {"sent": False, "reason": "off"}
    report = build_report(db, now)
    for c in report["checks"]:
        log.info(f"[HealthAlert] {'OK ' if c['ok'] else 'RED'} {c['name']}: {c['detail']}")
    for i in report.get("info", []):
        log.info(f"[HealthAlert] INFO {i['name']}: {i['detail']}")
    print(f"[HealthAlert] {len(report['red'])} red of {len(report['checks'])} checks", flush=True)

    weekday = (now or datetime.utcnow()).weekday()
    want = force_send or bool(report["red"]) or weekday == HEARTBEAT_WEEKDAY
    if not want:
        return {"sent": False, "reason": "all ok", "red": 0}
    if mode != "email":
        return {"sent": False, "reason": f"mode={mode}", "red": len(report["red"])}

    to = _recipient()
    key = os.getenv("RESEND_API_KEY", "")
    if not to or not key:
        log.warning("[HealthAlert] not sent: RESEND_API_KEY or recipient missing")
        return {"sent": False, "reason": "no key/recipient", "red": len(report["red"])}
    subject, html = render(report)
    import resend
    resend.api_key = key
    from_email = os.getenv("FROM_EMAIL", "alerts@eidolum.com")
    resend.Emails.send({"from": f"Eidolum Health <{from_email}>", "to": [to],
                        "subject": subject, "html": html})
    return {"sent": True, "red": len(report["red"])}


if __name__ == "__main__":  # dry run: python -m jobs.health_alert
    from database import BgSessionLocal
    _db = BgSessionLocal()
    try:
        r = build_report(_db)
        for c in r["checks"]:
            print(("OK  " if c["ok"] else "RED ") + c["name"] + ": " + c["detail"])
        for i in r.get("info", []):
            print("INFO " + i["name"] + ": " + i["detail"])
    finally:
        _db.close()
