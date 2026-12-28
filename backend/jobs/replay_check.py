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
  5. Does every call still shown on the site match its OWN words
     (services/row_text_check, added 2026-12-25)? The stored target is a
     number in the stored quote; the direction agrees with the row's label,
     its "I'm bullish/bearish", its Wall St rating word and its own target;
     the quote does not name another company instead of the stored one; no
     single video second is stored as calls on more than 3 stocks. Proposed
     in four lessons (12-22 creator file, 12-22 exam read, 12-23 Wall St
     check, 12-23 headline rows). Each list is for a person to read; nothing
     is hidden or changed automatically.

The result is logged and kept in config['replay_check_last'] (JSON) for the
daily health email. A number above the accepted baseline
(config['replay_check_baseline'], set after a fix) is an ALERT line.

Off by default: REPLAY_CHECK_ENABLED=on turns the worker job on.
Run by hand: python -m jobs.replay_check
Check 5 alone, read-only, flagged rows to a CSV:
    python -m jobs.replay_check --text-only --csv row_text_flags.csv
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


def _matches_old_target_rule(d, e, ret, tg, win, out) -> bool:
    """Calls scored before 12-26 used the old wrong-side band (a target was
    dropped only when >2x off; services/target_sanity). Until they are
    re-scored, a verdict that matches the old rule is not a mismatch."""
    from services.verdict_rule import replay_from_stored
    prev = os.environ.get("WRONG_SIDE_TARGET_RULE")
    os.environ["WRONG_SIDE_TARGET_RULE"] = "far"
    try:
        return replay_from_stored(d, e, ret, tg, win) == out
    finally:
        if prev is None:
            os.environ.pop("WRONG_SIDE_TARGET_RULE", None)
        else:
            os.environ["WRONG_SIDE_TARGET_RULE"] = prev


def scored_shown_where(db) -> str:
    """WHERE expression (alias p) for the scored ticker calls the site shows:
    the rows check 1 replays. Shared with scripts/stale_verdict_read_2026_12_27.py
    so a one-off read and the nightly check count the same rows (12-27: the
    read's own hand-written selection also counted hidden insider/congress
    rows, pair and metric calls, and odd direction values)."""
    from services.prediction_visibility import visible_where_sql
    dup = " AND COALESCE(p.is_duplicate_copy, FALSE) = FALSE" if _has_column(db, "is_duplicate_copy") else ""
    return f"""{visible_where_sql("p")} AND p.outcome IN ('hit','near','miss')
          AND COALESCE(p.prediction_type,'price_target') NOT IN ('position_disclosure','sector_call')
          AND COALESCE(p.prediction_category,'ticker_call') = 'ticker_call'
          AND p.direction IN ('bullish','bearish','neutral')
          AND p.entry_price > 0 AND p.actual_return IS NOT NULL{dup}"""


def replay_status(d, e, ret, tg, win, out, split_factor=None) -> str:
    """'capped' (the eval price cannot be rebuilt), 'ok', 'old_rule' (matches
    the pre-12-26 target rule only), 'split_scale' (matches only once the
    target is divided by the splits listed after the call date) or
    'mismatch' for one scored row.

    ``split_factor``: product of numerator/denominator of every fmp_splits
    row for the ticker after the call date (None or 1 = none). 12-27 read2:
    2,566 of 3,727 "mismatches" were a target said before a split compared
    with an entry stored after it; the verdict was right."""
    from services.eval_caps import max_return_pct
    from services.verdict_rule import replay_from_stored
    e, ret = float(e), float(ret)
    if abs(abs(ret) - max_return_pct(win)) < 1e-6 or ret <= -100:
        return "capped"
    t = float(tg) if tg else None
    if replay_from_stored(d, e, ret, t, win) == out:
        return "ok"
    if _matches_old_target_rule(d, e, ret, t, win, out):
        return "old_rule"
    if t and split_factor and split_factor > 0 and abs(split_factor - 1) > 1e-9:
        ts = t / split_factor
        if replay_from_stored(d, e, ret, ts, win) == out or _matches_old_target_rule(d, e, ret, ts, win, out):
            return "split_scale"
    return "mismatch"


