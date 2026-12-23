"""Nightly replay check (2026-12-23). READ-ONLY on predictions.

Three questions, every night, with no outside prices:

  1. Does every scored ticker call's verdict still follow from its OWN stored
     entry, return, target, direction and window under today's rule
     (services/verdict_rule.replay_from_stored)? On the 174 live rows of the
     2026-12-23 outcome check this flagged exactly the 3 wrong ones (two
     split-scale rows, one stale verdict) and nothing else.
  2. Did a copy of a Wall St action get in (services/wallst_copies, the same
     rule as the insert gate), in the last COPY_LOOKBACK_DAYS?
  3. How many new X calls look like a coin, token or future priced as a stock
     (a list for a person; never acted on automatically)?
  4. Does any call still shown on the site, from a source that takes its
     ticker from a news headline, have a headline that writes out ANOTHER
     stock's symbol and never names its own (services/article_ticker.
     headline_check)? Added after 398 Alpha Vantage calls were found filed
     under the wrong stock (2026-12-23). Headlines that name neither stock
     are a second list; both lists alert above their baseline.

The result is logged and kept in config['replay_check_last'] (JSON) for the
daily health email. A number above the accepted baseline
(config['replay_check_baseline'], set after a fix) is an ALERT line.

Off by default: REPLAY_CHECK_ENABLED=on turns the worker job on.
Run by hand: python -m jobs.replay_check
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date, datetime, timedelta

from sqlalchemy import text as sql_text

COPY_LOOKBACK_DAYS = 40
SAMPLE = 50
FUTURES = {"ES", "NQ", "YM", "RTY", "CL", "GC", "SI", "NG", "ZB", "ZN", "VX", "MES", "MNQ", "SPX", "NDX", "DXY"}
COIN_WORDS = re.compile(r"\b(coin|token|crypto|altcoin|memecoin|airdrop|defi|onchain|blockchain|staking|dex|"
                        r"binance|coinbase|solana|ethereum|bitcoin|web3)\b", re.I)


def enabled() -> bool:
    return os.environ.get("REPLAY_CHECK_ENABLED", "off").lower() in ("on", "true", "1", "yes")


def _has_column(db, col: str) -> bool:
    return db.execute(sql_text(
        "SELECT 1 FROM information_schema.columns WHERE table_name='predictions' AND column_name=:c"),
        {"c": col}).first() is not None


def check_verdicts(db) -> dict:
    from services.eval_caps import max_return_pct
    from services.verdict_rule import replay_from_stored
    dup = " AND COALESCE(is_duplicate_copy, FALSE) = FALSE" if _has_column(db, "is_duplicate_copy") else ""
    rows = db.execute(sql_text(f"""
        SELECT id, direction, target_price, entry_price, actual_return, outcome, window_days,
               COALESCE(source_type, '') FROM predictions
        WHERE outcome IN ('hit','near','miss')
          AND COALESCE(prediction_type,'price_target') NOT IN ('position_disclosure','sector_call')
          AND COALESCE(prediction_category,'ticker_call') = 'ticker_call'
          AND direction IN ('bullish','bearish','neutral')
          AND entry_price > 0 AND actual_return IS NOT NULL{dup}
    """)).fetchall()
    bad, by_src, capped = [], Counter(), 0
    for pid, d, tg, e, ret, out, win, src in rows:
        e, ret = float(e), float(ret)
        if abs(abs(ret) - max_return_pct(win)) < 1e-6 or ret <= -100:
            capped += 1          # capped return: the eval price cannot be rebuilt
            continue
        if replay_from_stored(d, e, ret, float(tg) if tg else None, win) != out:
            bad.append(pid)
            by_src[src] += 1
    return {"scored_rows": len(rows), "capped_skipped": capped, "mismatches": len(bad),
            "mismatches_by_source": dict(by_src), "sample_ids": bad[:SAMPLE]}


def check_copies(db, today: date | None = None) -> dict:
    from services import wallst_copies as wc
    today = today or date.today()
    lo = today - timedelta(days=COPY_LOOKBACK_DAYS + wc.COPY_WINDOW_DAYS)
    dup = " AND COALESCE(p.is_duplicate_copy, FALSE) = FALSE" if _has_column(db, "is_duplicate_copy") else ""
    feeds = ", ".join(f"'{f}'" for f in wc.WALLST_FEEDS)
    rows = db.execute(sql_text(f"""
        SELECT p.id, p.forecaster_id, UPPER(p.ticker), p.direction, p.prediction_date::date,
               COALESCE(p.context, ''), p.target_price, p.verified_by
        FROM predictions p
        WHERE (p.source_type = 'article' OR p.verified_by IN ({feeds}))
          AND p.prediction_date >= :lo{dup}
    """), {"lo": lo}).fetchall()
    rs = [dict(id=a, forecaster_id=b, ticker=c, direction=d, prediction_date=e, context=f, target_price=g,
               verified_by=h) for a, b, c, d, e, f, g, h in rows]
    hide = wc.plan_copies(rs, wc.load_listing_map())
    new_cut = today - timedelta(days=COPY_LOOKBACK_DAYS)
    when = {r["id"]: r["prediction_date"] for r in rs}
    fresh = [i for i in hide if when[i] >= new_cut]
    return {"wallst_rows_checked": len(rs), "copies_found": len(fresh),
            "by_rule": dict(Counter(hide[i]["rule"] for i in fresh)), "sample_ids": sorted(fresh)[:SAMPLE]}


def check_x_instrument(db, days: int = 2) -> dict:
    amb = "COALESCE(is_ambiguous_symbol, FALSE) = FALSE"
    rows = db.execute(sql_text(f"""
        SELECT id, UPPER(ticker), COALESCE(exact_quote, context, '') FROM predictions
        WHERE (source_type IN ('x','twitter') OR verified_by = 'x_scraper')
          AND COALESCE(sector, '') <> 'Crypto' AND {amb}
          AND created_at >= NOW() - (:d || ' days')::interval
    """), {"d": str(days)}).fetchall()
    flag = [pid for pid, t, q in rows if t in FUTURES or COIN_WORDS.search(q or "")]
    return {"x_rows_checked": len(rows), "candidates": len(flag), "sample_ids": flag[:SAMPLE]}


def check_headlines(db) -> dict:
    from services.article_ticker import HEADLINE_SOURCES, headline_check, names_from_company
    from services.prediction_visibility import visible_where_sql
    srcs = ", ".join(f"'{x}'" for x in HEADLINE_SOURCES)
    rows = db.execute(sql_text(f"""
        SELECT p.id, UPPER(p.ticker), COALESCE(NULLIF(p.exact_quote, ''), p.context, ''), p.verified_by,
               p.outcome, ts.company_name
        FROM predictions p
        LEFT JOIN ticker_sectors ts ON ts.ticker = UPPER(p.ticker)
        WHERE p.verified_by IN ({srcs}) AND {visible_where_sql("p")}
    """)).fetchall()
    other, not_named = [], []
    by_src, scored_other = Counter(), 0
    for pid, ticker, title, src, out, company in rows:
        v = headline_check(title, ticker, names_from_company(company or ""))
        if v == "other_stock":
            other.append(pid)
            by_src[src] += 1
            scored_other += out in ("hit", "near", "miss")
        elif v == "not_named":
            not_named.append(pid)
    return {"headline_rows_checked": len(rows), "other_stock": len(other),
            "other_stock_scored": scored_other, "other_stock_by_source": dict(by_src),
            "not_named": len(not_named), "sample_ids": sorted(other)[:SAMPLE],
            "not_named_sample_ids": sorted(not_named)[:SAMPLE]}


def run(db=None) -> dict:
    own = db is None
    if own:
        from database import SessionLocal
        db = SessionLocal()
    try:
        db.execute(sql_text("SET TRANSACTION READ ONLY"))
        res = {"ran_at": datetime.utcnow().isoformat(timespec="seconds"),
               "verdicts": check_verdicts(db), "copies": check_copies(db)}
        try:
            res["x_instrument"] = check_x_instrument(db)
        except Exception as e:      # created_at may be missing on old schemas
            res["x_instrument"] = {"error": type(e).__name__}
        try:
            res["headlines"] = check_headlines(db)
        except Exception as e:
            db.rollback()
            db.execute(sql_text("SET TRANSACTION READ ONLY"))
            res["headlines"] = {"error": type(e).__name__}
        db.rollback()
        base = {}
        row = db.execute(sql_text("SELECT value FROM config WHERE key = 'replay_check_baseline'")).first()
        if row and row[0]:
            try:
                base = json.loads(row[0])
            except ValueError:
                base = {}
        alerts = []
        if res["verdicts"]["mismatches"] > int(base.get("verdict_mismatches", 0)):
            alerts.append(f"verdict mismatches {res['verdicts']['mismatches']} > baseline {base.get('verdict_mismatches', 0)}")
        if res["copies"]["copies_found"] > 0:
            alerts.append(f"{res['copies']['copies_found']} Wall St copies got in")
        # Both lists alert: on the 474 hand-read Alpha Vantage rows the
        # "other stock" list alone caught 139 of 397 wrong rows and "names
        # neither" caught 257 more, with 0 of 77 right rows flagged.
        for key, words in (("other_stock", "a headline about another stock"),
                           ("not_named", "a headline that never names their stock")):
            n = res["headlines"].get(key, 0)
            if n > int(base.get(f"headline_{key}", 0)):
                alerts.append(f"{n} shown calls have {words} > baseline {base.get(f'headline_{key}', 0)}")
        res["alerts"] = alerts
        for a in alerts:
            print(f"[ReplayCheck] ALERT {a}", flush=True)
        print(f"[ReplayCheck] {json.dumps(res)[:2000]}", flush=True)
        db.execute(sql_text("""
            INSERT INTO config (key, value) VALUES ('replay_check_last', :v)
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
        """), {"v": json.dumps(res)})
        db.commit()
        return res
    finally:
        if own:
            db.close()


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
