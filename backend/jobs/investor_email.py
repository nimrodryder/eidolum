"""investor_email.py — the weekly investor email: build, store, send.

WORDING RULE (owner decision, 2026-12-08): the email REPORTS what named
analysts said and how those calls did. It never tells the reader what to do:
no "buy this", "our picks", "we would", "your money". Every stock is shown
with the analysts behind it, and the not-advice notice appears at the top and
at the bottom. tests/test_investor_picks.py pins this.

What goes out each week:
  1. the live scorecard (how the published portfolios did vs the S&P 500);
  2. the current portfolio (rebuilt every 4 weeks) and each stock's return
     since it was added;
  3. new bullish calls this week from proven analysts on widely covered stocks;
  4. new bullish calls this week from the worst-ranked analysts ("ignore");
  5. the risk note — always, in full.

SENDING IS OFF BY DEFAULT. The env var INVESTOR_EMAIL_MODE decides what the
weekly worker job may do on its own:

    off    (default) nothing. Admin endpoints still work by hand.
    draft  build the monthly portfolio and the weekly issue as DRAFTS so an
           admin can preview them. Publishes nothing, sends nothing.
    auto   also publish a fresh-data portfolio and send the weekly issue to
           subscribers.

Whatever the mode, nothing is published or sent automatically from stale data
(no new analyst calls, missing prices), and an issue is sent at most once.
Every recipient gets their own message with their own unsubscribe link.
"""
from __future__ import annotations

import html as _html
import os
import time
from datetime import date, timedelta

from sqlalchemy import text as sql_text

from jobs import investor_picks_job as picks_job

SITE_URL = "https://www.eidolum.com"
FROM_EMAIL = os.getenv("INVESTOR_FROM_EMAIL", os.getenv("FROM_EMAIL", "weekly@eidolum.com"))
FROM_NAME = "Eidolum Investor Weekly"
_ISSUES, _SUBS = "investor_email_issues", "investor_email_subscribers"
UNSUB_PLACEHOLDER = "{{UNSUBSCRIBE_URL}}"

# The simulation figures quoted in the risk note. They come from replaying
# services/investor_picks.py over 2012-07..2026-11 on four different starting
# weeks (2026-12-09, after adding min_top_bulls=1). Update them here if the
# rule or the replay changes.
BACKTEST = {
    "period": "July 2012 to November 2026",
    "rule_per_year": "26% to 33%",
    "sp500_per_year": "12%",
    "worst_drop": "33%",
    "live_first_months": "9% to 20%",
    "live_sp500": "2% to 7%",
}


def mode() -> str:
    m = os.getenv("INVESTOR_EMAIL_MODE", "off").strip().lower()
    return m if m in ("off", "draft", "auto") else "off"


# ── rendering ────────────────────────────────────────────────────────────────

def _e(x) -> str:
    return _html.escape("" if x is None else str(x))


def _nice_date(iso) -> str:
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%b %-d, %Y")
    except ValueError:
        return str(iso)


def _signed(pct, digits: int = 1) -> str:
    if pct is None:
        return "&ndash;"
    return f"{pct:+.{digits}f}%"


def _color(pct) -> str:
    if pct is None:
        return "#6b7280"
    return "#0a7f5a" if pct >= 0 else "#c0392b"


# Where an analyst publishes. Most analysts have no firm on record, so the
# reader is told at least what kind of source the name is.
_SOURCE_LABEL = {"institutional": "Wall Street", "youtube": "YouTube", "x": "X"}


def _analyst(row) -> str:
    name = row.get("name") or "Analyst"
    firm = row.get("firm")
    label = firm if firm and firm != name else _SOURCE_LABEL.get(str(row.get("platform") or "").lower())
    return f"{_e(name)} ({_e(label)})" if label else _e(name)


_TD = "padding:9px 8px;border-bottom:1px solid #e5e7eb;font-size:14px;vertical-align:top"
_TH = "padding:6px 8px;text-align:left;font-size:11px;color:#6b7280;text-transform:uppercase;letter-spacing:.04em"
_H2 = "margin:28px 0 6px;font-size:17px;color:#111827"

NOT_ADVICE_SHORT = (
    "A weekly report of what stock analysts said in public and how their past calls turned out. "
    "It is not investment advice and not a recommendation to buy or sell anything."
)
NOT_ADVICE_FULL = (
    "Eidolum does not give investment advice. This email only reports what analysts said in public "
    "and measures how their past calls performed. Nothing here is a recommendation to buy, sell or "
    "hold any security, and nothing here replaces advice that takes your own situation and needs "
    "into account. The opinions shown belong to the analysts named next to them. "
    "Any decision you make is your own."
)
_NOTE = "margin:0 0 10px;font-size:13px;color:#6b7280;line-height:1.5"