def split_factors(db) -> dict:
    """{TICKER: [(date, numerator/denominator), ...]} from fmp_splits; {} when
    the table cannot be read (the check then runs without it and says so)."""
    out = {}
    try:
        for tk, day, num, den in db.execute(sql_text(
                "SELECT UPPER(symbol), date, numerator, denominator FROM fmp_splits")).fetchall():
            try:
                n, m = float(num), float(den)
            except (TypeError, ValueError):
                continue
            if n > 0 and m > 0 and day is not None:
                out.setdefault(tk, []).append((day.date() if hasattr(day, "date") and callable(day.date) else day, n / m))
    except Exception:
        db.rollback()
        return None
    return out


def factor_after(splits: dict | None, ticker, day) -> float | None:
    """Product of the split ratios listed for ``ticker`` after ``day``."""
    if not splits or not ticker or day is None:
        return None
    day = day.date() if hasattr(day, "date") and callable(day.date) else day
    f = 1.0
    for d, r in splits.get(str(ticker).upper(), ()):
        if d > day:
            f *= r
    return f


def check_verdicts(db) -> dict:
    # Only calls the site shows (visible_where_sql): the first night (12-26)
    # counted 2,210 hidden insider/congress rows among its 8,462.
    rows = db.execute(sql_text(f"""
        SELECT id, direction, target_price, entry_price, actual_return, outcome, window_days,
               COALESCE(source_type, ''), UPPER(p.ticker), p.prediction_date FROM predictions p
        WHERE {scored_shown_where(db)}
    """)).fetchall()
    splits = split_factors(db)
    bad, by_src, capped, split_scale = [], Counter(), 0, 0
    for pid, d, tg, e, ret, out, win, src, tk, pdate in rows:
        st = replay_status(d, e, ret, tg, win, out, factor_after(splits, tk, pdate))
        if st == "capped":
            capped += 1
        elif st == "split_scale":
            split_scale += 1
        elif st == "mismatch":
            bad.append(pid)
            by_src[src] += 1
    return {"scored_rows": len(rows), "capped_skipped": capped, "mismatches": len(bad),
            "split_scale_matches": split_scale, "split_table_read": splits is not None,
            "mismatches_by_source": dict(by_src), "sample_ids": bad[:SAMPLE]}


def check_summary_marks(db) -> dict:
    """Shown calls whose summary sentence ends with a mark (✓ ~ ✗) that
    says another result (services/summary_mark). The public API returns the
    sentence next to the result; 12-26 a write that changed 660 results
    left 578 such sentences."""
    from services.prediction_visibility import visible_where_sql
    from services.summary_mark import conflict_sql
    dup = " AND COALESCE(p.is_duplicate_copy, FALSE) = FALSE" if _has_column(db, "is_duplicate_copy") else ""
    rows = db.execute(sql_text(f"""
        SELECT p.id, COALESCE(p.verified_by, p.source_type, '') FROM predictions p
        WHERE {visible_where_sql("p")} AND {conflict_sql("p")}{dup}
        ORDER BY p.id
    """)).fetchall()
    by_src = Counter(src for _, src in rows)
    return {"conflicts": len(rows), "by_source": dict(by_src.most_common(10)),
            "sample_ids": [pid for pid, _ in rows[:SAMPLE]]}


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


# Reason codes of services/row_text_check, grouped into the lines of the
# health email. Each group alerts when its count is above its baseline.
TEXT_GROUPS = {
    "text_target": ("target_missing", "target_scale"),
    "text_direction": ("direction_vs_label", "direction_vs_words", "direction_vs_rating", "target_other_side"),
    "text_ticker": ("ticker_vs_label", "ticker_vs_context", "other_company"),
    "text_label": ("quote_is_label",),
    "text_wallst_target": ("target_vs_context",),
}
TEXT_WORDS = {
    "text_target": "target not said in the quote",
    "text_direction": "direction against the quote, label, rating or own target",
    "text_ticker": "quote or label about another stock",
    "text_label": "a generated label shown in place of the spoken quote",
    "text_wallst_target": "Wall St target differs from its own feed line",
    "text_same_moment": "one video moment stored as calls on more than 3 stocks (groups)",
}
TEXT_SAMPLE = 20
FETCH = 5000


