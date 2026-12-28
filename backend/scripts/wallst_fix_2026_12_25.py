#!/usr/bin/env python3
"""One combined fix for the data problems found by the 2026-12-23 checks.

DRY RUN BY DEFAULT: reads only (read-only session, SELECT only) and writes
files. Nothing changes in the database without ``--apply``, and ``--apply``
needs Nimrod's typed "כן" for this exact plan file (skill
eidolum-db-change-safely, step 6).

What it fixes, in this order (order matters, the parts overlap):

  1. COPIES (D1 + D2, services/wallst_copies.py). Every Wall St action counts
     once. Copies are HIDDEN, never deleted: is_duplicate_copy = TRUE,
     duplicate_of_id = the row that stays, outcome = 'unresolved' (off every
     accuracy count, same pattern as is_no_claim / is_holding_disclosure).
     Rule for the row that stays: Benzinga before other feeds before FMP,
     then the earliest date, then the lowest id. The verdict is not part of
     the rule.
  2. VERDICTS (services/verdict_rule.py), on rows that stay only:
       a. split-scale: scored calls with a split after the call date;
       b. stale: scored calls whose stored verdict does not follow from their
          own stored entry + return under today's rule.
     Each candidate is rebuilt from price_bars at the call's price scale; a
     row is changed only when the rebuild is clean ('ok'), else it is listed
     as needs_review and left alone.
  3. WRONG INSTRUMENT on X: X calls whose $SYMBOL is a coin, token or future
     but was priced as a stock. The dry run lists candidates; only rows a
     person marked "hide" in x_instrument_reviewed.csv are changed:
     is_ambiguous_symbol = TRUE, outcome = 'unresolved' (existing flag).

Sealed rows: none of the changed columns is in the seal fingerprint
(services/record_lock.FINGERPRINT_COLUMNS: id, forecaster, ticker, direction,
target, date, window, source link), so every sealed row still checks as
"not edited". The fix is still listed publicly in services/record_corrections.py.

Usage (on the PC, from backend/ of a checkout of this branch):

  # 1. dry run (read-only)
  railway run --service Postgres -- python scripts/wallst_fix_2026_12_25.py --out ~/wallst-fix/run1
  # 2. change log, files only: one JSON line per changed field, BEFORE the apply;
  #    the numbers shown to Nimrod are counted from this file
  python scripts/wallst_fix_2026_12_25.py --change-log ~/wallst-fix/run1 --plan plan_stage_a.json.gz
  # 3. apply (only after his typed "כן" for that plan; migration 0030 first if it hides copies)
  railway run --service Postgres -- python scripts/wallst_fix_2026_12_25.py --apply ~/wallst-fix/run1 \
      --plan plan_stage_a.json.gz --confirm <plan sha256> --approved-by <id of his message>
  # 4. undo (puts back every old value from the backup the apply wrote; logged too)
  railway run --service Postgres -- python scripts/wallst_fix_2026_12_25.py --undo ~/wallst-fix/run1/backup_<ts>.json.gz [--confirm-undo]

Environment: DATABASE_PUBLIC_URL (else DATABASE_URL; never printed). Optional
MASSIVE_API_KEY: a second split table to check fmp_splits against.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import wallst_copies as wc            # noqa: E402
from services import verdict_rule as vr             # noqa: E402

SCRIPT_VERSION = "2026-12-23.7"
SCORED = ("hit", "near", "miss", "correct", "incorrect")
SEED = 20261225

WALLST_SQL = ("(p.source_type = 'article' OR p.verified_by IN (" +
              ", ".join(f"'{f}'" for f in wc.WALLST_FEEDS) + "))")
X_SQL = "(p.source_type IN ('x', 'twitter') OR p.verified_by = 'x_scraper')"

# Futures and index symbols that X traders write with a $ and that collide
# with stock tickers (check 3 found $ES priced as Eversource).
FUTURES = {"ES", "NQ", "YM", "RTY", "CL", "GC", "SI", "NG", "ZB", "ZN", "VX", "MES", "MNQ", "SPX", "NDX", "DXY"}
COIN_WORDS = re.compile(r"\b(coin|coins|token|tokens|crypto|altcoin|alts|memecoin|airdrop|defi|onchain|on-chain|"
                        r"blockchain|staking|dex|binance|coinbase|solana|ethereum|bitcoin|btc|eth|sats|web3|"
                        r"layer ?[12]|l[12]\b|mcap|market cap of \$?\d+ ?[mk]\b)", re.I)


# ----------------------------------------------------------------- helpers

def connect(readonly: bool):
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL / DATABASE_PUBLIC_URL not set")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=readonly, autocommit=False)
    cur = conn.cursor()
    cur.execute("SET statement_timeout = '30min'")
    return conn


def fetch_dicts(cur, sql, params=None):
    cur.execute(sql, params or {})
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def f(x):
    return None if x is None else float(x)


def acc_of(outcomes):
    n = s = 0.0
    for o in outcomes:
        if o in SCORED:
            n += 1
            s += 1 if o in ("hit", "correct") else (0.5 if o == "near" else 0)
    return (s / n * 100 if n else None), int(n)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def write_csv(path, header, rows):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def log(*a):
    print(*a, flush=True)


# ----------------------------------------------------------------- loading

def has_column(cur, table, col):
    cur.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", (table, col))
    return cur.fetchone() is not None


def load_all(cur):
    """Every prediction with what the plan needs. Visibility (would the site
    count it today?) comes from the live hedged_filter_sql, so totals match
    the site's global stats query (jobs/refresh_global_stats.py)."""
    from routers._prediction_filters import hedged_filter_sql
    vis = hedged_filter_sql("p")
    vis_expr = "TRUE" + vis
    dup_col = "p.is_duplicate_copy" if has_column(cur, "predictions", "is_duplicate_copy") else "FALSE"
    rows = fetch_dicts(cur, f"""
        SELECT p.id, p.forecaster_id, UPPER(p.ticker) AS ticker, p.direction,
               p.prediction_date::date AS prediction_date, p.evaluation_date::date AS evaluation_date,
               p.window_days, CASE WHEN {WALLST_SQL} THEN COALESCE(p.context, '') ELSE '' END AS context, p.outcome, p.verified_by,
               p.target_price, p.entry_price, p.actual_return, p.sp500_return, p.alpha,
               p.source_type, COALESCE(p.prediction_category, 'ticker_call') AS prediction_category,
               COALESCE(p.prediction_type, 'price_target') AS prediction_type, p.sector,
               COALESCE(p.is_ambiguous_symbol, FALSE) AS is_ambiguous_symbol,
               {dup_col} AS is_duplicate_copy,
               ({vis_expr}) AS visible,
               {WALLST_SQL} AS is_wallst, {X_SQL} AS is_x,
               CASE WHEN {X_SQL} THEN COALESCE(p.exact_quote, p.context, '') ELSE '' END AS quote
        FROM predictions p
    """)
    return rows