def _picks_table(picks: list, returns: dict) -> str:
    rows = ""
    for p in picks:
        ret = returns.get((p["ticker"], p["bucket"]))
        backers = ", ".join(_analyst(b) for b in (p.get("backers") or [])[:2])
        rows += (
            f'<tr><td style="{_TD}"><a href="{SITE_URL}/asset/{_e(p["ticker"])}" '
            f'style="color:#111827;font-weight:700;text-decoration:none;font-family:monospace">'
            f'{_e(p["ticker"])}</a><div style="font-size:12px;color:#6b7280">{_e(p.get("sector"))}</div></td>'
            f'<td style="{_TD};text-align:right;white-space:nowrap">{p["weight"] * 100:.1f}%</td>'
            f'<td style="{_TD};text-align:right;white-space:nowrap;color:{_color(ret)};font-weight:600">'
            f'{_signed(ret)}</td>'
            f'<td style="{_TD};font-size:12px;color:#4b5563">{backers or "&ndash;"}</td></tr>'
        )
    return (
        '<table role="presentation" style="width:100%;border-collapse:collapse">'
        f'<tr><th style="{_TH}">Stock</th><th style="{_TH};text-align:right">List weight</th>'
        f'<th style="{_TH};text-align:right">Since listed</th><th style="{_TH}">Bullish analysts</th></tr>'
        f'{rows}</table>'
    )


def _calls_table(rows: list, kind: str) -> str:
    out = ""
    for r in rows:
        tgt = f'target ${r["target_price"]:,.0f}' if r.get("target_price") else ""
        track = f'{r["analyst_alpha"]:+.1f}% vs S&amp;P 500 over {r["analyst_calls"]} calls'
        out += (
            f'<tr><td style="{_TD}"><a href="{SITE_URL}/asset/{_e(r["ticker"])}" '
            f'style="color:#111827;font-weight:700;text-decoration:none;font-family:monospace">'
            f'{_e(r["ticker"])}</a><div style="font-size:12px;color:#6b7280">{_e(tgt)}</div></td>'
            f'<td style="{_TD}">{_analyst(r)}'
            f'<div style="font-size:12px;color:{"#0a7f5a" if kind == "fresh" else "#c0392b"}">'
            f'Past 2 years: {track}</div></td></tr>'
        )
    return f'<table role="presentation" style="width:100%;border-collapse:collapse">{out}</table>'