def check_row_text(db, collect: list | None = None) -> dict:
    """Every call still shown on the site against its own stored text
    (services/row_text_check). Headline sources are left to
    check_headlines; other article rows that are not a Wall St feed have no
    text of their own to check. ``collect``: a list to receive every
    flagged row (id, source, ticker, direction, target, entry, outcome,
    reasons, quote) for the by-hand CSV."""
    from collections import defaultdict
    from crypto_prices import COLLISION_SYMBOLS, is_crypto
    from services import row_text_check as rtc
    from services.article_ticker import HEADLINE_SOURCES
    from services.prediction_visibility import visible_where_sql
    from services.wallst_copies import WALLST_FEEDS

    # One statement at most 5 minutes (12-23: heavy reads in parallel ran
    # the database out of shared memory). The job runs alone at 04:40 UTC.
    db.execute(sql_text("SET LOCAL statement_timeout = '300s'"))
    index = rtc.NameIndex(db.execute(sql_text(
        "SELECT ticker, company_name FROM ticker_sectors WHERE company_name IS NOT NULL")).fetchall())
    heads = ", ".join(f"'{x}'" for x in HEADLINE_SOURCES)
    # Hidden Wall St copies (12-23) are left out whatever the environment
    # says, as checks 1 and 2 already do. HIDE_DUPLICATE_COPIES defaults to off, so a run on the PC with
    # only the database address counted the ~196k hidden copies as shown
    # (12-25 first run: 572,425 "shown" while the site showed 378,667).
    copies = _has_column(db, "is_duplicate_copy")
    skip_copies = " AND COALESCE(p.is_duplicate_copy, FALSE) = FALSE" if copies else ""
    res = db.execute(sql_text(f"""
        SELECT p.id, UPPER(p.ticker), p.direction, p.target_price, p.entry_price,
               COALESCE(p.source_type, ''), COALESCE(p.verified_by, ''),
               COALESCE(NULLIF(p.source_verbatim_quote, ''), p.exact_quote, ''), p.exact_quote, p.context,
               p.outcome, p.source_url, p.source_platform_id, p.source_timestamp_seconds, p.tweet_id,
               COALESCE(p.sector, ''), p.prediction_date
        FROM predictions p
        WHERE {visible_where_sql("p")}
          AND COALESCE(p.prediction_category, 'ticker_call') = 'ticker_call'
          AND COALESCE(p.verified_by, '') NOT IN ({heads}){skip_copies}
    """).execution_options(stream_results=True))
    by_reason, scored, by_src = Counter(), Counter(), defaultdict(Counter)
    samples = defaultdict(list)
    checked = Counter()
    moments = defaultdict(lambda: defaultdict(list))
    while True:
        chunk = list(res.fetchmany(FETCH))
        if not chunk:
            break
        for (pid, ticker, d, tg, entry, st, vb, quote, exact, ctx, out, url, plat, sec, tweet,
             sector, when) in chunk:
            st_l = st.lower()
            if vb in WALLST_FEEDS:
                kind = "wallst"
                reasons = rtc.check_wallst({"direction": d, "ticker": ticker, "target": tg, "context": ctx})
            elif st_l == "article":
                continue
            else:
                kind = "spoken"
                coin = sector == "Crypto" or (is_crypto(ticker) and ticker not in COLLISION_SYMBOLS)
                reasons = rtc.check_spoken({"ticker": ticker, "direction": d, "target": tg, "entry": entry,
                                            "quote": quote, "label_text": exact, "context": ctx,
                                            "is_coin": coin, "when": when}, index)
                key = rtc.moment_key(st_l, url, plat, sec, quote, tweet)
                if key is not None:
                    moments[key][ticker].append(pid)
            checked[kind] += 1
            if reasons and collect is not None:
                collect.append({"id": pid, "source": vb or st_l, "ticker": ticker, "direction": d,
                                "target": tg, "entry": entry, "outcome": out, "reasons": "|".join(reasons),
                                "quote": (quote if kind == "spoken" else ctx or "")[:500]})
            for r in reasons:
                by_reason[r] += 1
                by_src[r][vb or st_l] += 1
                if out in ("hit", "near", "miss"):
                    scored[r] += 1
                if len(samples[r]) < TEXT_SAMPLE:
                    samples[r].append(pid)
    many = rtc.many_tickers(moments)
    groups = {g: sum(by_reason[r] for r in codes) for g, codes in TEXT_GROUPS.items()}
    groups["text_same_moment"] = len(many)
    return {"copies_left_out": copies,
            "rows_checked": dict(checked), "by_reason": dict(by_reason), "by_reason_scored": dict(scored),
            "by_reason_source": {r: dict(c) for r, c in by_src.items()},
            "samples": {r: v for r, v in samples.items()}, "groups": groups,
            "same_moment_rows": sum(len(ids) for v in many.values() for ids in v.values()),
            "same_moment_sample": [
                {"key": list(map(str, k)), "tickers": sorted(v), "ids": sorted(i for ids in v.values() for i in ids)[:12]}
                for k, v in sorted(many.items(), key=lambda kv: -len(kv[1]))[:TEXT_SAMPLE]]}