def load_splits(cur):
    sp = defaultdict(dict)
    cur.execute("SELECT UPPER(symbol), date::date, numerator::float, denominator::float FROM fmp_splits "
                "WHERE numerator > 0 AND denominator > 0")
    for t, d, n, m in cur.fetchall():
        sp[t][d] = n / m
    return dict(sp)


MASSIVE_MAX_PAGES = 200     # ~30k splits since 2010 at 1000 a page; far more means a loop


def load_massive_splits(client=None, sleep_s=13.0, max_pages=MASSIVE_MAX_PAGES):
    """Second split table from Massive, page by page.

    next_url carries the page cursor in its query string. httpx 0.28's
    ``params=`` REPLACES a URL's query string, which dropped the cursor and
    asked for page 2 forever (dry run 2, 2026-12-23). So the key is merged
    into the URL, a repeated next_url or too many pages stops the run with an
    error, and every page is logged."""
    key = os.environ.get("MASSIVE_API_KEY")
    if not key:
        return None
    import httpx
    get = (client or httpx).get
    sp = defaultdict(dict)
    url = httpx.URL("https://api.massive.com/v3/reference/splits",
                    params={"execution_date.gte": "2010-01-01", "limit": 1000})
    seen = set()
    pages = 0
    while url is not None:
        url = httpx.URL(str(url))
        bare = str(url.copy_remove_param("apiKey"))
        if bare in seen:
            raise RuntimeError(f"Massive paging repeated a page after {pages} pages")
        if pages >= max_pages:
            raise RuntimeError(f"Massive paging passed {max_pages} pages")
        seen.add(bare)
        r = get(url.copy_merge_params({"apiKey": key}), timeout=60)
        r.raise_for_status()
        j = r.json()
        res = j.get("results", [])
        for s in res:
            sp[s["ticker"].upper()][dt.date.fromisoformat(s["execution_date"])] = s["split_to"] / s["split_from"]
        pages += 1
        nxt = j.get("next_url")
        log(f"massive split page {pages}: {len(res)} rows, next={'yes' if nxt else 'no'}")
        url = nxt or None
        if url is not None and sleep_s:
            time.sleep(sleep_s)    # free tier: 5 requests a minute
    log("massive split pages", pages, "tickers", len(sp))
    return dict(sp)


def load_bars(cur, tickers):
    bars = defaultdict(dict)
    tickers = sorted(tickers)
    for i in range(0, len(tickers), 200):
        cur.execute("SELECT UPPER(ticker), bar_date::date, close::float FROM price_bars "
                    "WHERE UPPER(ticker) = ANY(%s) AND close > 0", (tickers[i:i + 200],))
        for t, d, c in cur.fetchall():
            bars[t][d] = c
    return {t: vr.Series(b) for t, b in bars.items()}


# ----------------------------------------------------------------- dry run

def is_rescorable(r):
    from crypto_prices import is_crypto_for_source
    return (r["outcome"] in ("hit", "near", "miss")
            and r["prediction_category"] == "ticker_call"
            and r["prediction_type"] not in ("position_disclosure", "sector_call")
            and r["direction"] in ("bullish", "bearish", "neutral")
            and r["prediction_date"] and r["evaluation_date"]
            and (r["sector"] or "") != "Crypto"
            # YouTube rows are left to the YouTube hide of the same day (other
            # thread), so the two fixes never touch the same row
            and (r["source_type"] or "") != "youtube"
            and not is_crypto_for_source(r["ticker"], r["verified_by"]))


HIT_AGAINST_MOVE_PCT = -5.0   # a new "hit" whose direction-aware move is worse than this goes to a person
SPINOFF_SCALE = 0.8           # a split-scale change must survive a 20% error in the old price level


def guard(r, res, kind, splits, series):
    """Why a rebuilt verdict must NOT be applied (None = apply). Added after
    the first PC dry run (12-23): its hand-read sample found verdict changes
    built on a stored direction that contradicts the call's text (16 of 39),
    a bearish call turned "hit" while the stock rose 35% (GE 270653), an
    entry level likely bent by spin-offs (GE) and a target far off the price
    scale (JMEI 228507)."""
    d = r["direction"]
    if r["is_wallst"] and wc.direction_contradicts_text(d, r["context"]):
        return "direction_contradicts_text"
    signed = -res["raw_move"] if d == "bearish" else res["raw_move"]
    if res["outcome"] == "hit" and d in ("bullish", "bearish") and signed < HIT_AGAINST_MOVE_PCT:
        return "hit_against_move"
    tg = f(r["target_price"])
    # The API's boot block "Reclassify hold/neutral predictions", phase 3, sets
    # direction = 'neutral' on every row whose context says Maintains/Reaffirms
    # and whose target is within 3% of entry_price, on EVERY boot, without
    # re-scoring. direction is in the record-lock fingerprint, so a new entry
    # that lands within 3% of the target would flip a sealed row at the next
    # restart and leave a verdict built for the old direction.
    ctx = r.get("context") or ""
    if (tg and d != "neutral" and res.get("entry") and res["entry"] > 0
            and abs(tg - res["entry"]) / res["entry"] < 0.03
            and ("Maintains" in ctx or "Reaffirms" in ctx)):
        return "boot_reclassify_would_flip"
    if tg and d in ("bullish", "bearish"):
        if (d == "bullish" and tg < res["entry"] * 0.98) or (d == "bearish" and tg > res["entry"] * 1.02):
            return "target_wrong_side"
        # the target was dropped as implausible for the price (target_sanity):
        # the call would fall back to the no-target rule. A target ~15x the
        # price means a wrong price series (BBBY 281392, 2012: the symbol
        # later belonged to another company), so hold it for any kind.
        if res["target_used"] is None:
            return "target_dropped_after_scale" if kind == "split" else "target_dropped"
        if kind == "split":
            # bars can carry spin-off adjustments no split table lists (GE):
            # the old price level would then be too low by an unknown factor
            alt = vr.verdict(d, res["entry"], res["exit"], tg * SPINOFF_SCALE, r["window_days"])[0]
            if alt != res["outcome"]:
                return "fragile_to_unseen_spinoff"
    return None