def render_html(ctx: dict) -> str:
    """ctx: issue_date, run (with picks) or None, scorecard, fresh, ignore,
    data_problems (list). Returns the full email HTML with an unsubscribe
    placeholder that send-time replaces per recipient."""
    run, sc = ctx.get("run"), ctx.get("scorecard") or {}
    issue_date = ctx["issue_date"]
    parts = []

    # scorecard strip
    if sc.get("live") and sc.get("inception_date") and sc.get("portfolio_return_pct") is not None:
        p, b = sc["portfolio_return_pct"], sc.get("benchmark_return_pct")
        parts.append(
            '<table role="presentation" style="width:100%;border-collapse:collapse;margin:4px 0 0">'
            '<tr>'
            f'<td style="padding:14px;background:#f3f4f6;border-radius:8px 0 0 8px;width:50%">'
            f'<div style="font-size:12px;color:#6b7280">Tracked list since {_e(_nice_date(sc["inception_date"]))}</div>'
            f'<div style="font-size:26px;font-weight:700;color:{_color(p)}">{_signed(p)}</div></td>'
            f'<td style="padding:14px;background:#f3f4f6;border-radius:0 8px 8px 0;width:50%">'
            f'<div style="font-size:12px;color:#6b7280">S&amp;P 500, same dates</div>'
            f'<div style="font-size:26px;font-weight:700;color:{_color(b)}">{_signed(b)}</div></td>'
            '</tr></table>'
            f'<p style="{_NOTE};margin-top:8px">Subscribers see the current list first. Every closed list, winners and losers, '
            f'is on the <a href="{SITE_URL}/investor" style="color:#0a7f5a">public scorecard</a>.</p>'
        )
    else:
        parts.append(
            f'<p style="{_NOTE}">The live scorecard starts with the first published list. '
            f'It will be public at <a href="{SITE_URL}/investor" style="color:#0a7f5a">eidolum.com/investor</a>.</p>'
        )

    # portfolio
    if run and run.get("picks"):
        returns = {}
        for period in sc.get("periods") or []:
            if period.get("run_id") == run["id"]:
                returns = {(k["ticker"], k["bucket"]): k["return_pct"] for k in period["picks"]}
        sat = [dict(p) for p in run["picks"] if p["bucket"] == "satellite"]
        core = [p for p in run["picks"] if p["bucket"] == "core"]
        # a stock that is both one of the three strongest and the best of its
        # sector is shown once, in the first table, with its combined weight
        strongest = {p["ticker"]: p for p in sat}
        both = [p for p in core if p["ticker"] in strongest]
        for p in both:
            strongest[p["ticker"]]["weight"] += p["weight"]
        core = [p for p in core if p["ticker"] not in strongest]
        eff = run.get("effective_date") or run.get("as_of_date")
        nxt = (date.fromisoformat(run["as_of_date"]) + timedelta(days=picks_job.REBUILD_EVERY_DAYS)).isoformat()
        parts.append(f'<h2 style="{_H2}">Stocks the top-ranked analysts back most</h2>')
        parts.append(
            f'<p style="{_NOTE}">Listed {_e(_nice_date(eff))}. A fixed rule rebuilds this list every four weeks; '
            f'next rebuild around {_e(_nice_date(nxt))}. Each stock is shown with analysts who are bullish on it. '
            'The weights are only how we add the list up to compare it with the S&amp;P 500.</p>')
        if sat:
            parts.append(
                '<p style="margin:14px 0 4px;font-size:14px;font-weight:700;color:#111827">'
                'Three stocks with the strongest analyst backing</p>')
            parts.append(_picks_table(sat, returns))
        if core:
            parts.append(
                '<p style="margin:18px 0 4px;font-size:14px;font-weight:700;color:#111827">'
                'Most-backed stock in each sector</p>')
            if both:
                parts.append(
                    f'<p style="{_NOTE}">'
                    + "; ".join(f'{_e(p.get("sector"))}: {_e(p["ticker"])}' for p in both)
                    + ' (already listed above, weight includes its sector share).</p>')
            parts.append(_picks_table(core, returns))
    else:
        parts.append(f'<h2 style="{_H2}">Stocks the top-ranked analysts back most</h2>')
        parts.append(f'<p style="{_NOTE}">No list has been published yet.</p>')

    # fresh calls
    parts.append(f'<h2 style="{_H2}">What top-ranked analysts said this week</h2>')
    if ctx.get("fresh"):
        parts.append(
            f'<p style="{_NOTE}">Bullish calls made this week by analysts in the top 20% of our ranking, '
            'on widely followed stocks. These are not part of the tracked list.</p>')
        parts.append(_calls_table(ctx["fresh"], "fresh"))
    else:
        parts.append(f'<p style="{_NOTE}">None this week.</p>')

    # ignore
    parts.append(f'<h2 style="{_H2}">What the lowest-ranked analysts said this week</h2>')
    if ctx.get("ignore"):
        parts.append(
            f'<p style="{_NOTE}">Bullish calls made this week by analysts in the bottom 20% of our ranking. '
            'In our history, calls like these trailed the market in 11 of 14 years.</p>')
        parts.append(_calls_table(ctx["ignore"], "ignore"))
    else:
        parts.append(f'<p style="{_NOTE}">None this week.</p>')

    # how + risk
    bt = BACKTEST
    parts.append(f'<h2 style="{_H2}">How the list is built</h2>')
    parts.append(
        f'<p style="{_NOTE}">We rank analysts by how much their past buy calls beat the S&amp;P 500 over the '
        'following 13 weeks, not by how often they were "right". A stock scores high when well-ranked '
        'analysts are bullish on it, and it has to be rising over the last six months. Every four weeks the '
        'rule lists the highest-scoring stock in each of the 11 sectors, plus the three highest overall from '
        'different industries. No person chooses the stocks.</p>')
    parts.append(
        '<div style="margin:18px 0 0;padding:14px;border:1px solid #f0c36d;background:#fffbeb;border-radius:8px">'
        '<p style="margin:0 0 6px;font-size:14px;font-weight:700;color:#92400e">Not investment advice</p>'
        '<p style="margin:0;font-size:13px;color:#78350f;line-height:1.55">'
        f'{NOT_ADVICE_FULL} '
        f'In a simulation over {bt["period"]} a list built by this rule returned {bt["rule_per_year"]} a year, against '
        f'{bt["sp500_per_year"]} for the S&amp;P 500. That is a simulation: the rule was chosen after looking '
        f'at the same history, real trading costs and taxes are not included, and at its worst the simulated '
        f'list fell {bt["worst_drop"]}. In its first live months (June to November 2026) the same rule '
        f'lost {bt["live_first_months"]}, while the S&amp;P 500 lost {bt["live_sp500"]}. Past results do not '
        'predict future results.</p></div>')

    parts.insert(0, f'<p style="{_NOTE};margin:0 0 14px">{NOT_ADVICE_SHORT}</p>')

    if ctx.get("data_problems"):
        parts.insert(0,
            '<div style="margin:0 0 14px;padding:12px;border:1px solid #c0392b;background:#fdecea;'
            'border-radius:8px;font-size:13px;color:#7f1d1d"><b>Draft only, data is stale:</b> '
            + "; ".join(_e(x) for x in ctx["data_problems"]) + '</div>')

    body = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eidolum Investor Weekly</title></head>