# Check 6 (12-27, services/target_date_check): YouTube and X calls whose
# target or end date does not fit their own words. Kept apart from check 5
# (services/row_text_check), which already flags a stored target that is not
# in the words; this one adds the target that was said but not stored and the
# scored end against the time said. His open points A/B/C (buy level as
# target, percent target, window exactly 15 days off) are one line of their own.
TD_GROUPS = {
    "td_target_unstored": ("target_unstored",),
    "td_coin_scale": ("target_scale",),
    "td_window_youtube": ("window_mismatch@youtube",),
    "td_window_x": ("window_mismatch@x",),
    "td_unruled": ("target_is_trigger", "target_unstored_change", "window_edge"),
}
TD_WORDS = {
    "td_target_unstored": "YouTube/X target said in the words but not stored",
    "td_coin_scale": "coin target stored without its thousands",
    "td_window_youtube": "YouTube end date more than 14 days from the time said",
    "td_window_x": "X end date more than 14 days from the time said (reading list only)",
    "td_unruled": "buy level as target, percent target or window 15 days off (his points A/B/C)",
}


def check_target_date(db, collect: list | None = None, deadline: float | None = None) -> dict:
    """Every shown YouTube and X call against the target and the time its own
    words give. ``collect`` receives every flagged row for the by-hand CSV.
    ``deadline`` (time.monotonic value): stop cleanly there, result marked partial."""
    import time
    from collections import defaultdict
    from crypto_prices import COLLISION_SYMBOLS, is_crypto
    from services import target_date_check as tdc
    from services.prediction_visibility import visible_where_sql

    db.execute(sql_text("SET LOCAL statement_timeout = '300s'"))
    res = db.execute(sql_text(f"""
        SELECT p.id, UPPER(p.ticker), p.direction, p.target_price, p.entry_price,
               LOWER(COALESCE(p.source_type, '')),
               COALESCE(NULLIF(p.source_verbatim_quote, ''), p.exact_quote, ''),
               p.prediction_date, p.evaluation_date, p.window_days, p.outcome,
               COALESCE(p.evaluation_deferred, FALSE), COALESCE(p.evaluation_deferred_reason, ''),
               COALESCE(p.sector, '')
        FROM predictions p
        WHERE {visible_where_sql("p")}
          AND COALESCE(p.prediction_category, 'ticker_call') = 'ticker_call'
          AND LOWER(COALESCE(p.source_type, '')) IN ('youtube', 'x')
    """).execution_options(stream_results=True))
    by_code, scored, checked = Counter(), Counter(), Counter()
    samples = defaultdict(list)
    partial = False
    while True:
        if deadline is not None and time.monotonic() > deadline:
            partial = True
            break
        chunk = list(res.fetchmany(FETCH))
        if not chunk:
            break
        for (pid, ticker, d, tg, entry, st, quote, pdate, edate, win, out, deferred, dreason,
             sector) in chunk:
            checked[st] += 1
            coin = sector == "Crypto" or (is_crypto(ticker) and ticker not in COLLISION_SYMBOLS)
            row = {"target": tg, "entry": entry, "direction": d, "quote": quote, "is_coin": coin, "source": st,
                   "call_date": pdate.date() if hasattr(pdate, "date") else pdate,
                   "scored_end": edate.date() if hasattr(edate, "date") else edate}
            try:
                codes = tdc.check_row(row)
            except Exception:
                codes = ["check_error"]
            # A row held with no date is not scored against any window.
            if deferred and dreason == "no_date":
                codes = [c for c in codes if c not in ("window_mismatch", "window_edge")]
            keys = [f"{c}@{st}" if c == "window_mismatch" else c for c in codes]
            for k in keys:
                by_code[k] += 1
                if out in ("hit", "near", "miss"):
                    scored[k] += 1
                if len(samples[k]) < TEXT_SAMPLE:
                    samples[k].append(pid)
            if keys and collect is not None:
                collect.append({"id": pid, "source": st, "ticker": ticker, "direction": d, "target": tg,
                                "entry": entry, "call_date": row["call_date"], "scored_end": row["scored_end"],
                                "window_days": win, "outcome": out,
                                "deferred": dreason if deferred else "", "reasons": "|".join(codes),
                                "quote": quote[:1500]})
    groups = {g: sum(by_code[c] for c in codes) for g, codes in TD_GROUPS.items()}
    return {"rows_checked": dict(checked), "by_code": dict(by_code), "by_code_scored": dict(scored),
            "samples": dict(samples), "groups": groups, "partial": partial}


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
        db.execute(sql_text("SET TRANSACTION READ ONLY"))
        try:
            res["summary_marks"] = check_summary_marks(db)
        except Exception as e:
            db.rollback()
            db.execute(sql_text("SET TRANSACTION READ ONLY"))
            res["summary_marks"] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        try:
            res["row_text"] = check_row_text(db)
        except Exception as e:
            res["row_text"] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        db.rollback()
        db.execute(sql_text("SET TRANSACTION READ ONLY"))
        try:
            res["target_date"] = check_target_date(db)
        except Exception as e:
            res["target_date"] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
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
        n = res["summary_marks"].get("conflicts", 0)
        if n > int(base.get("summary_mark_conflicts", 0)):
            alerts.append(f"{n} shown calls: summary mark against the result > baseline "
                          f"{base.get('summary_mark_conflicts', 0)}")
        for key, n in (res["row_text"].get("groups") or {}).items():
            if n > int(base.get(key, 0)):
                alerts.append(f"{n} shown calls: {TEXT_WORDS.get(key, key)} > baseline {base.get(key, 0)}")
        for key, n in (res["target_date"].get("groups") or {}).items():
            if n > int(base.get(key, 0)):
                alerts.append(f"{n} shown calls: {TD_WORDS.get(key, key)} > baseline {base.get(key, 0)}")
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


