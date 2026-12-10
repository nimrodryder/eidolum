"""Wall St analyst ratings from MarketBeat via an Apify actor (free-tier credit).

Replaces the dead Benzinga (403) / FMP (429) analyst feeds with a cheap daily
pull of MarketBeat's US ratings feed through the Apify actor
`michael_b~stock-analyst-ratings` (pay-per-row, ~$0.0004/row).

Dry-run by default: fetches (or reads --items-file), runs every row through the
same helpers as jobs/massive_benzinga.py::_process_rating and prints what WOULD
be inserted. The DB session is READ ONLY in dry-run. --live inserts.

Mapping:
  forecaster   = brokerage (firm), via resolve_forecaster_alias + find_forecaster;
                 the individual analyst name goes into context only.
  direction    = destination rating (massive_benzinga._get_direction).
  target_price = newTarget; entry_price NULL (evaluator fills spot).
  window       = 365d with a target, else 90d.
  date         = today in US/Eastern (the feed carries no per-row date).
  source_type  = 'article', verified_by = 'marketbeat_rss' (the existing
                 MarketBeat value: counted by the leaderboard 'wallst' filter and
                 shown as "Wall St" by the frontend SourceBadge).
  dedup        = source_platform_id/external_id 'mbap_<ratingId>' +
                 prediction_exists_cross_scraper (any scraper, +-24h).

Budget guard: refuses to start if Apify's real monthly usage meter is at or
above MB_MONTHLY_STOP_USD (default 4.60), and caps rows per run (--max-items).

Env: DATABASE_PUBLIC_URL, APIFY_API_TOKEN.
"""
import os, sys, json, argparse, collections
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, ".."))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from models import Prediction, Forecaster
from jobs.prediction_validator import (validate_prediction, resolve_forecaster_alias,
                                       prediction_exists_cross_scraper)
import jobs.news_scraper as ns
from jobs.upgrade_scrapers import _is_self_analysis
from jobs.context_formatter import format_context
from jobs.massive_benzinga import (_get_direction, _get_call_type, SKIP_ACTIONS,
                                   _get_sector_safe, _is_stale_reassigned_safe)

APIFY = "https://api.apify.com/v2"
ACTOR = "michael_b~stock-analyst-ratings"
ACTIONS = ["upgrade", "downgrade", "initiate", "target_raised", "target_lowered", "target_set"]
PER_ROW_USD = 0.0004
US_EXCHANGES = {"NASDAQ", "NYSE", "NYSEAMERICAN", "NYSEARCA", "AMEX", "NYSEMKT", "CBOE", "BATS"}
VERIFIED_BY = "marketbeat_rss"
MONTHLY_STOP = float(os.environ.get("MB_MONTHLY_STOP_USD", "4.60"))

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


def _apify_headers():
    tok = os.environ.get("APIFY_API_TOKEN", "").strip()
    if not tok:
        sys.exit("APIFY_API_TOKEN not set")
    return {"Authorization": f"Bearer {tok}"}


def real_usage():
    try:
        r = httpx.get(f"{APIFY}/users/me/limits", headers=_apify_headers(), timeout=20)
        return float(r.json()["data"]["current"]["monthlyUsageUsd"])
    except Exception:
        return None


def fetch_items(max_items):
    r = httpx.post(f"{APIFY}/acts/{ACTOR}/run-sync-get-dataset-items",
                   headers=_apify_headers(), params={"timeout": 280},
                   json={"market": "us", "actions": ACTIONS, "maxItems": int(max_items)},
                   timeout=320)
    r.raise_for_status()
    items = r.json()
    if not isinstance(items, list):
        raise RuntimeError(f"unexpected actor output: {str(items)[:200]}")
    return items


def db_session(readonly):
    eng = create_engine(os.environ["DATABASE_PUBLIC_URL"], pool_pre_ping=True,
                        connect_args={"connect_timeout": 30, "keepalives": 1,
                                      "keepalives_idle": 30, "keepalives_interval": 10,
                                      "keepalives_count": 5})
    s = sessionmaker(bind=eng, autoflush=False)()
    if readonly:
        s.execute(text("SET TRANSACTION READ ONLY"))
    return s


