"""Wall St analyst ratings (MarketBeat via an Apify actor), on the worker.

The collector used to run only from a laptop cron (scripts/analyst_feed_marketbeat.py
through ops/analyst_feed_daily.sh), so it stopped whenever the laptop slept. This
module holds the shared rules and two worker entry points:

  run_daily(db)     once per US trading day, buy today's US rating changes and
                    insert them (same mapping as the laptop script).
  run_backfill(db)  a few tickers per day from the actor's per-ticker history,
                    to fill the hole the dead Benzinga/FMP feeds left
                    (2026-06-22 .. 2026-12-08), paid only from spare credit.

Everything is OFF until ANALYST_FEED_MODE is set on the worker:
  off (default) | daily | backfill | daily+backfill

Mapping:
  forecaster   = brokerage (firm), via resolve_forecaster_alias + find_forecaster;
                 the individual analyst name goes into context only.
  direction    = destination rating (massive_benzinga._get_direction).
  target_price = newTarget; entry_price NULL (evaluator fills spot).
  window       = 365d with a target, else 90d.
  date         = today in US/Eastern for the daily feed (it carries no per-row
                 date); the row's own ratingDate in history mode.
  source_type  = 'article', verified_by = 'marketbeat_rss' (counted by the
                 leaderboard 'wallst' filter, shown as "Wall St").
  dedup        = source_platform_id/external_id 'mbap_<ratingId>' +
                 prediction_exists_cross_scraper (any scraper, +-24h).

Budget guards (Apify free plan, $5/month, shared with the X and YouTube
collectors): every run reads Apify's real monthly usage meter first and
refuses to spend at or above its stop line; rows per run are capped.

Env (worker): APIFY_API_TOKEN, ANALYST_FEED_MODE, MB_MONTHLY_STOP_USD (4.60),
ANALYST_FEED_MAX_ITEMS (250), ANALYST_BACKFILL_DAILY_USD (0.015),
ANALYST_BACKFILL_STOP_USD (3.80), ANALYST_BACKFILL_FROM / _TO.
"""
import collections
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlalchemy import text

log = logging.getLogger(__name__)

APIFY = "https://api.apify.com/v2"
ACTOR = "michael_b~stock-analyst-ratings"
ACTIONS = ["upgrade", "downgrade", "initiate", "target_raised", "target_lowered", "target_set"]
PER_ROW_USD = 0.0004
US_EXCHANGES = {"NASDAQ", "NYSE", "NYSEAMERICAN", "NYSEARCA", "AMEX", "NYSEMKT", "CBOE", "BATS"}
VERIFIED_BY = "marketbeat_rss"
SID_PREFIX = "mbap_"

# The actor returns about 15 dated ratings per ticker in history mode.
ROWS_PER_TICKER = 15
MAX_BACKFILL_TICKERS = 40

# config-table keys (worker state; no new table)
KEY_DAILY = "analyst_feed_last_daily"
KEY_BACKFILL_DAY = "analyst_backfill_last_run"
KEY_BACKFILL_DONE = "analyst_backfill_done"

# MarketBeat spells firms by their legal/parent name; map onto the canonical
# forecaster names the Benzinga/FMP rows already use (checked against the DB
# 2026-12-08) so their track records continue instead of forking new firms.
MB_FIRM_MAP = {k.lower(): v for k, v in {
    "JPMorgan Chase & Co.": "JP Morgan", "Royal Bank of Canada": "RBC Capital",
    "Wells Fargo & Company": "Wells Fargo", "Citigroup": "Citi Research",
    "The Goldman Sachs Group": "Goldman Sachs", "Goldman Sachs Group": "Goldman Sachs",
    "Deutsche Bank Aktiengesellschaft": "Deutsche Bank", "KeyCorp": "KeyBanc",
    "Needham & Company LLC": "Needham", "Jefferies Financial Group": "Jefferies",
    "Erste Group Bank": "Erste Group", "Citizens Jmp": "JMP Securities",
    "Daiwa America": "Daiwa Capital", "Seaport Res Ptn": "Seaport Global",
    "Canaccord Genuity Group": "Canaccord", "National Bankshares": "National Bank Financial Inc",
    "Itau BBA Securities": "Itau BBA", "Wedbush": "Wedbush Securities",
    "Bank of America Securities": "Bank of America", "CICC Research": "China International Capital",
}.items()}
# Algorithmic rating services MarketBeat lists alongside brokers: not analyst
# calls, and they would flood the feed (and the Apify bill).
QUANT_RATERS = {"weiss ratings", "wall street zen", "zacks research", "zacks investment research",
                "stocknews.com", "valuengine"}