# Lines of the daily health email (jobs/health_alert.py), Hebrew like the
# rest of it. Each line is red when its count is above its baseline.
HEALTH_NAMES = {
    "verdict_mismatches": "ציון שלא יוצא מהמספרים השמורים בשורה",
    "copies": "עותקים של המלצות וול סטריט שנכנסו",
    "headline_other_stock": "כותרת חדשות על מניה אחרת",
    "headline_not_named": "כותרת חדשות שלא מזכירה את המניה",
    "text_target": "יעד שלא נאמר בציטוט",
    "text_direction": "כיוון שסותר את הציטוט, התווית, הדירוג או היעד",
    "text_ticker": "ציטוט או תווית על מניה אחרת",
    "text_label": "תווית במקום המשפט שנאמר",
    "text_wallst_target": "יעד וול סטריט שונה משורת המקור",
    "text_same_moment": "רגע אחד בסרטון שנשמר על יותר מ-3 מניות (קבוצות)",
    "summary_mark_conflicts": "משפט סיכום שהסימן בו (✓/✗) סותר את התוצאה",
    "td_target_unstored": "יוטיוב/X: יעד שנאמר ולא נשמר",
    "td_coin_scale": "מטבע: יעד שנשמר בלי האלפים",
    "td_window_youtube": "יוטיוב: תאריך סיום רחוק יותר מ-14 יום מהזמן שנאמר",
    "td_window_x": "X: תאריך סיום רחוק מהזמן שנאמר (רשימת קריאה)",
    "td_unruled": "רמת קנייה כיעד, יעד באחוזים, או חלון רחוק ב-15 יום (נקודות A/B/C שלך)",
}
STALE_HOURS = 36


