"""Daily "experts you follow" email (2026-12).

Once a day, every address that follows at least one expert gets ONE short
email, and only when something happened since the last run:

  - a new call by an expert they follow ("On Dec 14, 2026, expected NVDA to go up")
  - one of that expert's calls was checked ("✓ Right: ... went +12%, S&P +3%")

Followers come from analyst_subscriptions (the same table the Follow button
has always written): signed-in users through their account email, everyone
else through an email they confirmed by clicking the link we sent
(routers/follow_email.py). No new tables.

Safety:
  - FOLLOW_EMAILS=off (worker env) stops every follow email, confirm emails
    included. Default on: every recipient asked for it.
  - The run claims its time window in the `config` table before the first
    email goes out, so a restart or a second worker never sends twice, and a
    second run within 20 hours sends nothing.
  - At most FOLLOW_DIGEST_DAILY_CAP emails a day (default 80) so the free
    Resend plan (100 a day, shared with the health and investor emails) is
    never exceeded.
  - Copy reports what experts said and how it turned out. It never tells
    the reader to buy, sell or hold anything.
"""
import html as _html
import os
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import text as sql_text

from routers._prediction_filters import hedged_filter_sql
from services.follow_tokens import make_unsubscribe_token
from services.prediction_visibility import yt_visible_filter

SITE_URL = os.getenv("FRONTEND_URL", "https://www.eidolum.com").rstrip("/")
API_URL = os.getenv("API_BASE_URL", "https://api.eidolum.com").rstrip("/")
FROM_NAME = "Eidolum"
FROM_EMAIL = os.getenv("FOLLOW_FROM_EMAIL", os.getenv("FROM_EMAIL", "alerts@eidolum.com"))

STATE_KEY = "FOLLOW_DIGEST_LAST_RUN"
MIN_GAP = timedelta(hours=20)       # never two digests in one day
MAX_LOOKBACK = timedelta(hours=48)  # after an outage, don't dump a week at once
NEW_CALL_MAX_AGE = timedelta(days=14)   # backfilled old calls are not "new"
CHECKED_MAX_AGE = timedelta(days=30)    # re-scored old calls are not news
MAX_ITEMS_PER_EXPERT = 8

_RIGHT = ("hit", "correct")
_CLOSE = ("near",)
_WRONG = ("miss", "incorrect")

NOT_ADVICE = ("Eidolum reports what was said and what happened. "
              "It is not investment advice.")


def emails_enabled() -> bool:
    return os.getenv("FOLLOW_EMAILS", "on").strip().lower() not in ("off", "0", "false", "no")


def daily_cap() -> int:
    try:
        return max(0, int(os.getenv("FOLLOW_DIGEST_DAILY_CAP", "80")))
    except ValueError:
        return 80


# ── wording ──────────────────────────────────────────────────────────────────

def _dir_words(direction: str) -> str:
    return {"bullish": "to go up", "bearish": "to go down"}.get(direction, "to hold steady")


def _pct(v) -> str:
    if v is None:
        return ""
    v = float(v)
    return f"{'+' if v >= 0 else ''}{round(v)}%"


def _money(v) -> str:
    if v is None:
        return ""
    v = float(v)
    return f"${v:,.0f}" if v >= 100 else f"${v:,.2f}"


def _date(d) -> str:
    if d is None:
        return ""
    return f"{d:%b} {d.day}, {d.year}"


def new_call_line(name: str, c: dict) -> str:
    s = f"On {_date(c.get('prediction_date'))}, expected {c['ticker']} {_dir_words(c['direction'])}"
    if c.get("target_price"):
        s += f" (target {_money(c['target_price'])})"
    return s + "."


def checked_line(name: str, c: dict) -> tuple[str, str]:
    """(mark, sentence) for one checked call."""
    o = c.get("outcome")
    mark = "✓ Right" if o in _RIGHT else ("≈ Close" if o in _CLOSE else "✗ Wrong")
    s = f"On {_date(c.get('prediction_date'))}, expected {c['ticker']} {_dir_words(c['direction'])}."
    # actual_return is the call's gain (a right "down" call is positive);
    # the sentence says what the stock did, so flip it back for down calls.
    gain = c.get("actual_return")
    moved = _pct(-float(gain) if gain is not None and c.get("direction") == "bearish" else gain)
    if moved:
        s += f" It went {moved}"
        spx = _pct(c.get("sp500_return"))
        s += f" (S&P 500 {spx})." if spx else "."
    return mark, s


def subject_for(experts: list) -> str:
    n_new = sum(len(e["new"]) for e in experts)
    n_chk = sum(len(e["checked"]) for e in experts)
    parts = []
    if n_new:
        parts.append(f"{n_new} new call{'s' if n_new != 1 else ''}")
    if n_chk:
        parts.append(f"{n_chk} checked")
    what = ", ".join(parts)
    if len(experts) == 1:
        return f"{experts[0]['name']}: {what}"
    return f"Forecasters you follow: {what}"