# MarketBeat action -> the Benzinga action vocabulary the shared helpers expect.
ACTION_MAP = {
    "upgrade": "upgrades", "downgrade": "downgrades", "initiate": "initiates",
    "target_raised": "raises price target", "target_lowered": "lowers price target",
    "target_set": "sets price target",
}


# ── settings ────────────────────────────────────────────────────────────────

def feed_mode():
    """Set of enabled parts: {'daily'}, {'backfill'}, both, or empty (off)."""
    raw = os.environ.get("ANALYST_FEED_MODE", "off").strip().lower()
    return {p for p in re.split(r"[+,\s]+", raw) if p in ("daily", "backfill")}


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


def _env_date(name, default):
    try:
        return date.fromisoformat(os.environ.get(name, default))
    except (TypeError, ValueError):
        return date.fromisoformat(default)


def monthly_stop():
    return _env_float("MB_MONTHLY_STOP_USD", "4.60")


def us_eastern_today(now=None):
    """Today's date in New York. The daily feed is 'today' in that zone."""
    now = now or datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return now.astimezone(ZoneInfo("America/New_York")).date()
    except Exception:  # no tz database on the box: EST is close enough after the close
        return (now - timedelta(hours=5)).date()


# ── Apify ───────────────────────────────────────────────────────────────────

def _apify_headers():
    tok = os.environ.get("APIFY_API_TOKEN", "").strip()
    if not tok:
        raise RuntimeError("APIFY_API_TOKEN not set")
    return {"Authorization": f"Bearer {tok}"}


def real_usage():
    """Apify's own month-to-date usage in USD, or None if it cannot be read."""
    try:
        r = httpx.get(f"{APIFY}/users/me/limits", headers=_apify_headers(), timeout=20)
        return float(r.json()["data"]["current"]["monthlyUsageUsd"])
    except Exception:
        return None


def _run_actor(payload):
    r = httpx.post(f"{APIFY}/acts/{ACTOR}/run-sync-get-dataset-items",
                   headers=_apify_headers(), params={"timeout": 280},
                   json=payload, timeout=320)
    r.raise_for_status()
    items = r.json()
    if not isinstance(items, list):
        raise RuntimeError(f"unexpected actor output: {str(items)[:200]}")
    return items


def fetch_items(max_items):
    """Today's US rating changes (the actor's daily feed)."""
    return _run_actor({"market": "us", "actions": ACTIONS, "maxItems": int(max_items)})


def fetch_ticker_history(tickers, days_back, max_items):
    """The last ~15 dated ratings for each ticker, newer than days_back."""
    return _run_actor({"tickers": ", ".join(tickers), "actions": ACTIONS,
                       "daysBack": int(days_back), "maxItems": int(max_items),
                       "includeConsensus": False})


# ── row -> prediction ───────────────────────────────────────────────────────

def lookup_forecaster(canonical, db):
    """find_forecaster without the create step (dry-run). Returns (forecaster|None, would_create)."""
    import jobs.news_scraper as ns
    from models import Forecaster
    f = db.query(Forecaster).filter(Forecaster.name == canonical).first() \
        or db.query(Forecaster).filter(Forecaster.name.ilike(canonical)).first()
    if f:
        return f, False
    if " " not in canonical and canonical not in ns.FORECASTER_ALIASES:
        return None, False
    handle = re.sub(r"[^a-zA-Z0-9]", "", canonical)[:20]
    f = db.query(Forecaster).filter(Forecaster.handle == handle).first()
    return (f, False) if f else (None, True)