def health_lines(db, now: datetime | None = None) -> list[tuple[str, bool, str]]:
    """(name, ok, detail) per line, from config['replay_check_last']. Empty
    when the check is off and never ran."""
    now = now or datetime.utcnow()
    row = db.execute(sql_text("SELECT value FROM config WHERE key = 'replay_check_last'")).first()
    last = json.loads(row[0]) if row and row[0] else None
    if not last:
        return [("בדיקה לילית של השורות", False, "הבדיקה לא רצה עדיין")] if enabled() else []
    out = []
    try:
        age = now - datetime.fromisoformat(last.get("ran_at", ""))
    except ValueError:
        age = None
    if enabled() and (age is None or age > timedelta(hours=STALE_HOURS)):
        out.append(("בדיקה לילית של השורות", False, f"ריצה אחרונה {last.get('ran_at')} UTC"))
    brow = db.execute(sql_text("SELECT value FROM config WHERE key = 'replay_check_baseline'")).first()
    try:
        base = json.loads(brow[0]) if brow and brow[0] else {}
    except ValueError:
        base = {}
    v, c, h = last.get("verdicts") or {}, last.get("copies") or {}, last.get("headlines") or {}
    t = last.get("row_text") or {}
    counts = {
        "verdict_mismatches": (v.get("mismatches"), v.get("sample_ids")),
        "copies": (c.get("copies_found"), c.get("sample_ids")),
        "headline_other_stock": (h.get("other_stock"), h.get("sample_ids")),
        "headline_not_named": (h.get("not_named"), h.get("not_named_sample_ids")),
        "summary_mark_conflicts": ((last.get("summary_marks") or {}).get("conflicts"),
                                   (last.get("summary_marks") or {}).get("sample_ids")),
    }
    samples = t.get("samples") or {}
    for g, n in (t.get("groups") or {}).items():
        if g == "text_same_moment":
            ids = [i for s in t.get("same_moment_sample") or [] for i in s.get("ids", [])[:1]]
        else:
            ids = [i for r in TEXT_GROUPS.get(g, ()) for i in samples.get(r, [])]
        counts[g] = (n, ids)
    td = last.get("target_date") or {}
    tds = td.get("samples") or {}
    for g, n in (td.get("groups") or {}).items():
        counts[g] = (n, [i for c in TD_GROUPS.get(g, ()) for i in tds.get(c, [])])
    for key, (n, ids) in counts.items():
        if n is None:
            continue
        b = int(base.get(key, 0))
        detail = f"{n:,} (מותר עד {b:,})" + (": " + ", ".join(str(i) for i in (ids or [])[:5]) if n else "")
        out.append((f"בדיקה לילית: {HEALTH_NAMES.get(key, key)}", n <= b, detail))
    for part in ("row_text", "target_date", "headlines", "x_instrument", "summary_marks"):
        err = (last.get(part) or {}).get("error")
        if err:
            out.append((f"בדיקה לילית: {part}", False, f"שגיאה: {err}"))
    return out


def text_only(csv_path: str | None = None) -> dict:
    """Run check 5 alone in a read-only transaction, write nothing to the
    database, and optionally write every flagged row to a CSV for reading
    by hand. For the first look at production before a baseline is set."""
    import csv
    from database import SessionLocal
    db = SessionLocal()
    rows: list = []
    try:
        db.execute(sql_text("SET TRANSACTION READ ONLY"))
        res = check_row_text(db, collect=rows if csv_path else None)
        db.rollback()
    finally:
        db.close()
    if csv_path:
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["id", "source", "ticker", "direction", "target", "entry",
                                              "outcome", "reasons", "quote"])
            w.writeheader()
            w.writerows(rows)
        res["csv"] = {"path": csv_path, "rows": len(rows)}
    return res


TD_CSV_FIELDS = ["id", "source", "ticker", "direction", "target", "entry", "call_date", "scored_end",
                 "window_days", "outcome", "deferred", "reasons", "quote"]


def _read_only_session():
    """A read-only session on DATABASE_URL with the psycopg2 driver named
    (SQLAlchemy 2.1 reads a bare postgresql:// as psycopg v3). Refuses sqlite
    and Railway-internal addresses with a plain message."""
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    url = os.environ.get("DATABASE_URL") or ""
    if not url or url.startswith("sqlite"):
        raise SystemExit("DATABASE_URL is not set to Postgres (export DATABASE_URL=\"$DATABASE_PUBLIC_URL\")")
    if ".railway.internal" in url:
        raise SystemExit("DATABASE_URL is an internal Railway address; use DATABASE_PUBLIC_URL")
    for pre in ("postgres://", "postgresql://"):
        if url.startswith(pre):
            url = "postgresql+psycopg2://" + url[len(pre):]
    eng = create_engine(url, pool_pre_ping=True, connect_args={"options": "-c default_transaction_read_only=on"})
    return sessionmaker(bind=eng)()