<body style="margin:0;padding:0;background:#eef0f2">
<div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;max-width:620px;margin:0 auto;background:#ffffff;color:#111827">
  <div style="background:#0d1a0d;padding:22px 24px">
    <div style="font-size:21px;font-weight:700;color:#ffffff">Eidolum <span style="color:#00c896">Investor Weekly</span></div>
    <div style="font-size:13px;color:#9ca3af;margin-top:4px">{_e(issue_date.strftime("%B %-d, %Y"))}</div>
  </div>
  <div style="padding:20px 24px 26px">
{body}
  </div>
  <div style="padding:16px 24px;border-top:1px solid #e5e7eb;font-size:12px;color:#6b7280;line-height:1.5">
    Not investment advice. You are receiving this because you signed up for the investor email at eidolum.com.
    <a href="{UNSUB_PLACEHOLDER}" style="color:#6b7280">Unsubscribe</a>
  </div>
</div>
</body></html>"""


# ── building an issue ────────────────────────────────────────────────────────

def build_issue(db, today: date | None = None, run_id: int | None = None) -> dict:
    """Assemble this week's issue. Reads only. With run_id, previews that run
    (even a draft); otherwise uses the latest PUBLISHED run."""
    today = today or date.today()
    if not picks_job.tables_ready(db):
        return {"ok": False, "reason": "not_set_up"}
    run = picks_job.get_run(db, run_id=run_id) if run_id else picks_job.get_run(db, status="published")
    week = picks_job.compute(db, today)
    sc = picks_job.scorecard(db, today)
    problems = list(week["diagnostics"]["problems"])
    # only the staleness of the weekly sections matters here; the portfolio's
    # own freshness was judged when it was built
    weekly_stale = any(p.startswith("no ") for p in problems)
    ctx = {
        "issue_date": today, "run": run, "scorecard": sc,
        "fresh": week["fresh"], "ignore": week["ignore"],
        "data_problems": [p for p in problems if p.startswith("no ")] if weekly_stale else [],
    }
    return {
        "ok": True,
        "subject": f"Eidolum Investor Weekly: {today.strftime('%b %-d, %Y')}",
        "html": render_html(ctx),
        "run_id": run["id"] if run else None,
        "run_published": bool(run and run["status"] == "published"),
        "data_fresh": not weekly_stale,
        "n_fresh": len(week["fresh"]), "n_ignore": len(week["ignore"]),
    }


def store_issue(db, issue: dict, today: date | None = None) -> int:
    """Save (or refresh) this week's unsent issue. A sent issue is immutable."""
    today = today or date.today()
    row = db.execute(sql_text(
        f"SELECT id, sent_at FROM {_ISSUES} WHERE issue_date = :d"), {"d": today}).first()
    if row and row[1] is not None:
        return row[0]
    if row:
        db.execute(sql_text(
            f"UPDATE {_ISSUES} SET subject = :s, html = :h, run_id = :r, created_at = NOW() WHERE id = :id"),
            {"s": issue["subject"], "h": issue["html"], "r": issue["run_id"], "id": row[0]})
        db.commit()
        return row[0]
    iid = db.execute(sql_text(
        f"INSERT INTO {_ISSUES} (issue_date, run_id, subject, html) VALUES (:d, :r, :s, :h) RETURNING id"),
        {"d": today, "r": issue["run_id"], "s": issue["subject"], "h": issue["html"]}).scalar()
    db.commit()
    return iid


# ── sending ──────────────────────────────────────────────────────────────────