def lookup_forecaster(canonical, db):
    """find_forecaster without the create step (dry-run). Returns (forecaster|None, would_create)."""
    f = db.query(Forecaster).filter(Forecaster.name == canonical).first() \
        or db.query(Forecaster).filter(Forecaster.name.ilike(canonical)).first()
    if f:
        return f, False
    if " " not in canonical and canonical not in ns.FORECASTER_ALIASES:
        return None, False
    import re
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


def process(row, db, live, pred_date, seen, stats):
    """Returns (status, detail-dict). status 'insert' or a skip reason."""
    ticker = (row.get("ticker") or "").strip().upper()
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

    sid = f"mbap_{rid}"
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

    key = (ticker, canonical, direction)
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
                  context=context[:160])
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="insert (default: dry-run, read-only DB)")
    ap.add_argument("--max-items", type=int, default=250, help="rows to buy from the actor (~$0.0004 each)")
    ap.add_argument("--items-file", help="reuse a saved actor output instead of paying for a fetch")
    ap.add_argument("--save-items", default=os.path.expanduser(
        f"~/eidolum-ops/logs/mb_items_{datetime.now(ZoneInfo('UTC')):%Y%m%d_%H%M}.json"))
    a = ap.parse_args()
    mode = "LIVE" if a.live else "DRY-RUN"

    u0 = None
    if a.items_file:
        items = json.load(open(a.items_file))
        print(f"[mb] {mode}: {len(items)} items from {a.items_file} (no Apify spend)")
    else:
        u0 = real_usage()
        if u0 is None:
            sys.exit("[mb] cannot read Apify usage meter — refusing to spend")
        if u0 >= MONTHLY_STOP:
            sys.exit(f"[mb] Apify month usage ${u0:.3f} >= stop ${MONTHLY_STOP} — not running")
        est = a.max_items * PER_ROW_USD
        print(f"[mb] {mode}: Apify usage ${u0:.3f} (stop ${MONTHLY_STOP}); buying up to {a.max_items} rows (<= ${est:.3f})")
        items = fetch_items(a.max_items)
        os.makedirs(os.path.dirname(a.save_items), exist_ok=True)
        json.dump(items, open(a.save_items, "w"), indent=0)
        print(f"[mb] fetched {len(items)} rows -> {a.save_items}")

    pred_date = datetime.strptime(datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d"), "%Y-%m-%d")
    db = db_session(readonly=not a.live)
    reasons = collections.Counter()
    stats = {"firm_matched": set(), "firm_new": set()}
    seen, inserts = set(), []
    try:
        for row in items:
            status, detail = process(row, db, a.live, pred_date, seen, stats)
            reasons[status] += 1
            if detail:
                inserts.append(detail)
        if a.live:
            db.commit()
        else:
            db.rollback()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    print(f"\n===== MARKETBEAT ANALYST FEED [{mode}] {pred_date:%Y-%m-%d} =====")
    print(f"  fetched: {len(items)} | {'inserted' if a.live else 'would insert'}: {len(inserts)}")
    print("  outcomes:", dict(reasons.most_common()))
    print(f"  firms matched: {len(stats['firm_matched'])} | new firms "
          f"{'created' if a.live else 'would be created'}: {len(stats['firm_new'])} {sorted(stats['firm_new'])}")
    print("  directions:", dict(collections.Counter(d['direction'] for d in inserts)))
    print("  no analyst name (firm still used):", sum(1 for d in inserts if not d['analyst']))
    print("  samples:")
    for d in inserts[:10]:
        print("   ", json.dumps(d))
    if u0 is not None:
        import time; time.sleep(45)
        u1 = real_usage()
        if u1 is not None:
            print(f"  Apify real usage: ${u0:.4f} -> ${u1:.4f} (this run ${u1 - u0:.4f}; meter may lag)")


if __name__ == "__main__":
    main()