def _num(v):
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace("$", "").replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse_rating_date(value):
    """'2026-08-14' (or an ISO timestamp) -> naive datetime at midnight, else None."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d")
    except ValueError:
        return None


def process(row, db, live, pred_date, seen, stats):
    """Returns (status, detail-dict). status 'insert' or a skip reason."""
    from models import Prediction
    from jobs.prediction_validator import (validate_prediction, resolve_forecaster_alias,
                                           prediction_exists_cross_scraper)
    import jobs.news_scraper as ns
    from jobs.upgrade_scrapers import _is_self_analysis
    from jobs.context_formatter import format_context
    from jobs.massive_benzinga import (_get_direction, _get_call_type, SKIP_ACTIONS,
                                       _get_sector_safe, _is_stale_reassigned_safe)

    # One spelling per stock (BRK-B -> BRK.B), as everywhere else, so the
    # in-batch duplicate key and the sector lookup see the stored symbol.
    from utils.ticker import canonical_ticker
    ticker = canonical_ticker(row.get("ticker"))
    firm = (row.get("brokerage") or "").strip()
    analyst = (row.get("analyst") or "").strip()
    mb_action = (row.get("action") or "").strip().lower()
    new_rating = (row.get("newRating") or "").strip()
    exch = (row.get("exchange") or "").strip().upper()
    cur = (row.get("targetCurrency") or "USD").strip().upper()
    rid = row.get("ratingId")

    if not ticker or not firm:
        return "no_ticker_or_firm", None
    if firm.lower() in QUANT_RATERS:
        return "quant_rating_service", None
    firm = MB_FIRM_MAP.get(firm.lower(), firm)
    if len(firm) > 50 or len(firm) < 2:
        return "bad_firm_name", None
    if exch and exch not in US_EXCHANGES:
        return "non_us_exchange", None
    if cur != "USD":
        return "non_usd_target", None
    if not rid:
        return "no_rating_id", None
    if mb_action not in ACTION_MAP:
        return "action_not_tracked", None
    action = ACTION_MAP[mb_action]
    if any(s in action for s in SKIP_ACTIONS):
        return "action_not_tracked", None

    sid = f"{SID_PREFIX}{rid}"
    if db.execute(text("SELECT 1 FROM predictions WHERE source_platform_id = :s OR external_id = :s LIMIT 1"),
                  {"s": sid}).first():
        return "already_ingested", None

    pt_new = _num(row.get("newTarget"))
    pt_prior = _num(row.get("priorTarget"))
    direction = _get_direction(action, new_rating.lower(), pt_new or "", pt_prior or "")
    if not direction:
        return "no_direction", None
    call_type = _get_call_type(action, new_rating.lower(), pt_new or "")

    canonical = resolve_forecaster_alias(firm)
    if _is_self_analysis(canonical, ticker):
        return "self_analysis", None

    if live:
        forecaster = ns.find_forecaster(canonical, db)
        would_create = False
    else:
        forecaster, would_create = lookup_forecaster(canonical, db)
    if not forecaster and not would_create:
        return "firm_not_resolvable", None
    stats["firm_new" if would_create else "firm_matched"].add(canonical)
    fid = forecaster.id if forecaster else None

    # One call per firm, ticker, direction and day. In history mode the same
    # firm can repeat a direction on a later date, and that is a new call.
    key = (ticker, canonical, direction, pred_date.date())
    if key in seen:
        return "dup_in_batch", None
    if fid and prediction_exists_cross_scraper(ticker, fid, direction, pred_date, db):
        return "cross_scraper_dup", None

    target_price = pt_new
    window_days = 365 if target_price else 90
    context = format_context(canonical, action, new_rating, ticker, target_price)
    if analyst:
        context += f" Analyst: {analyst}."
    source_url = (f"https://www.marketbeat.com/stocks/{exch}/{ticker}/forecast/"
                  if exch else "https://www.marketbeat.com/ratings/")

    ok, res = validate_prediction(ticker=ticker, direction=direction, source_url=source_url,
                                  archive_url=source_url, context=context,
                                  forecaster_id=fid or -1)
    if not ok:
        return f"validator:{res}", None
    if isinstance(res, dict):
        source_url = res.get("source_url", source_url)
    seen.add(key)

    detail = dict(ticker=ticker, firm=canonical, analyst=analyst or None, action=mb_action,
                  rating=new_rating, direction=direction, call_type=call_type,
                  target=target_price, window=window_days, sid=sid, new_firm=would_create,
                  date=pred_date.strftime("%Y-%m-%d"), context=context[:160])
    if not live:
        return "insert", detail

    pred = Prediction(
        forecaster_id=fid, ticker=ticker, direction=direction,
        prediction_date=pred_date, evaluation_date=pred_date + timedelta(days=window_days),
        window_days=window_days, source_url=source_url, archive_url=source_url,
        source_type="article", source_platform_id=sid, external_id=sid,
        target_price=target_price, entry_price=None,
        sector=_get_sector_safe(ticker, db, source="massive_benzinga"),
        context=context[:500], exact_quote=context,
        outcome="pending", verified_by=VERIFIED_BY, call_type=call_type,
        is_ambiguous_symbol=_is_stale_reassigned_safe(ticker, pred_date),
    )
    db.add(pred)
    db.flush()
    detail["id"] = pred.id
    return "insert", detail


def process_batch(items, db, live, pred_date=None, window=None):
    """Run rows through process(). With `window` (from_date, to_date) each row
    uses its own ratingDate and rows outside the window are skipped; otherwise
    every row is dated `pred_date`. Returns (reasons Counter, inserted details, stats).
    The caller commits or rolls back."""
    reasons = collections.Counter()
    stats = {"firm_matched": set(), "firm_new": set()}
    seen, inserts = set(), []
    for row in items:
        row_date = pred_date
        if window is not None:
            row_date = parse_rating_date(row.get("ratingDate"))
            if row_date is None:
                reasons["no_rating_date"] += 1
                continue
            if not (window[0] <= row_date.date() <= window[1]):
                reasons["outside_window"] += 1
                continue
        status, detail = process(row, db, live, row_date, seen, stats)
        reasons[status] += 1
        if detail:
            inserts.append(detail)
    return reasons, inserts, stats


# ── worker state (config table) ─────────────────────────────────────────────

def _cfg_get(db, key):
    row = db.execute(text("SELECT value FROM config WHERE key = :k"), {"k": key}).first()
    return row[0] if row else None


def _cfg_set(db, key, value):
    db.execute(text("""
        INSERT INTO config (key, value) VALUES (:k, :v)
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
    """), {"k": key, "v": value})


def _done_tickers(db):
    try:
        return set(json.loads(_cfg_get(db, KEY_BACKFILL_DONE) or "[]"))
    except (TypeError, ValueError):
        return set()


# ── worker entry points ─────────────────────────────────────────────────────

def run_daily(db, now=None):
    """Buy and insert today's US rating changes, at most once per trading day."""
    if "daily" not in feed_mode():
        return {"status": "off"}
    today = us_eastern_today(now)
    if today.weekday() >= 5:
        return {"status": "weekend"}
    stamp = today.isoformat()
    if _cfg_get(db, KEY_DAILY) == stamp:
        return {"status": "already_ran", "date": stamp}

    pred_date = datetime(today.year, today.month, today.day)
    # The laptop cron may still be switched on. If today's rows are already
    # here, do not pay for the same feed twice.
    already = db.execute(text("""
        SELECT COUNT(*) FROM predictions
        WHERE source_platform_id LIKE :pfx AND prediction_date = :d
    """), {"pfx": SID_PREFIX + "%", "d": pred_date}).scalar() or 0
    if already:
        _cfg_set(db, KEY_DAILY, stamp)
        db.commit()
        return {"status": "collected_elsewhere", "date": stamp, "rows": int(already)}

    used = real_usage()
    if used is None:
        return {"status": "no_usage_meter"}
    if used >= monthly_stop():
        return {"status": "budget_stop", "usage_usd": round(used, 3)}

    max_items = int(_env_float("ANALYST_FEED_MAX_ITEMS", "250"))
    items = fetch_items(max_items)
    try:
        reasons, inserts, stats = process_batch(items, db, True, pred_date=pred_date)
        _cfg_set(db, KEY_DAILY, stamp)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"status": "ok", "date": stamp, "fetched": len(items), "inserted": len(inserts),
            "new_firms": sorted(stats["firm_new"]), "usage_before_usd": round(used, 3),
            "skipped": dict(reasons.most_common())}