def build_email(email: str, experts: list) -> dict:
    """experts: [{id, name, new: [call], checked: [call]}] with at least one
    item between them. Returns {subject, html, text, unsubscribe_url,
    one_click_url}."""
    token = make_unsubscribe_token(email)
    unsub_url = f"{SITE_URL}/follow?unsubscribe={token}"
    one_click = f"{API_URL}/api/follow-email/unsubscribe?token={token}"
    esc = _html.escape

    blocks, text = [], []
    for e in experts:
        url = f"{SITE_URL}/forecaster/{e['id']}"
        rows, trows = [], []
        for c in e["checked"][:MAX_ITEMS_PER_EXPERT]:
            mark, s = checked_line(e["name"], c)
            color = "#15803d" if mark.startswith("✓") else ("#a16207" if mark.startswith("≈") else "#b91c1c")
            rows.append(f'<tr><td style="padding:4px 10px 4px 0;white-space:nowrap;color:{color};'
                        f'font-weight:600;vertical-align:top">{esc(mark)}</td>'
                        f'<td style="padding:4px 0;color:#111">{esc(s)}</td></tr>')
            trows.append(f"  {mark}: {s}")
        for c in e["new"][:MAX_ITEMS_PER_EXPERT]:
            s = new_call_line(e["name"], c)
            rows.append('<tr><td style="padding:4px 10px 4px 0;white-space:nowrap;color:#555;'
                        f'font-weight:600;vertical-align:top">New</td>'
                        f'<td style="padding:4px 0;color:#111">{esc(s)}</td></tr>')
            trows.append(f"  New: {s}")
        extra = len(e["checked"]) + len(e["new"]) - len(rows)
        more = (f'<p style="margin:6px 0 0;color:#555;font-size:13px">+{extra} more on the page.</p>'
                if extra > 0 else "")
        blocks.append(
            f'<div style="margin:0 0 22px">'
            f'<p style="margin:0 0 6px;font-size:16px;font-weight:600;color:#111">{esc(e["name"])}</p>'
            f'<table role="presentation" style="border-collapse:collapse;font-size:14px;line-height:1.45">'
            f'{"".join(rows)}</table>{more}'
            f'<p style="margin:8px 0 0;font-size:13px"><a href="{esc(url)}" style="color:#0f766e">'
            f'See every call by {esc(e["name"])}</a></p></div>')
        text.append(f"{e['name']}\n" + "\n".join(trows) + f"\n  {url}\n")

    html = (
        '<!doctype html><html><body style="margin:0;background:#fff">'
        '<div style="max-width:560px;margin:0 auto;padding:24px 20px;'
        'font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#111">'
        '<p style="margin:0 0 18px;font-size:13px;color:#555">Eidolum · forecasters you follow</p>'
        f'{"".join(blocks)}'
        '<hr style="border:none;border-top:1px solid #e5e5e5;margin:20px 0">'
        f'<p style="margin:0 0 8px;font-size:12px;color:#666">{esc(NOT_ADVICE)}</p>'
        '<p style="margin:0;font-size:12px;color:#666">You get this because you clicked Follow on '
        'Eidolum. At most one email a day. '
        f'<a href="{esc(unsub_url)}" style="color:#666">Unsubscribe</a></p>'
        '</div></body></html>')
    plain = ("Forecasters you follow on Eidolum\n\n" + "\n".join(text) + "\n" + NOT_ADVICE +
             f"\nUnsubscribe: {unsub_url}\n")
    return {"subject": subject_for(experts), "html": html, "text": plain,
            "unsubscribe_url": unsub_url, "one_click_url": one_click}


# ── data ─────────────────────────────────────────────────────────────────────

def _visible() -> str:
    return f" AND {yt_visible_filter('p')}{hedged_filter_sql('p')}"


def load_followers(db) -> dict:
    """{email: {forecaster_id: name}} for every follow with a usable email."""
    rows = db.execute(sql_text(
        "SELECT LOWER(COALESCE(NULLIF(s.email, ''), u.email)) AS email, f.id, f.name "
        "FROM analyst_subscriptions s "
        "LEFT JOIN users u ON u.id = s.user_id "
        "JOIN forecasters f ON LOWER(f.name) = LOWER(s.forecaster_name)")).fetchall()
    out = defaultdict(dict)
    for email, fid, name in rows:
        if email:
            out[email][fid] = name
    return dict(out)