def _fixture_db(path: str, repeat: int):
    """Files only: shown-row tuples made from a labelled-sample JSONL file,
    repeated ``repeat`` times, served like the predictions query."""
    from datetime import datetime as _dt

    class _Res:
        def __init__(self, rows):
            self._rows, self._i = rows, 0

        def fetchmany(self, n):
            out = self._rows[self._i:self._i + n]
            self._i += n
            return out

        def execution_options(self, **k):
            return self

    base = []
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        st = "youtube" if r.get("s") == "y" else "x"
        c = _dt.fromisoformat(r["c"]) if r.get("c") else None
        x = _dt.fromisoformat(r["x"]) if r.get("x") else None
        base.append((r["id"], r.get("t", ""), r.get("d"), r.get("tg"), r.get("en"), st, r.get("q") or "",
                     c, x, r.get("w"), r.get("o"), False, "", ""))
    if not base:
        raise SystemExit(f"fixture {path} has no rows")
    rows = [(b[0] * 1000 + k,) + b[1:] for k in range(repeat) for b in base]

    class _DB:
        def execute(self, stmt, *a, **k):
            sql = str(stmt)
            if any(w in sql.upper() for w in ("UPDATE ", "INSERT ", "DELETE ")):
                raise AssertionError("fixture db: write attempted")
            return _Res(rows if "FROM predictions" in sql else [])

        def rollback(self):
            pass

        def close(self):
            pass
    return _DB(), len(rows)


def target_date_only(csv_path: str | None = None, max_minutes: float = 12.0, fixture: str | None = None,
                     repeat: int = 1) -> dict:
    """Run check 6 alone, read-only, nothing stored; every flagged row goes to
    a CSV for reading by hand (the list of existing calls to fix, 12-27).
    ``fixture``: files-only run on a JSONL sample (no database) for timing.
    Prints the clock and the code fingerprints before it reads anything."""
    import csv
    import hashlib
    import subprocess
    import time
    here = os.path.dirname(os.path.abspath(__file__))
    for f in (os.path.join(here, "replay_check.py"), os.path.join(here, "..", "services", "target_date_check.py")):
        print(f"[target-date] sha256 {os.path.basename(f)} {hashlib.sha256(open(f, 'rb').read()).hexdigest()}",
              flush=True)
    print("[target-date] date -u:", subprocess.run(["date", "-u"], capture_output=True, text=True).stdout.strip(),
          flush=True)
    started = time.monotonic()
    deadline = started + max_minutes * 60
    rows: list = []
    if fixture:
        db, n = _fixture_db(fixture, repeat)
        print(f"[target-date] files only: {n} fixture rows, no database", flush=True)
    else:
        db = _read_only_session()
    res: dict = {}
    try:
        if not fixture:
            db.execute(sql_text("SET TRANSACTION READ ONLY"))
        res = check_target_date(db, collect=rows if csv_path else None, deadline=deadline)
        db.rollback()
    finally:
        db.close()
        if csv_path:
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=TD_CSV_FIELDS)
                w.writeheader()
                w.writerows(rows)
            res["csv"] = {"path": csv_path, "rows": len(rows),
                          "sha256": hashlib.sha256(open(csv_path, "rb").read()).hexdigest()}
    res["seconds"] = round(time.monotonic() - started, 1)
    if res.get("partial"):
        print("[target-date] PARTIAL: stopped at the time cap", flush=True)
    return res


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Nightly replay check. Without flags: the full job "
                                 "(reads, then stores its result in config). --text-only: check 5 "
                                 "alone, read-only, nothing stored.")
    ap.add_argument("--text-only", action="store_true")
    ap.add_argument("--target-date-only", action="store_true",
                    help="check 6 alone (YouTube/X target and date vs words), read-only, nothing stored")
    ap.add_argument("--max-minutes", type=float, default=12.0, help="with --target-date-only: stop cleanly here")
    ap.add_argument("--fixture", default=None, help="with --target-date-only: files-only run on a JSONL sample")
    ap.add_argument("--repeat", type=int, default=1, help="with --fixture: repeat the sample N times")
    ap.add_argument("--csv", default=None, help="with --text-only / --target-date-only: write every flagged row here")
    a = ap.parse_args()
    if a.target_date_only:
        out = target_date_only(a.csv, a.max_minutes, a.fixture, a.repeat)
    else:
        out = text_only(a.csv) if a.text_only else run()
    print(json.dumps(out, indent=1, default=str))