def _unsubscribe_url(token: str) -> str:
    return f"{SITE_URL}/investor?unsubscribe={token}"


def _send_one(to: str, subject: str, html: str, token: str | None) -> bool:
    import resend
    resend.api_key = os.getenv("RESEND_API_KEY", "")
    if not resend.api_key:
        raise RuntimeError("RESEND_API_KEY is not set")
    url = _unsubscribe_url(token) if token else f"{SITE_URL}/investor"
    payload = {
        "from": f"{FROM_NAME} <{FROM_EMAIL}>",
        "to": [to],
        "subject": subject,
        "html": html.replace(UNSUB_PLACEHOLDER, url),
    }
    if token:
        payload["headers"] = {"List-Unsubscribe": f"<{url}>"}
    resend.Emails.send(payload)
    return True


def send_test(db, to: str, today: date | None = None, run_id: int | None = None) -> dict:
    """Send the current issue to ONE address, marked as a test. Touches no
    subscriber and records nothing as sent."""
    issue = build_issue(db, today, run_id=run_id)
    if not issue.get("ok"):
        return issue
    _send_one(to, "[TEST] " + issue["subject"], issue["html"], None)
    return {"ok": True, "to": to, "subject": issue["subject"]}


def active_subscribers(db) -> list:
    rows = db.execute(sql_text(
        f"SELECT email, token FROM {_SUBS} WHERE unsubscribed_at IS NULL ORDER BY id")).fetchall()
    return [(r[0], r[1]) for r in rows]


def send_issue(db, today: date | None = None, force_stale: bool = False) -> dict:
    """Send this week's issue to every active subscriber, once.

    Refuses when: no published portfolio, the weekly data is stale (unless
    force_stale), or this week's issue was already sent. The issue is claimed
    (sent_at set) BEFORE the first email goes out, so a crash or a second
    worker can never send it twice.
    """
    today = today or date.today()
    issue = build_issue(db, today)
    if not issue.get("ok"):
        return issue
    if not issue["run_published"]:
        return {"ok": False, "reason": "no_published_portfolio"}
    if not issue["data_fresh"] and not force_stale:
        return {"ok": False, "reason": "stale_data"}
    issue_id = store_issue(db, issue, today)
    claimed = db.execute(sql_text(
        f"UPDATE {_ISSUES} SET sent_at = NOW(), recipients = 0 WHERE id = :id AND sent_at IS NULL"),
        {"id": issue_id}).rowcount
    db.commit()
    if not claimed:
        return {"ok": False, "reason": "already_sent", "issue_id": issue_id}
    row = db.execute(sql_text(f"SELECT subject, html FROM {_ISSUES} WHERE id = :id"), {"id": issue_id}).first()
    sent, failed = 0, 0
    for email, token in active_subscribers(db):
        try:
            _send_one(email, row[0], row[1], token)
            sent += 1
        except Exception as e:
            failed += 1
            print(f"[investor_email] send failed for one recipient: {type(e).__name__}", flush=True)
        time.sleep(0.6)   # stay under the mail provider's per-second limit
    db.execute(sql_text(f"UPDATE {_ISSUES} SET recipients = :n WHERE id = :id"), {"n": sent, "id": issue_id})
    db.commit()
    print(f"[investor_email] issue {issue_id} sent={sent} failed={failed}", flush=True)
    return {"ok": True, "issue_id": issue_id, "sent": sent, "failed": failed}


# ── weekly worker job ────────────────────────────────────────────────────────

def run_investor_weekly(db, today: date | None = None) -> dict:
    """Entry point for the worker. See the module docstring for the modes."""
    today = today or date.today()
    m = mode()
    out = {"mode": m}
    if m == "off":
        return out
    if not picks_job.tables_ready(db):
        print("[investor_email] tables missing — run migrations 0026 and 0027", flush=True)
        out["skipped"] = "not_set_up"
        return out

    out["entries_filled"] = picks_job.fill_entry_prices(db)

    if picks_job.due_for_rebuild(db, today):
        built = picks_job.build_run(db, today)
        out["build"] = {k: built.get(k) for k in ("ok", "run_id", "data_fresh", "reason")}
        if m == "auto" and built.get("ok") and built.get("data_fresh"):
            out["publish"] = picks_job.publish_run(db, built["run_id"], today=today)

    issue = build_issue(db, today)
    if issue.get("ok"):
        out["issue_id"] = store_issue(db, issue, today)
        if m == "auto":
            out["send"] = send_issue(db, today)
    print(f"[investor_email] weekly: {out}", flush=True)
    return out