def dry_run(out):
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    started = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
    log("run_started_utc", started, "script", SCRIPT_VERSION, "sha256", sha256_file(__file__))
    # second split table first: its pages wait 13 s each, and no DB read
    # transaction should stay open meanwhile
    second = None
    try:
        second = load_massive_splits()
    except Exception as e:     # a second table is a check, not a must
        msg = str(e).replace(os.environ.get("MASSIVE_API_KEY") or "\0", "***")   # never log the key
        log("massive splits unavailable:", type(e).__name__, msg[:200])
    conn = connect(readonly=True)
    cur = conn.cursor()
    rows = load_all(cur)
    by_id = {r["id"]: r for r in rows}
    log("rows", len(rows), f"{time.time() - t0:.0f}s")

    # ---- 1. copies
    ws = [r for r in rows if r["is_wallst"] and not r["is_duplicate_copy"]]
    listing_map, _ = wc.learn_listing_map(ws)
    hide = wc.plan_copies(ws, listing_map)
    with open(os.path.join(out, "listing_map.json"), "w") as fh:
        json.dump({"learned_utc": started, "rule": "n>=3 events, main ticker in >=80%",
                   "map": dict(sorted(listing_map.items()))}, fh, indent=1)
    ev = getattr(wc.learn_listing_map, "last_evidence", {})
    write_csv(os.path.join(out, "listing_map_by_events.csv"), ["listing", "main", "events", "clear_events", "clear_with_main"],
              [(t, listing_map[t], *ev.get(t, ("", "", ""))) for t in sorted(listing_map, key=lambda t: -ev.get(t, (0,))[0])])
    log("wallst rows", len(ws), "listings mapped", len(listing_map), "copies to hide", len(hide))

    # ---- 2. verdicts on rows that stay
    fmp = load_splits(cur)
    second_start = min((d for sp in second.values() for d in sp), default=None) if second else None
    agreed, disputed = vr.merge_split_tables(fmp, second, start=second_start)
    split_tickers = {t for t, s in agreed.items() if s}

    cand = {}
    stale_flag = 0
    for r in rows:
        if r["id"] in hide or not is_rescorable(r):
            continue
        t = r["ticker"]
        reasons = []
        if t in split_tickers and any(ex > r["prediction_date"] for ex in agreed[t]):
            reasons.append("split")
        if t in disputed and any(ex > r["prediction_date"] for ex in disputed[t]):
            reasons.append("split_disputed")
        e, ret = f(r["entry_price"]), f(r["actual_return"])
        if e and e > 0 and ret is not None and ret > -100:
            from services.eval_caps import max_return_pct
            if abs(abs(ret) - max_return_pct(r["window_days"])) > 1e-6:
                if vr.replay_from_stored(r["direction"], e, ret, f(r["target_price"]), r["window_days"]) != r["outcome"]:
                    reasons.append("replay_mismatch")
                    stale_flag += 1
        if reasons:
            cand[r["id"]] = reasons
    log("verdict candidates", len(cand), "replay mismatches", stale_flag)
    series = load_bars(cur, {by_id[i]["ticker"] for i in cand})
    log("bars loaded for", len(series), "tickers", f"{time.time() - t0:.0f}s")

    rescore, review = {}, []
    kind_counts = Counter()
    for i, reasons in cand.items():
        r = by_id[i]
        if "split_disputed" in reasons:
            review.append((i, r["ticker"], ";".join(reasons), "split tables disagree"))
            continue
        s = series.get(r["ticker"])
        if s is None:
            review.append((i, r["ticker"], ";".join(reasons), "no_bars"))
            continue
        res = vr.rescore_from_bars(direction=r["direction"], call_date=r["prediction_date"],
                                   eval_date=r["evaluation_date"], target=f(r["target_price"]),
                                   window_days=r["window_days"], series=s, splits=agreed.get(r["ticker"], {}))
        if res["status"] != "ok":
            review.append((i, r["ticker"], ";".join(reasons), res["reason"]))
            continue
        kind = "split" if "split" in reasons else "stale"
        if kind == "stale" and not f(r["target_price"]):
            # scored under an older no-target rule (near for a small move);
            # today's rule only knows hit/miss. A rule change, not a data
            # error: kept apart so it is decided on its own (not in stage A)
            kind = "stale_no_target"
        if res["outcome"] != r["outcome"]:
            why = guard(r, res, kind, agreed.get(r["ticker"], {}), s)
            if why:
                review.append((i, r["ticker"], ";".join(reasons), why))
                kind_counts[(kind, "held:" + why)] += 1
                continue
            rescore[i] = dict(res, kind=kind, reasons=reasons)
            kind_counts[(kind, r["outcome"], res["outcome"])] += 1
        else:
            kind_counts[(kind, "same")] += 1
    log("verdicts to change", len(rescore), "needs_review", len(review))

    # ---- 3. X wrong instrument (candidates; a person decides)
    xcand = []
    for r in rows:
        if not r["is_x"] or r["id"] in hide or r["is_ambiguous_symbol"] or (r["sector"] or "") == "Crypto":
            continue
        why = []
        if r["ticker"] in FUTURES:
            why.append("futures_symbol")
        if COIN_WORDS.search(r["quote"] or ""):
            why.append("coin_words")
        nums = [float(x.replace(",", "")) for x in re.findall(r"\$\s?(\d[\d,]*\.?\d*)", r["quote"] or "")[:8]
                if x.replace(",", "").replace(".", "", 1).isdigit()]
        e = f(r["entry_price"])
        if e and nums and all(n < 0.2 * e or n > 5 * e for n in nums):
            why.append("price_levels_off_scale")
        # the first run showed price levels alone flag real stock calls (options
        # recaps, GLJ targets): a candidate needs a futures symbol or coin words
        if why and ("futures_symbol" in why or "coin_words" in why):
            xcand.append((r["id"], r["ticker"], r["outcome"], e, ";".join(why), (r["quote"] or "")[:300]))
    reviewed = {}
    rp = os.path.join(out, "x_instrument_reviewed.csv")
    if os.path.exists(rp):
        with open(rp) as fh:
            for row in csv.DictReader(fh):
                if row.get("decision", "").strip().lower() == "hide":
                    reviewed[int(row["id"])] = row.get("note", "")
    log("x instrument candidates", len(xcand), "marked hide", len(reviewed))

    # ---- direction vs text over all Wall St rows that stay (count only, nothing changed)
    contra = [r for r in ws if r["id"] not in hide and wc.direction_contradicts_text(r["direction"], r["context"])]
    contra_scored = sum(1 for r in contra if r["outcome"] in SCORED)
    rnd0 = random.Random(SEED + 1)
    write_csv(os.path.join(out, "direction_contradicts_text_sample.csv"),
              ["id", "ticker", "direction", "outcome", "feed", "context"],
              [(r["id"], r["ticker"], r["direction"], r["outcome"], r["verified_by"], r["context"][:160])
               for r in rnd0.sample(contra, min(60, len(contra)))])

    # ---- 4. open point: listing rows that stay, target vs price scale
    cur_rows = []
    for r in ws:
        if r["id"] in hide or not wc.is_listing_ticker(r["ticker"]):
            continue
        e, tg = f(r["entry_price"]), f(r["target_price"])
        if e and tg and e > 0:
            cur_rows.append((r["id"], r["ticker"], tg / e))
    us_ratio = [f(r["target_price"]) / f(r["entry_price"]) for r in ws
                if r["id"] not in hide and not wc.is_listing_ticker(r["ticker"])
                and f(r["entry_price"]) and f(r["target_price"]) and f(r["entry_price"]) > 0]
    off = lambda xs: sum(1 for x in xs if x < 0.5 or x > 2.0)   # noqa: E731

    # ---- final state per changed row
    changes = []
    for i, h in hide.items():
        r = by_id[i]
        changes.append({"id": i, "kind": "copy_" + h["rule"], "kept_id": h["kept_id"],
                        "before": {"outcome": r["outcome"], "is_duplicate_copy": False, "duplicate_of_id": None},
                        "after": {"outcome": "unresolved", "is_duplicate_copy": True, "duplicate_of_id": h["kept_id"]}})
    from services.call_alpha import call_alpha
    from services.eval_caps import bounded_return
    for i, res in rescore.items():
        if i in reviewed:          # one change per row: the instrument fix wins
            continue
        r = by_id[i]
        ret = bounded_return(-res["raw_move"] if r["direction"] == "bearish" else res["raw_move"], r["window_days"])
        new_alpha = call_alpha(r["direction"], ret, f(r["sp500_return"]))
        changes.append({"id": i, "kind": "verdict_" + res["kind"], "reasons": res["reasons"],
                        "before": {"outcome": r["outcome"], "entry_price": f(r["entry_price"]),
                                   "actual_return": f(r["actual_return"]), "alpha": f(r["alpha"])},
                        "after": {"outcome": res["outcome"], "entry_price": res["entry"], "actual_return": ret,
                                  "alpha": new_alpha}})
    for i, note in reviewed.items():
        r = by_id.get(i)
        if not r or i in hide:
            continue
        changes.append({"id": i, "kind": "x_wrong_instrument", "note": note,
                        "before": {"outcome": r["outcome"], "is_ambiguous_symbol": bool(r["is_ambiguous_symbol"])},
                        "after": {"outcome": "unresolved", "is_ambiguous_symbol": True}})
    changes.sort(key=lambda c: (c["kind"], c["id"]))

    # ---- impact (before vs after, all parts together)
    cur.execute("SELECT id, name, COALESCE(firm, '') FROM forecasters")
    names = {a: (b, c) for a, b, c in cur.fetchall()}
    # alpha board (services/alpha_rank.py key mean*n/(n+20), n>=10, bullish, 13w windows closed in 2y)
    from routers._prediction_filters import hedged_filter_sql
    al = fetch_dicts(cur, f"""
        SELECT a.prediction_id, p.forecaster_id, a.alpha_13w FROM prediction_alpha_13w a
        JOIN predictions p ON p.id = a.prediction_id
        WHERE p.direction = 'bullish' AND a.window_close <= CURRENT_DATE
          AND a.window_close > CURRENT_DATE - 730
          AND NOT (p.source_type = 'youtube' AND p.source_timestamp_seconds IS NULL)
          {hedged_filter_sql('p')}""")

    def impact(chg, suffix=""):
        final = {r["id"]: r["outcome"] for r in rows}
        hidden_after = set()
        for c in chg:
            final[c["id"]] = c["after"]["outcome"]
            if c["kind"].startswith("copy_") or c["kind"] == "x_wrong_instrument":
                hidden_after.add(c["id"])
        vis = [r for r in rows if r["visible"]]
        imp = {
            "total_visible_before": len(vis),
            "total_visible_after_with_HIDE_DUPLICATE_COPIES_on": sum(1 for r in vis if r["id"] not in hidden_after),
            "checked_before": sum(1 for r in vis if r["outcome"] in SCORED),
            "checked_after": sum(1 for r in vis if final[r["id"]] in SCORED),
            "site_accuracy_before": round(acc_of(r["outcome"] for r in vis)[0], 2),
            "site_accuracy_after": round(acc_of(final[r["id"]] for r in vis)[0], 2),
            "wallst_visible_before": sum(1 for r in vis if r["is_wallst"]),
            "wallst_visible_after": sum(1 for r in vis if r["is_wallst"] and r["id"] not in hidden_after),
            "wallst_checked_before": sum(1 for r in vis if r["is_wallst"] and r["outcome"] in SCORED),
            "wallst_checked_after": sum(1 for r in vis if r["is_wallst"] and final[r["id"]] in SCORED),
        }
        byf = defaultdict(list)
        for r in vis:
            byf[r["forecaster_id"]].append(r)
        movers = []
        for fid, rs in byf.items():
            a0, n0 = acc_of(r["outcome"] for r in rs)
            a1, n1 = acc_of(final[r["id"]] for r in rs)
            if n0 >= 30 or n1 >= 30:
                movers.append((fid, *names.get(fid, ("", "")), a0, n0, a1, n1))
        el = [m for m in movers if m[4] >= 30]
        both = [m for m in el if m[6] >= 30]
        imp["forecasters_30plus_before"] = len(el)
        imp["move_ge_1pt"] = sum(1 for m in both if abs(m[5] - m[3]) >= 1)
        imp["move_ge_5pt"] = sum(1 for m in both if abs(m[5] - m[3]) >= 5)
        imp["fall_below_30_checked"] = sum(1 for m in el if m[6] < 30)
        imp["cross_50pct_up"] = sum(1 for m in both if m[3] < 50 <= m[5])
        imp["cross_50pct_down"] = sum(1 for m in both if m[5] < 50 <= m[3])
        top0 = [m[0] for m in sorted(el, key=lambda m: (-m[3], -m[4]))[:20]]
        el1 = [m for m in movers if m[6] >= 30]
        top1 = [m[0] for m in sorted(el1, key=lambda m: (-m[5], -m[6]))[:20]]
        imp["accuracy_top20_kept"] = len(set(top0) & set(top1))
        mv = sorted(both, key=lambda m: m[5] - m[3])
        write_csv(os.path.join(out, f"movers_accuracy{suffix}.csv"),
                  ["forecaster_id", "name", "firm", "acc_before", "checked_before", "acc_after", "checked_after", "change_pts"],
                  [(m[0], m[1], m[2], round(m[3], 1), m[4], round(m[5], 1), m[6], round(m[5] - m[3], 1))
                   for m in mv[:40] + mv[-40:]])
        write_csv(os.path.join(out, f"fall_below_30{suffix}.csv"),
                  ["forecaster_id", "name", "firm", "acc_before", "checked_before", "checked_after"],
                  [(m[0], m[1], m[2], round(m[3], 1), m[4], m[6]) for m in el if m[6] < 30])

        def board(rs):
            g = defaultdict(list)
            for x in rs:
                g[x["forecaster_id"]].append(float(x["alpha_13w"]))
            b = [(fid, sum(v) / (len(v) + 20), len(v)) for fid, v in g.items() if len(v) >= 10]
            b.sort(key=lambda t: (-t[1], -t[2], t[0]))
            return b
        b0 = board(al)
        b1 = board([x for x in al if x["prediction_id"] not in hidden_after])
        r1 = {fid: k for k, (fid, *_) in enumerate(b1)}
        imp["alpha_board_size"] = [len(b0), len(b1)]
        imp["alpha_top20_same_people"] = len({x[0] for x in b0[:20]} & {x[0] for x in b1[:20]})
        imp["alpha_top100_same_people"] = len({x[0] for x in b0[:100]} & {x[0] for x in b1[:100]})
        write_csv(os.path.join(out, f"alpha_top20{suffix}.csv"), ["rank_before", "name", "calls_before", "rank_after"],
                  [(k + 1, names.get(fid, ("?",))[0], n, (r1[fid] + 1) if fid in r1 else "off")
                   for k, (fid, _, n) in enumerate(b0[:20])])
        return imp

    imp = impact(changes)
    # stage A = split/stale verdicts with a target + X rows: needs no migration
    # and no code deploy (verdict columns + is_ambiguous_symbol, filtered live).
    # Not in it: the copies (stage B) and the old-rule no-target rows.
    stage_a = [c for c in changes if not c["kind"].startswith("copy_") and c["kind"] != "verdict_stale_no_target"]
    imp_a = impact(stage_a, "_stage_a")
    # stage B = the copies only (needs migration 0030 + HIDE_DUPLICATE_COPIES).
    # Stage A is already applied (2026-12-23 12:00 UTC) and its entry prices
    # were put back at 12:44, so a fresh run proposes those entry changes
    # again; they are NOT part of stage B and are counted apart below.
    stage_b = [c for c in changes if c["kind"].startswith("copy_")]
    imp_b = impact(stage_b, "_stage_b")
    entry_only = sum(1 for c in changes if c["kind"].startswith("verdict_")
                     and _norm(c["before"]["outcome"]) == _norm(c["after"]["outcome"]))

    # ---- files
    counts = Counter(c["kind"] for c in changes)
    counts_scored = Counter(c["kind"] for c in changes if c["before"]["outcome"] in SCORED)
    plan = {"script_version": SCRIPT_VERSION, "script_sha256": sha256_file(__file__), "created_utc": started,
            "counts": counts, "changes": changes}
    pp = os.path.join(out, "plan.json.gz")
    with gzip.open(pp, "wt") as fh:
        json.dump(plan, fh, default=str)
    ppa = os.path.join(out, "plan_stage_a.json.gz")
    with gzip.open(ppa, "wt") as fh:
        json.dump({**plan, "stage": "A (no copies)", "counts": Counter(c["kind"] for c in stage_a),
                   "changes": stage_a}, fh, default=str)
    ppb = os.path.join(out, "plan_stage_b.json.gz")
    with gzip.open(ppb, "wt") as fh:
        json.dump({**plan, "stage": "B (copies only)", "counts": Counter(c["kind"] for c in stage_b),
                   "changes": stage_b}, fh, default=str)
    write_csv(os.path.join(out, "needs_review.csv"), ["id", "ticker", "reasons", "why"], review)
    write_csv(os.path.join(out, "x_instrument_candidates.csv"),
              ["id", "ticker", "outcome", "entry", "why", "quote", "decision", "note"],
              [(*x, "", "") for x in xcand])
    write_csv(os.path.join(out, "split_disputed.csv"), ["ticker", "ex_date", "ratio"],
              [(t, ex, r) for t, s in sorted(disputed.items()) for ex, r in sorted(s.items())])
    rnd = random.Random(SEED)
    sample = []
    for kind in sorted(counts):
        ks = [c for c in changes if c["kind"] == kind]
        for c in rnd.sample(ks, min(25, len(ks))):
            r = by_id[c["id"]]
            k = by_id.get(c.get("kept_id")) if c.get("kept_id") else None
            sample.append((kind, c["id"], r["ticker"], r["direction"], r["prediction_date"], r["evaluation_date"],
                           f(r["target_price"]), r["verified_by"], r["context"][:140],
                           c["before"]["outcome"], c["after"]["outcome"],
                           (k["id"], k["ticker"], k["prediction_date"], k["verified_by"], k["outcome"]) if k else "",
                           json.dumps({kk: v for kk, v in c["after"].items() if kk != "outcome"}, default=str)))
    write_csv(os.path.join(out, "sample_for_hand_check.csv"),
              ["kind", "id", "ticker", "direction", "call_date", "eval_date", "target", "feed", "context",
               "outcome_before", "outcome_after", "kept_row", "after_values"], sample)
    summary = {
        "script_version": SCRIPT_VERSION, "run_started_utc": started,
        "run_seconds": round(time.time() - t0), "plan_sha256": sha256_file(pp),
        "rows_changed_by_kind": counts, "of_them_scored_before": counts_scored,
        "verdict_changes_detail": {f"{k[0]}:{k[1]}->{k[2]}" if len(k) == 3 else f"{k[0]}:{k[1]}": v
                                   for k, v in kind_counts.items()},
        "needs_review": len(review), "needs_review_why": Counter(x[3].split(":")[0] for x in review),
        "x_instrument_candidates": len(xcand), "x_marked_hide": len(reviewed),
        "split_table": {"fmp_tickers": len(fmp), "second_table": second is not None,
                        "disputed_tickers": len(disputed)},
        "listing_rows_kept_with_target": len(cur_rows),
        "listing_rows_target_off_scale_0.5_2x": off([x[2] for x in cur_rows]),
        "us_rows_target_off_scale_0.5_2x_share": round(off(us_ratio) / max(1, len(us_ratio)) * 100, 2),
        "listings_mapped": len(listing_map),
        "wallst_rows_direction_contradicts_text": len(contra),
        "of_them_scored": contra_scored,
        "massive_split_table_from": str(second_start) if second else None,
        "impact": imp,
        "stage_a_plan_sha256": sha256_file(ppa),
        "stage_a_rows_changed_by_kind": Counter(c["kind"] for c in stage_a),
        "stage_a_impact": imp_a,
        "stage_b_plan_sha256": sha256_file(ppb),
        "stage_b_rows_changed_by_kind": Counter(c["kind"] for c in stage_b),
        "stage_b_impact": imp_b,
        "verdict_rows_same_outcome_entry_or_return_only": entry_only,
    }
    with open(os.path.join(out, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1, default=str)
    log(json.dumps(summary, indent=1, default=str))
    log("run_finished_utc", dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"))
    conn.close()


# ----------------------------------------------------------------- apply / undo

COLUMNS = {"outcome": "text", "is_duplicate_copy": "boolean", "duplicate_of_id": "bigint",
           "is_ambiguous_symbol": "boolean", "entry_price": "double precision", "actual_return": "double precision",
           "alpha": "double precision"}


def _norm(v):
    if isinstance(v, float):
        return round(v, 4)
    try:
        import decimal
        if isinstance(v, decimal.Decimal):
            return round(float(v), 4)
    except Exception:
        pass
    return v


COLUMNS["evaluation_summary"] = "text"


def stale_summary_ids(cur, changes, side):
    """Rows whose ``side`` sets a result but not the summary sentence, while
    the stored sentence's mark says another result (services/summary_mark).
    12-26: plan c2c7f949 changed 660 results and left 578 contradicting
    sentences that the public API returns next to the result."""
    from services.summary_mark import mark_conflicts
    need = {c["id"]: c[side]["outcome"] for c in changes
            if "outcome" in c[side] and "evaluation_summary" not in c[side]}
    if not need:
        return []
    cur.execute("SELECT id, evaluation_summary FROM predictions WHERE id = ANY(%s)", (list(need),))
    return sorted(pid for pid, s in cur.fetchall() if mark_conflicts(s, need[pid]))


def direction_only_scored_ids(cur, changes, side):
    """Ids whose change sets a new direction on a scored call (hit/near/miss)
    without carrying outcome. Such a row keeps a result scored for the old
    direction (2026-12-26: SAND 126919 shown as a Buy that rose 133%, scored a
    miss). Undo ('before') puts back what was there, so it is not checked."""
    if side != "after":
        return []
    other = "before"
    ids = [c["id"] for c in changes
           if "direction" in c[side] and "outcome" not in c[side]
           and _norm(c[side]["direction"]) != _norm(c[other].get("direction"))]
    if not ids:
        return []
    cur.execute("SELECT id FROM predictions WHERE id = ANY(%s) AND outcome IN ('hit', 'near', 'miss')", (ids,))
    return sorted(r[0] for r in cur.fetchall())


def _write(conn, changes, side):
    """Check every row still holds the other side's values, then write
    ``side`` ('after' to apply, 'before' to undo) in one transaction."""
    from psycopg2.extras import execute_values
    other = "before" if side == "after" else "after"
    cur = conn.cursor()
    ids = [c["id"] for c in changes]
    cols = sorted({k for c in changes for k in c[side]})
    cur.execute(f"SELECT id, {', '.join(cols)} FROM predictions WHERE id = ANY(%s) FOR UPDATE", (ids,))
    now = {r[0]: dict(zip(cols, r[1:])) for r in cur.fetchall()}
    drift = [c["id"] for c in changes if c["id"] not in now or any(
        _norm(now[c["id"]].get(k)) != _norm(v) for k, v in c[other].items())]
    if drift:
        conn.rollback()
        sys.exit(f"ABORT: {len(drift)} rows no longer hold the expected values (first: {drift[:10]}). Nothing written.")
    stale = stale_summary_ids(cur, changes, side)
    if stale:
        conn.rollback()
        sys.exit(f"ABORT: {len(stale)} rows would show a summary sentence whose mark contradicts the new result "
                 f"(first: {stale[:10]}). Put evaluation_summary in the plan (or undo the summary fix first). "
                 "Nothing written.")
    lone = direction_only_scored_ids(cur, changes, side)
    if lone:
        conn.rollback()
        sys.exit(f"ABORT: {len(lone)} scored rows would change direction and keep a result scored for the old "
                 f"direction (first: {lone[:10]}). Score them for the new direction and put outcome in the plan "
                 "(before and after, even when it stays the same). Nothing written.")
    by_cols = defaultdict(list)
    for c in changes:
        by_cols[tuple(sorted(c[side]))].append(c)
    for keyset, cs in by_cols.items():
        sets = ", ".join(f"{k} = v.{k}::{COLUMNS[k]}" for k in keyset)
        tmpl = "(" + ", ".join(["%s"] * (len(keyset) + 1)) + ")"
        vals = [(c["id"], *[c[side][k] for k in keyset]) for c in cs]
        execute_values(cur, f"UPDATE predictions p SET {sets} FROM (VALUES %s) AS v(id, {', '.join(keyset)}) "
                            f"WHERE p.id = v.id::bigint", vals, template=tmpl, page_size=5000)
    # after-check inside the same transaction: every row now holds ``side``
    cur.execute(f"SELECT id, {', '.join(cols)} FROM predictions WHERE id = ANY(%s)", (ids,))
    now = {r[0]: dict(zip(cols, r[1:])) for r in cur.fetchall()}
    bad = [c["id"] for c in changes if any(_norm(now[c["id"]].get(k)) != _norm(v) for k, v in c[side].items())]
    if bad:
        conn.rollback()
        sys.exit(f"ABORT: after-check failed on {len(bad)} rows (first: {bad[:10]}). Rolled back, nothing written.")
    return len(changes)


# ---- shared change log (format: project file data-collection/keep_gaps_2026-12-23/
# CHANGE_LOG_FORMAT.md): one JSON line per changed field, appended, never edited.
# Written from the plan BEFORE the apply (at null, approved_by "not applied"), and
# appended again by the apply with the time and Nimrod's message id.
CHANGE_REASONS = {
    "verdict_split": "Verdict rebuilt at the call-day price scale: a stock split after the call had put the stored entry and the target on different scales.",
    "verdict_stale": "Stored verdict did not follow from the row's own numbers under today's rule; rebuilt from stored prices.",
    "verdict_stale_no_target": "Stored verdict did not follow from the row's own numbers under today's no-target rule; rebuilt from stored prices.",
    "x_wrong_instrument": "X call on a coin, token or futures symbol was priced as a stock with the same letters; hidden and taken off the scores.",
    "copy_same_action": "Same analyst action stored twice; this row is the copy, hidden and taken off the scores.",
    "copy_other_listing": "Same analyst action stored again on another listing of the same company; this row is the copy, hidden and taken off the scores.",
}


def _git_commit():
    try:
        import subprocess
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=os.path.dirname(os.path.abspath(__file__)), timeout=5).stdout.strip() or None
    except Exception:
        return None


def change_log_lines(changes, fix, at, approved_by):
    commit = _git_commit() or ("script-sha256:" + sha256_file(__file__)[:12])
    for c in changes:
        reason = CHANGE_REASONS.get(c["kind"], c["kind"])
        extra = c.get("reasons") or c.get("note") or c.get("kept_id")
        if isinstance(extra, (list, tuple)):
            extra = ", ".join(str(x) for x in extra)
        if extra:
            reason += f" ({'copy of row ' + str(extra) if c.get('kept_id') else extra})"
        for field, new in c["after"].items():
            old = c["before"].get(field)
            if _norm(old) == _norm(new):
                continue
            yield {"at": at, "fix": fix, "table": "predictions", "id": c["id"], "field": field,
                   "old": old, "new": new, "reason": reason,
                   "script": "backend/scripts/wallst_fix_2026_12_25.py " + SCRIPT_VERSION,
                   "commit": commit, "approved_by": approved_by}


def change_log_header(fix, plan_sha, backup_file, lines, stage, at=None, approved_by=None):
    """First line of each block in the log, so a line can be traced to the
    backup that holds the whole old row without reading the script."""
    return {"header": True, "fix": fix, "stage": stage, "at": at, "plan_sha": plan_sha,
            "backup_file": backup_file, "rows": len({x["id"] for x in lines}), "lines": len(lines),
            "approved_by": approved_by}


def change_log_path(run_dir, plan_name):
    fix = ("wallst-stage-a" if "stage_a" in plan_name
           else "wallst-stage-b" if "stage_b" in plan_name else "wallst-full")
    d = os.path.join(run_dir, "change-log")
    os.makedirs(d, exist_ok=True)
    # one log per fix and run folder, whatever day the apply happens on
    found = sorted(f for f in os.listdir(d) if f.endswith(f"_{fix}.jsonl"))
    if len(found) > 1:
        sys.exit(f"More than one {fix} change log in {d}: {found}. Keep one.")
    if found:
        return fix, os.path.join(d, found[0])
    return fix, os.path.join(d, f"{dt.date.today().isoformat()}_{fix}.jsonl")


def _append_block(path, head, lines):
    with open(path, "a", encoding="utf-8") as fh:      # append, never rewrite
        for line in [head] + lines:
            fh.write(json.dumps(line, default=str, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def write_change_log(run_dir, plan_name="plan.json.gz"):
    """Files only, no DB: the pre-apply change log from a plan, plus the counts
    that go to Nimrod (counted from the log file itself, not from the plan)."""
    with gzip.open(os.path.join(run_dir, plan_name), "rt") as fh:
        plan = json.load(fh)
    fix, path = change_log_path(run_dir, plan_name)
    if os.path.exists(path):
        sys.exit(f"{path} exists; the log is append-only. Move it aside only if no apply was logged in it.")
    lines = list(change_log_lines(plan["changes"], fix, None, "not applied"))
    head = change_log_header(fix, sha256_file(os.path.join(run_dir, plan_name)), None, lines, "before apply")
    with open(path, "w", encoding="utf-8") as fh:
        for line in [head] + lines:
            fh.write(json.dumps(line, default=str, ensure_ascii=False) + "\n")
    rows, fields, outcome = set(), Counter(), Counter()
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            x = json.loads(raw)
            if x.get("header"):
                continue
            rows.add(x["id"])
            fields[x["field"]] += 1
            if x["field"] == "outcome":
                outcome[f"{x['old']}->{x['new']}"] += 1
    log(f"change log {path} (sha256 {sha256_file(path)}): {len(rows)} rows, {sum(fields.values())} field changes")
    log("by field:", dict(fields))
    log("outcome:", dict(outcome.most_common()))
    return path


def apply(run_dir, confirm, plan_name="plan.json.gz", approved_by=None):
    if not approved_by:
        sys.exit("--approved-by <id of Nimrod's typed approval message> is required; it goes into the change log.")
    pp = os.path.join(run_dir, plan_name)
    sha = sha256_file(pp)
    if confirm != sha:
        sys.exit(f"--confirm must be the plan's sha256 ({sha}); it is what Nimrod approved.")
    with gzip.open(pp, "rt") as fh:
        plan = json.load(fh)
    conn = connect(readonly=False)
    cur = conn.cursor()
    needs_col = any("is_duplicate_copy" in c["after"] for c in plan["changes"])
    if needs_col and not has_column(cur, "predictions", "is_duplicate_copy"):
        sys.exit("Migration 0030_duplicate_copies.sql has not run yet. Run it first (its own approval).")
    fix, clp = change_log_path(run_dir, plan_name)
    if not os.path.exists(clp):
        sys.exit(f"No pre-apply change log in {os.path.dirname(clp)}: run --change-log {run_dir} --plan {plan_name} "
                 "first (the numbers shown to Nimrod are counted from it).")
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bp = os.path.join(run_dir, f"backup_{ts}.json.gz")
    with gzip.open(bp, "wt") as fh:      # backup BEFORE the write: the plan's before-values, checked below
        json.dump({"plan_sha256": sha, "written_utc": ts, "changes": plan["changes"]}, fh, default=str)
    # "applying" carries the time the write started, "applied" the time the
    # commit returned, so the pair also shows how long the write took
    at = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    n = _write(conn, plan["changes"], "after")
    # log BEFORE the commit ("applying"), so a crash between commit and log can
    # never leave a written change unlogged; a short "applied" line confirms it
    lines = list(change_log_lines(plan["changes"], fix, at, approved_by))
    _append_block(clp, change_log_header(fix, sha, os.path.basename(bp), lines, "applying", at, approved_by), lines)
    conn.commit()
    done = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    _append_block(clp, change_log_header(fix, sha, os.path.basename(bp), lines, "applied", done, approved_by), [])
    log(f"applied {n} row updates from plan {sha[:12]}; backup {bp} (sha256 {sha256_file(bp)}); change log {clp}")
    log("undo (needs its own typed approval): python scripts/wallst_fix_2026_12_25.py --undo", bp,
        "--confirm-undo --approved-by <message id>")


def _only_fields(changes, fields):
    """Keep only ``fields`` of each change (partial undo); drop changes left empty."""
    out = []
    for c in changes:
        keep = [k for k in c["before"] if k in fields and _norm(c["before"][k]) != _norm(c["after"].get(k))]
        before = {k: c["before"][k] for k in keep}
        after = {k: c["after"].get(k) for k in keep}
        if before:     # a field the plan left unchanged is not a change to undo
            out.append(dict(c, before=before, after=after))
    return out


def undo(backup, really, approved_by=None, fields=None):
    with gzip.open(backup, "rt") as fh:
        b = json.load(fh)
    log(f"backup holds {len(b['changes'])} changes from plan {b['plan_sha256'][:12]}")
    if fields:
        unknown = set(fields) - set(COLUMNS)
        if unknown:
            sys.exit(f"--fields: unknown column(s) {sorted(unknown)}")
        b["changes"] = _only_fields(b["changes"], set(fields))
        log(f"partial undo of {sorted(fields)} only: {len(b['changes'])} rows")
    conn = connect(readonly=not really)
    if not really:
        cur = conn.cursor()
        ids = [c["id"] for c in b["changes"]]
        cols = sorted({k for c in b["changes"] for k in c["after"]})
        cur.execute(f"SELECT id, {', '.join(cols)} FROM predictions WHERE id = ANY(%s)", (ids,))
        now = {r[0]: dict(zip(cols, r[1:])) for r in cur.fetchall()}
        ok = sum(1 for c in b["changes"] if c["id"] in now and all(
            _norm(now[c["id"]].get(k)) == _norm(v) for k, v in c["after"].items()))
        log(f"dry run: {ok} of {len(ids)} rows hold the applied values and would be put back. Add --confirm-undo.")
        return
    if not approved_by:
        sys.exit("--undo --confirm-undo needs --approved-by <id of Nimrod's typed approval message>.")
    at = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    n = _write(conn, b["changes"], "before")
    # the undo is a change too: logged with old/new swapped, before the commit
    d = os.path.join(os.path.dirname(os.path.abspath(backup)), "change-log")
    os.makedirs(d, exist_ok=True)
    found = sorted(f for f in os.listdir(d) if f.endswith("_wallst-undo.jsonl"))
    clp = os.path.join(d, found[0] if found else f"{dt.date.today().isoformat()}_wallst-undo.jsonl")
    swapped = [dict(c, before=c["after"], after=c["before"]) for c in b["changes"]]
    who = approved_by
    lines = list(change_log_lines(swapped, "wallst-undo", at, who))
    for line in lines:
        line["reason"] = (f"Undo of plan {b['plan_sha256'][:12]}"
                          + (f" ({', '.join(sorted(fields))} only)" if fields else "") + ": " + line["reason"])
    name = os.path.basename(backup)
    _append_block(clp, change_log_header("wallst-undo", b["plan_sha256"], name, lines, "undoing", at, who), lines)
    conn.commit()
    done = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") + "Z"
    _append_block(clp, change_log_header("wallst-undo", b["plan_sha256"], name, lines, "undone", done, who), [])
    log(f"undone: {n} row updates put back; change log {clp}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="dry run: folder for the plan and reports")
    ap.add_argument("--apply", metavar="RUN_DIR", help="apply RUN_DIR/plan.json.gz")
    ap.add_argument("--confirm", help="sha256 of the plan file being applied")
    ap.add_argument("--plan", default="plan.json.gz",
                    help="plan file inside RUN_DIR (plan_stage_a.json.gz = everything but the copies)")
    ap.add_argument("--undo", metavar="BACKUP", help="put back the values in a backup file")
    ap.add_argument("--confirm-undo", action="store_true")
    ap.add_argument("--fields", help="with --undo: comma-separated columns to put back (e.g. entry_price); default all")
    ap.add_argument("--change-log", metavar="RUN_DIR", help="files only: write the pre-apply change log from RUN_DIR/--plan")
    ap.add_argument("--approved-by", help="with --apply or --undo --confirm-undo: id of Nimrod's typed approval message (goes into the change log)")
    a = ap.parse_args()
    if a.change_log:
        write_change_log(os.path.expanduser(a.change_log), a.plan)
    elif a.apply:
        apply(a.apply, a.confirm, a.plan, a.approved_by)
    elif a.undo:
        undo(a.undo, a.confirm_undo, a.approved_by,
             [f.strip() for f in a.fields.split(",") if f.strip()] if a.fields else None)
    elif a.out:
        dry_run(os.path.expanduser(a.out))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
