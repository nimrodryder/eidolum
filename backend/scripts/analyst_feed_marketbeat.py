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

The worker runs the same rules on a schedule: see jobs/analyst_feed.py
(ANALYST_FEED_MODE). Use this script for dry runs and one-off checks.
"""
import os, sys, json, argparse, collections
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, ".."))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# The mapping rules live in jobs/analyst_feed.py, shared with the worker job.
from jobs.analyst_feed import (PER_ROW_USD, fetch_items, monthly_stop, process,  # noqa: F401
                               real_usage)

MONTHLY_STOP = monthly_stop()


def db_session(readonly):
    eng = create_engine(os.environ["DATABASE_PUBLIC_URL"], pool_pre_ping=True,
                        connect_args={"connect_timeout": 30, "keepalives": 1,
                                      "keepalives_idle": 30, "keepalives_interval": 10,
                                      "keepalives_count": 5})
    s = sessionmaker(bind=eng, autoflush=False)()
    if readonly:
        s.execute(text("SET TRANSACTION READ ONLY"))
    return s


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