def pick_backfill_tickers(db, done, limit, window_from):
    """Most-covered Wall St tickers in the two years before the hole, not yet done."""
    rows = db.execute(text("""
        SELECT ticker, COUNT(*) AS n FROM predictions
        WHERE (source_type = 'article' OR verified_by IN
               ('massive_benzinga', 'benzinga_api', 'fmp_ratings', 'fmp_grades', 'fmp_pt', 'fmp_daily_grades'))
          AND prediction_date >= :start AND prediction_date < :end
        GROUP BY ticker ORDER BY n DESC, ticker
        LIMIT :lim
    """), {"start": datetime(window_from.year - 2, window_from.month, window_from.day),
           "end": datetime(window_from.year, window_from.month, window_from.day),
           "lim": len(done) + limit}).fetchall()
    return [r[0] for r in rows if r[0] not in done][:limit]


def run_backfill(db, now=None):
    """Fill the 2026 hole a few tickers per day, from spare Apify credit only."""
    if "backfill" not in feed_mode():
        return {"status": "off"}
    now = now or datetime.now(timezone.utc)
    stamp = now.date().isoformat()
    if _cfg_get(db, KEY_BACKFILL_DAY) == stamp:
        return {"status": "already_ran", "date": stamp}

    w_from = _env_date("ANALYST_BACKFILL_FROM", "2026-06-22")
    w_to = _env_date("ANALYST_BACKFILL_TO", "2026-12-08")
    budget = _env_float("ANALYST_BACKFILL_DAILY_USD", "0.015")
    n_tickers = min(MAX_BACKFILL_TICKERS, int(budget / PER_ROW_USD) // ROWS_PER_TICKER)
    if n_tickers < 1:
        return {"status": "budget_too_small"}

    used = real_usage()
    if used is None:
        return {"status": "no_usage_meter"}
    stop = _env_float("ANALYST_BACKFILL_STOP_USD", "3.80")
    if used >= stop:
        return {"status": "budget_stop", "usage_usd": round(used, 3)}

    done = _done_tickers(db)
    tickers = pick_backfill_tickers(db, done, n_tickers, w_from)
    if not tickers:
        return {"status": "nothing_left", "done": len(done)}

    max_items = n_tickers * ROWS_PER_TICKER
    days_back = (now.date() - w_from).days + 1
    items = fetch_ticker_history(tickers, days_back, max_items)
    try:
        reasons, inserts, stats = process_batch(items, db, True, window=(w_from, w_to))
        # If the row cap cut the run short, the last ticker seen may be
        # incomplete: leave it (and any ticker not reached) for another day.
        finished = list(tickers)
        if len(items) >= max_items:
            seen_order = list(dict.fromkeys((r.get("ticker") or "").upper() for r in items))
            # A lone ticker that fills the cap has given all the actor returns.
            complete = set(seen_order[:-1] if len(seen_order) > 1 else seen_order)
            finished = [t for t in tickers if t in complete]
        _cfg_set(db, KEY_BACKFILL_DONE, json.dumps(sorted(done | set(finished))))
        _cfg_set(db, KEY_BACKFILL_DAY, stamp)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"status": "ok", "date": stamp, "tickers": tickers, "finished": len(finished),
            "fetched": len(items), "inserted": len(inserts), "done_total": len(done) + len(finished),
            "usage_before_usd": round(used, 3), "skipped": dict(reasons.most_common())}