def load_events(db, forecaster_ids, since, until) -> dict:
    """{forecaster_id: {"new": [...], "checked": [...]}} inside the window."""
    if not forecaster_ids:
        return {}
    ids = list(forecaster_ids)
    cols = ("p.forecaster_id, p.ticker, p.direction, p.target_price, p.prediction_date, "
            "p.outcome, p.actual_return, p.sp500_return")
    new_rows = db.execute(sql_text(
        f"SELECT {cols} FROM predictions p "
        "WHERE p.forecaster_id = ANY(:ids) AND p.created_at >= :since AND p.created_at < :until "
        "AND p.prediction_date >= :fresh" + _visible() +
        " ORDER BY p.prediction_date DESC, p.id DESC"),
        {"ids": ids, "since": since, "until": until, "fresh": until - NEW_CALL_MAX_AGE}).fetchall()
    chk_rows = db.execute(sql_text(
        f"SELECT {cols} FROM predictions p "
        "WHERE p.forecaster_id = ANY(:ids) AND p.evaluated_at >= :since AND p.evaluated_at < :until "
        "AND p.outcome IN ('hit','correct','near','miss','incorrect') "
        "AND p.evaluation_date >= :fresh" + _visible() +
        " ORDER BY p.evaluated_at DESC, p.id DESC"),
        {"ids": ids, "since": since, "until": until, "fresh": until - CHECKED_MAX_AGE}).fetchall()
    out = defaultdict(lambda: {"new": [], "checked": []})
    keys = ("forecaster_id", "ticker", "direction", "target_price", "prediction_date",
            "outcome", "actual_return", "sp500_return")
    for kind, rows in (("new", new_rows), ("checked", chk_rows)):
        seen = set()
        for r in rows:
            c = dict(zip(keys, r))
            k = (c["forecaster_id"], c["ticker"], c["direction"], c["prediction_date"])
            if k in seen:   # same call reported twice (dupe rows): show once
                continue
            seen.add(k)
            out[c["forecaster_id"]][kind].append(c)
    return dict(out)


def plan_emails(followers: dict, events: dict) -> list:
    """[(email, experts)] for everyone with at least one item, experts sorted
    by name. Pure: no DB, no sending."""
    plan = []
    for email in sorted(followers):
        experts = []
        for fid, name in followers[email].items():
            ev = events.get(fid)
            if ev and (ev["new"] or ev["checked"]):
                experts.append({"id": fid, "name": name, "new": ev["new"], "checked": ev["checked"]})
        if experts:
            experts.sort(key=lambda e: e["name"].lower())
            plan.append((email, experts))
    return plan


# ── run claim (config table) ─────────────────────────────────────────────────

def _read_last(db):
    row = db.execute(sql_text("SELECT value FROM config WHERE key = :k"), {"k": STATE_KEY}).first()
    if not row or not row[0]:
        return None, None
    try:
        return datetime.fromisoformat(row[0]), row[0]
    except ValueError:
        return None, row[0]


def claim_window(db, now: datetime):
    """Atomically take (since, until) for this run, or None when a run already
    happened in the last 20 hours or another worker got there first."""
    last, raw = _read_last(db)
    if last is not None and now - last < MIN_GAP:
        return None
    since = max(last, now - MAX_LOOKBACK) if last else now - timedelta(hours=24)
    stamp = now.isoformat(timespec="seconds")
    if raw is None:
        res = db.execute(sql_text(
            "INSERT INTO config (key, value) VALUES (:k, :v) ON CONFLICT (key) DO NOTHING"),
            {"k": STATE_KEY, "v": stamp})
    else:
        res = db.execute(sql_text(
            "UPDATE config SET value = :v WHERE key = :k AND value = :old"),
            {"k": STATE_KEY, "v": stamp, "old": raw})
    db.commit()
    if res.rowcount != 1:
        return None
    return since, now


# ── sending ──────────────────────────────────────────────────────────────────

def send_one(to: str, msg: dict) -> None:
    import resend
    resend.api_key = os.getenv("RESEND_API_KEY", "")
    if not resend.api_key:
        raise RuntimeError("RESEND_API_KEY is not set")
    resend.Emails.send({
        "from": f"{FROM_NAME} <{FROM_EMAIL}>",
        "to": [to],
        "subject": msg["subject"],
        "html": msg["html"],
        "text": msg["text"],
        "headers": {
            "List-Unsubscribe": f"<{msg['one_click_url']}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    })


def run_follow_digest(db, now: datetime | None = None, sender=send_one) -> dict:
    if not emails_enabled():
        return {"status": "off"}
    if not os.getenv("RESEND_API_KEY") and sender is send_one:
        return {"status": "no_resend_key"}
    now = now or datetime.utcnow()
    window = claim_window(db, now)
    if window is None:
        return {"status": "already_ran"}
    since, until = window
    followers = load_followers(db)
    fids = {fid for m in followers.values() for fid in m}
    plan = plan_emails(followers, load_events(db, fids, since, until))
    cap = daily_cap()
    sent, failed = 0, 0
    for email, experts in plan[:cap]:
        try:
            sender(email, build_email(email, experts))
            sent += 1
        except Exception as e:
            failed += 1
            print(f"[follow_digest] send failed: {type(e).__name__}: {e}")
    over = max(0, len(plan) - cap)
    if over:
        print(f"[follow_digest] daily cap {cap} reached; {over} followers skipped today")
    return {"status": "ok", "since": since.isoformat(), "until": until.isoformat(),
            "followers": len(followers), "due": len(plan), "sent": sent,
            "failed": failed, "over_cap": over}
