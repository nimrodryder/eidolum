"""Put price_bars stored at a later split's level back on the true price.

Until 27 Dec 2026 the nightly grouped job asked the feed for split-ADJUSTED
prices and caught up on missed days late. A day fetched after a later split
came back divided by that split, so some tickers hold a stretch at another
level from a "seam" on (SITM from 2026-08-18: true price / 3 until the 3:1
split of 2026-12-07). Shown returns, scores and the 13-week measure then read
the seam as a real move. The job itself is fixed on branch scale-true-price.

This script repairs the stored stretch, ticker by ticker, from Yahoo:

  * Yahoo's split-adjusted close times every split after the day gives the
    true (traded) price of that day, and Yahoo's split list gives the levels a
    late fetch can have produced: true price / (product of the splits between
    the day and the fetch).
  * Only bars ON OR AFTER the ticker's seam are looked at (seam_verdict.csv
    from mixed_scale_read_2026_12.py). A bar within 3% of the true price is
    left; a bar within 3% of true / k for such a product k is multiplied by k
    (open, high, low, close; volume and adj_close untouched); anything else is
    left and listed (bad feed values are another fix).
  * A ticker is repaired only when Yahoo is the same instrument (at least 80%
    of at least 5 bars in the 40 days before the seam within 3% of Yahoo's true
    price) and, after the repair, at least 90% of its bars from the seam on
    that Yahoo covers sit within 3% of the true price.
  * Each repaired bar's old row is copied to price_bars_excluded first (reason,
    plan sha): nothing is lost, the backup file holds them too.
  * True prices show the split itself as a jump on its day, and the readers
    take a split out only when the split table (fmp_splits) lists it. So for a
    repaired ticker every Yahoo split from the seam on that fmp_splits does not
    list (within 4 days, factor within 3%) is ADDED there (source
    'yahoo_fix_1227'; existing rows are never changed).

    plan   python3 scripts/price_bars_scale_fix_2026_12.py plan OUT --seams seam_verdict.csv \
               --calls calls.csv --yahoo-check yahoo_check.csv [--offline] [--files-only | --yahoo-only]
    apply  python3 scripts/price_bars_scale_fix_2026_12.py apply OUT <same inputs> --plan-sha SHA \
               --approved-by MSG_ID --max-bars N --max-tickers N [--apply]
    undo   python3 scripts/price_bars_scale_fix_2026_12.py undo BACKUP.json.gz --approved-by MSG_ID [--apply]

plan (read only) writes OUT/bars_plan.csv (one row per bar to repair; holds
prices, stays on the PC), OUT/missing_splits.csv (splits to add),
OUT/tickers.csv (per ticker: counts and decision, no prices), OUT/summary.txt
(counts only) and PLAN_SHA256 = sha256 of bars_plan.csv followed by
missing_splits.csv, which hold only what changes: bars the nightly job adds
later do not change it. Yahoo answers are cached as OUT/yahoo/TICKER.json
(the raw chart answer from 1990 on, the format of bad_bar_yahoo_check.py, so
yahoo_fix_2026_12.py can use the folder as --yahoo-dir).

apply re-plans in its own transaction and refuses when bars_plan.csv differs,
or the counts are above --max-bars / --max-tickers. It computes the shown
return of every call in --calls on a repaired ticker before the change, saves
a backup, copies the old rows to price_bars_excluded, updates, re-plans in the
transaction (must be 0 bars left), computes the shown returns again and
refuses when any call that agreed with Yahoo (--yahoo-check) no longer does.
Commits only with --apply.

The database address comes from the environment (railway run -s Postgres);
an internal Railway address is refused. Nothing printed holds it or a price.
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

TOL = 0.03
SAME_SHARE = 0.80
SAME_MIN = 5
AFTER_SHARE = 0.90
BEFORE_DAYS = 40
REASON = "scale fix 2026-12: stored at a later split's level (late adjusted fetch); price_bars row multiplied by the split factor"
UA = "Mozilla/5.0 (X11; Linux x86_64) price-check"
PLAN_COLS = ["ticker", "bar_date", "seam", "source", "old_close", "k", "new_close"]
SPLIT_COLS = ["ticker", "date", "numerator", "denominator", "factor"]
SPLIT_SOURCE = "yahoo_fix_1227"
LISTED_DAYS = 4
TICKER_COLS = ["ticker", "seam", "pair", "seam_ratio", "yahoo", "splits_after_seam", "pre_days", "pre_same",
               "post_days", "post_ok", "post_fix", "post_unknown", "post_no_yahoo", "too_small", "decision"]
CALL_NEED = {"id", "ticker"}
SEAM_NEED = {"ticker", "seam", "ratio", "pair"}


# ------------------------------------------------------------------ helpers
def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def plan_sha(out):
    h = hashlib.sha256()
    for name in ("bars_plan.csv", "missing_splits.csv"):
        h.update(open(os.path.join(out, name), "rb").read())
    return h.hexdigest()


def ratio_of(x):
    """(numerator, denominator) for a Yahoo factor: 3 -> (3, 1), 0.05 -> (1, 20)."""
    if x >= 1:
        return round(x, 6), 1.0
    return 1.0, round(1.0 / x, 6)


def read_csv(path, need):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or need - set(rows[0]):
        sys.exit(f"STOP: {path} is empty or lacks {sorted(need - set(rows[0]) if rows else need)}")
    return rows


def session(read_only):
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("STOP: no DATABASE_PUBLIC_URL / DATABASE_URL in the environment")
    if ".railway.internal" in url:
        sys.exit("STOP: this is Railway's internal address; run with the public one (service Postgres)")
    os.environ["DATABASE_URL"] = url
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    opts = "-c statement_timeout=60000"
    if read_only:
        opts = "-c default_transaction_read_only=on " + opts
    db = Session(create_engine(url, connect_args={"options": opts}))
    db.execute(text("SELECT 1"))
    if read_only and db.execute(text("SHOW transaction_read_only")).scalar() != "on":
        sys.exit("STOP: session is not read only")
    return db


def yahoo_symbol(tk):
    if "." in tk:
        base, suf = tk.rsplit(".", 1)
        if suf in ("A", "B", "C", "D", "E") and base.isalpha():
            return f"{base}-{suf}"
    return tk


def parse_chart(js):
    """(closes {date: split-adjusted close}, splits [(date, factor)]) or None."""
    res = ((js or {}).get("chart") or {}).get("result")
    if not res:
        return None
    r = res[0]
    ts = r.get("timestamp") or []
    closes = (((r.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    bars = {}
    for t, c in zip(ts, closes):
        if c:
            bars[datetime.fromtimestamp(t, tz=timezone.utc).date()] = float(c)
    splits = []
    for s in ((r.get("events") or {}).get("splits") or {}).values():
        if s.get("denominator") and s.get("numerator"):
            splits.append((datetime.fromtimestamp(s["date"], tz=timezone.utc).date(),
                           float(s["numerator"]) / float(s["denominator"])))
    return (bars, sorted(splits)) if bars else None


def yahoo(tk, ydir, offline, today):
    """Raw chart answer cached as ydir/TICKER.json (bad_bar_yahoo_check format)."""
    p = os.path.join(ydir, f"{tk.replace('/', '_')}.json")
    if os.path.exists(p):
        return parse_chart(json.load(open(p))), "cache"
    if offline:
        return None, "offline, not cached"
    p1 = int(datetime(1990, 1, 1, tzinfo=timezone.utc).timestamp())
    p2 = int(datetime.combine(today + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(yahoo_symbol(tk))}"
           f"?period1={p1}&period2={p2}&interval=1d&events=split&includeAdjustedClose=false")
    js = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                js = json.loads(resp.read().decode())
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                js = {"chart": {"result": None, "error": {"code": "404"}}}
                break
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            return None, f"http {e.code}"
        except (urllib.error.URLError, TimeoutError):
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
                continue
            return None, "network error"
    time.sleep(0.35)
    os.makedirs(ydir, exist_ok=True)
    json.dump(js, open(p, "w"))
    return parse_chart(js), "fetched"


def true_price(ys, d):
    """Yahoo's traded price on day d (adjusted close times every split after d), or None."""
    bars, splits = ys
    c = bars.get(d)
    if c is None:
        return None
    f = 1.0
    for sd, x in splits:
        if sd > d:
            f *= x
    return c * f


def levels(ys, d):
    """The factors k a late fetch can have divided day d's true price by:
    products of the splits after d, in order (first split, first two, ...)."""
    out, f = [], 1.0
    for sd, x in ys[1]:
        if sd > d:
            f *= x
            out.append(f)
    return out


def classify(close, tp, ks):
    """('ok', 1) | ('fix', k) | ('unknown', None) for one stored close."""
    if not tp or tp <= 0 or not close or close <= 0:
        return "unknown", None
    r = close / tp
    if abs(r - 1) <= TOL:
        return "ok", 1.0
    for k in ks:
        if abs(r * k - 1) <= TOL:
            return "fix", k
    return "unknown", None


def plan_ticker(tk, seam, bars, ys):
    """bars: [(bar_date, close, source)] sorted. Returns (fix rows, counts, decision)."""
    c = Counter()
    fixes = []
    for d, close, src in bars:
        tp = true_price(ys, d)
        if d < seam:
            if d >= seam - timedelta(days=BEFORE_DAYS) and tp:
                c["pre_days"] += 1
                c["pre_same"] += classify(close, tp, [])[0] == "ok"
            continue
        if tp is None:
            c["post_no_yahoo"] += 1
            continue
        c["post_days"] += 1
        kind, k = classify(close, tp, levels(ys, d))
        if kind == "fix":
            new = round(close * k, 4)
            if new <= 0 or abs(new / (close * k) - 1) > 0.01:
                c["too_small"] += 1
                c["post_unknown"] += 1
                continue
            fixes.append({"ticker": tk, "bar_date": d.isoformat(), "seam": seam.isoformat(), "source": src,
                          "old_close": f"{close:.4f}", "k": f"{k:.6g}", "new_close": f"{new:.4f}"})
        c[f"post_{kind}"] += 1
    if c["pre_days"] < SAME_MIN or c["pre_same"] < SAME_SHARE * c["pre_days"]:
        return [], c, "left: Yahoo does not match the bars before the seam (other instrument or level)"
    if not fixes:
        return [], c, "left: nothing at a later split's level"
    if c["post_days"] and (c["post_ok"] + c["post_fix"]) < AFTER_SHARE * c["post_days"]:
        return [], c, "left: under 90% of the bars from the seam on fit Yahoo after the repair"
    return fixes, c, "repair"


# ------------------------------------------------------------------ planning
def load_inputs(a):
    seams = read_csv(a.seams, SEAM_NEED)
    calls = read_csv(a.calls, CALL_NEED)
    ych = read_csv(a.yahoo_check, {"id", "yahoo_return"})
    first = {}
    meta = {}
    for s in seams:
        tk, d = s["ticker"].upper(), date.fromisoformat(s["seam"][:10])
        if tk not in first or d < first[tk]:
            first[tk] = d
            meta[tk] = s
    yret = {int(r["id"]): (float(r["yahoo_return"]) if r["yahoo_return"] not in ("", "None") else None)
            for r in ych}
    # calls whose stored entry is at another level than Yahoo's call-date price
    # change with the bars whatever happens; the call fix that follows sets them
    yret["entry_off"] = {int(r["id"]) for r in ych if (r.get("entry_off") or "").strip()}
    print(f"inputs: seams {len(seams)} on {len(first)} tickers (sha256 {sha256(a.seams)[:16]}); "
          f"calls {len(calls)} (sha256 {sha256(a.calls)[:16]}); yahoo-check {len(ych)} "
          f"(sha256 {sha256(a.yahoo_check)[:16]})", flush=True)
    return first, meta, calls, yret


def read_bars(db, tickers, first):
    from sqlalchemy import text
    out = {t: [] for t in tickers}
    lo = min(first.values()) - timedelta(days=BEFORE_DAYS)
    for i in range(0, len(tickers), 100):
        part = tickers[i:i + 100]
        # ticker = ANY uses the primary key (an UPPER() here would scan the table)
        rows = db.execute(text("SELECT ticker, bar_date, close, source FROM price_bars "
                               "WHERE ticker = ANY(:t) AND bar_date >= :lo ORDER BY 1, 2"),
                          {"t": part, "lo": lo}).fetchall()
        for tk, d, c, src in rows:
            if tk in first and d >= first[tk] - timedelta(days=BEFORE_DAYS):
                out[tk].append((d, float(c), src))
    return out


def read_listed(db, tickers):
    from sqlalchemy import text
    out = {t: [] for t in tickers}
    if not tickers:
        return out
    for tk, d, num, den in db.execute(text(
            "SELECT UPPER(symbol), date, numerator, denominator FROM fmp_splits WHERE UPPER(symbol) = ANY(:t)"),
            {"t": tickers}).fetchall():
        if num and den and float(num) > 0 and float(den) > 0:
            out[tk].append((d, float(num) / float(den)))
    return out


def missing_splits(tk, seam, ys, listed, today):
    rows = []
    for sd, x in ys[1]:
        if sd < seam or sd > today:
            continue
        if any(abs((ld - sd).days) <= LISTED_DAYS and abs(lf / x - 1) <= TOL for ld, lf in listed):
            continue
        n, dn = ratio_of(x)
        rows.append({"ticker": tk, "date": sd.isoformat(), "numerator": f"{n:g}", "denominator": f"{dn:g}",
                     "factor": f"{x:.6g}"})
    return rows


def build_plan(db, a, first, meta, ycache):
    today = date.fromisoformat(a.today) if a.today else datetime.now(timezone.utc).date()
    tickers = sorted(first)
    bars = read_bars(db, tickers, first)
    plan, trows, stats = [], [], Counter()
    for tk in tickers:
        if tk not in ycache:
            ycache[tk] = yahoo(tk, os.path.join(a.out, "yahoo"), a.offline, today)
        ys, how = ycache[tk]
        stats[f"yahoo {how}"] += 1
        s = meta[tk]
        row = {"ticker": tk, "seam": first[tk].isoformat(), "pair": s["pair"], "seam_ratio": s["ratio"],
               "yahoo": "yes" if ys else f"no ({how})"}
        if not ys:
            row["decision"] = "left: no Yahoo data"
        else:
            fx, c, dec = plan_ticker(tk, first[tk], bars[tk], ys)
            row.update({k: c.get(k, 0) for k in TICKER_COLS if k.startswith(("pre_", "post_")) or k == "too_small"})
            row["splits_after_seam"] = " ".join(f"{d}:{x:g}" for d, x in ys[1] if d >= first[tk])
            row["decision"] = dec
            plan.extend(fx)
        stats[row["decision"]] += 1
        trows.append(row)
    plan.sort(key=lambda r: (r["ticker"], r["bar_date"]))
    fixed = sorted({r["ticker"] for r in plan})
    listed = read_listed(db, fixed)
    splits = []
    for tk in fixed:
        splits.extend(missing_splits(tk, first[tk], ycache[tk][0], listed[tk], today))
    return plan, trows, stats, splits


def write_plan(out, plan, trows, splits):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "bars_plan.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=PLAN_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(plan)
    with open(os.path.join(out, "missing_splits.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SPLIT_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(splits)
    with open(os.path.join(out, "tickers.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=TICKER_COLS, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for r in trows:
            w.writerow({k: r.get(k, "") for k in TICKER_COLS})
    return plan_sha(out)


def summary_lines(plan, trows, stats, splits):
    fixed = sorted({r["ticker"] for r in plan})
    ks = Counter(r["k"] for r in plan)
    lines = [f"  tickers {len(trows)}: {dict(Counter(r['decision'] for r in trows))}",
             f"  bars to repair {len(plan)} on {len(fixed)} tickers; factors {dict(ks.most_common(8))}",
             f"  yahoo {dict((k, v) for k, v in stats.items() if k.startswith('yahoo'))}",
             f"  repaired tickers: {' '.join(fixed)}",
             f"  splits to add to fmp_splits {len(splits)}: "
             f"{' '.join(s['ticker'] + ' ' + s['date'] + ' ' + s['factor'] for s in splits)}"]
    return lines


def cmd_plan(a):
    first, meta, calls, yret = load_inputs(a)
    if a.files_only:
        print("files-only: inputs ok, no database")
        return
    if a.yahoo_only:
        today = date.fromisoformat(a.today) if a.today else datetime.now(timezone.utc).date()
        got = Counter()
        for tk in sorted(first):
            ys, how = yahoo(tk, os.path.join(a.out, "yahoo"), a.offline, today)
            got[f"{how}, {'data' if ys else 'no data'}"] += 1
        print(f"yahoo-only (no database): {len(first)} tickers {dict(got)}; cache {os.path.join(a.out, 'yahoo')}")
        return
    db = session(read_only=True)
    plan, trows, stats, splits = build_plan(db, a, first, meta, {})
    db.rollback()
    sha = write_plan(a.out, plan, trows, splits)
    lines = [f"price_bars_scale_fix plan {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} (read only)"]
    lines += summary_lines(plan, trows, stats, splits)
    lines.append(f"  PLAN_SHA256 {sha}")
    txt = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "summary.txt"), "w").write(txt)
    print(txt)


# ------------------------------------------------------------------ apply
def shown(db, calls_db):
    from services import return_display as rd
    rd._JUMP_CACHE.clear()
    return rd.verified_true_returns_batch(db, calls_db)


def agrees(v, y):
    return v is not None and y is not None and abs(v - y) <= max(3.0, 0.1 * abs(y))


def cmd_apply(a):
    from sqlalchemy import text
    first, meta, calls, yret = load_inputs(a)
    want = a.plan_sha.strip().lower()
    disk = plan_sha(a.out)
    if disk != want:
        sys.exit(f"STOP: the plan files on disk have sha {disk}, not {want}")
    db = session(read_only=False)
    plan, trows, stats, splits = build_plan(db, a, first, meta, {})
    tmp = os.path.join(a.out, "replan")
    got = write_plan(tmp, plan, trows, splits)
    if got != want:
        db.rollback()
        sys.exit(f"STOP: the bars to repair differ from the plan (now {got}); nothing written")
    fixed = sorted({r["ticker"] for r in plan})
    if len(plan) > a.max_bars or len(fixed) > a.max_tickers:
        db.rollback()
        sys.exit(f"STOP: {len(plan)} bars on {len(fixed)} tickers, above --max-bars {a.max_bars} "
                 f"/ --max-tickers {a.max_tickers}; nothing written")
    ids = [int(c["id"]) for c in calls if c["ticker"].upper() in set(fixed)]
    rows = db.execute(text(
        "SELECT id, UPPER(ticker), direction, entry_price, prediction_date, evaluation_date, window_days, outcome "
        "FROM predictions WHERE id = ANY(:i)"), {"i": ids}).fetchall() if ids else []
    items = [tuple(r) for r in rows]
    before = shown(db, items)
    keys = [(r["ticker"], r["bar_date"]) for r in plan]
    old = [dict(m) for m in db.execute(text(
        "SELECT ticker, bar_date, open, high, low, close, volume, adj_close, source, fetched_at FROM price_bars "
        "WHERE (ticker, bar_date) IN (SELECT * FROM unnest(CAST(:t AS text[]), CAST(:d AS date[])))"),
        {"t": [k[0] for k in keys], "d": [k[1] for k in keys]}).mappings().fetchall()]
    if len(old) != len(plan):
        db.rollback()
        sys.exit(f"STOP: found {len(old)} of {len(plan)} planned bars; nothing written")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(a.out, f"backup_{stamp}.json.gz")
    with gzip.open(backup, "wt") as f:
        json.dump({"plan_sha": want, "approved_by": a.approved_by, "started": stamp,
                   "splits_added": splits, "rows": [{k: (v.isoformat() if isinstance(v, (date, datetime)) else
                                 (float(v) if v is not None and not isinstance(v, (int, str)) else v))
                             for k, v in r.items()} for r in old]}, f)
    print(f"backup {backup} sha256 {sha256(backup)} ({len(old)} bars)", flush=True)
    db.execute(text(
        "INSERT INTO price_bars_excluded (ticker, bar_date, open, high, low, close, volume, adj_close, source, "
        "fetched_at, reason, plan_sha) SELECT ticker, bar_date, open, high, low, close, volume, adj_close, source, "
        "fetched_at, :why, :sha FROM price_bars "
        "WHERE (ticker, bar_date) IN (SELECT * FROM unnest(CAST(:t AS text[]), CAST(:d AS date[])))"),
        {"why": REASON, "sha": want, "t": [k[0] for k in keys], "d": [k[1] for k in keys]})
    n_up = db.execute(text(
        "UPDATE price_bars p SET open = ROUND(p.open * v.k, 4), high = ROUND(p.high * v.k, 4), "
        "low = ROUND(p.low * v.k, 4), close = v.c "
        "FROM unnest(CAST(:t AS text[]), CAST(:d AS date[]), CAST(:k AS numeric[]), CAST(:c AS numeric[])) "
        "AS v(t, d, k, c) WHERE p.ticker = v.t AND p.bar_date = v.d"),
        {"t": [r["ticker"] for r in plan], "d": [r["bar_date"] for r in plan],
         "k": [float(r["k"]) for r in plan], "c": [float(r["new_close"]) for r in plan]}).rowcount
    if n_up != len(plan):
        db.rollback()
        sys.exit(f"STOP: updated {n_up} of {len(plan)} bars; rolled back, nothing written")
    for s_ in splits:
        db.execute(text("INSERT INTO fmp_splits (symbol, date, numerator, denominator, source) "
                        "VALUES (:t, :d, :n, :dn, :src) ON CONFLICT DO NOTHING"),
                   {"t": s_["ticker"], "d": s_["date"], "n": float(s_["numerator"]),
                    "dn": float(s_["denominator"]), "src": SPLIT_SOURCE})
    left, _, _, _ = build_plan(db, a, first, meta, {})
    now_listed = read_listed(db, sorted({s_["ticker"] for s_ in splits}))
    left_splits = [s_ for s_ in splits if not any(
        abs((ld - date.fromisoformat(s_["date"])).days) <= LISTED_DAYS and abs(lf / float(s_["factor"]) - 1) <= TOL
        for ld, lf in now_listed[s_["ticker"]])]
    after = shown(db, items)
    worse, better, same_ok, cmp_rows, off = [], 0, 0, [], []
    for r in items:
        pid = r[0]
        y = yret.get(pid)
        b, af = before.get(pid), after.get(pid)
        if pid in yret["entry_off"]:
            off.append(pid)
        elif agrees(b, y) and not agrees(af, y):
            worse.append(pid)
        elif not agrees(b, y) and agrees(af, y):
            better += 1
        elif agrees(af, y):
            same_ok += 1
        cmp_rows.append({"id": pid, "ticker": r[1], "shown_before": b, "shown_after": af, "yahoo": y})
    with open(os.path.join(a.out, "calls_before_after.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "ticker", "shown_before", "shown_after", "yahoo"],
                           lineterminator="\n")
        w.writeheader()
        w.writerows(cmp_rows)
    print(f"repaired {len(plan)} bars on {len(fixed)} tickers, added {len(splits)} splits; after-check in the "
          f"transaction: {len(left)} bars and {len(left_splits)} splits left; "
          f"calls on repaired tickers {len(items)}: shown now agrees with Yahoo {better} more, still agrees "
          f"{same_ok}, no longer agrees {len(worse)} {worse[:10]}; stored entry at another level (left to the "
          f"call fix) {len(off)} {off[:10]}", flush=True)
    if left or left_splits or worse:
        db.rollback()
        sys.exit("STOP: after-check not empty or a call got worse; rolled back, nothing written")
    from services.price_bars_holes import refuse_holes
    from services.price_data_epoch import bump
    refuse_holes(db, keys)  # rows are updated in place, so no day is left empty; the guard checks it
    if not a.apply:
        db.rollback()
        print("dry run (no --apply): rolled back")
        return
    bump(db, f"price_bars_scale_fix_2026_12 apply {want[:12]}")
    db.commit()
    print(f"COMMITTED {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} plan {want} approved_by {a.approved_by}")


def cmd_undo(a):
    from sqlalchemy import text
    data = json.load(gzip.open(a.backup, "rt"))
    rows = data["rows"]
    if not rows:
        sys.exit("STOP: backup holds no rows")
    db = session(read_only=False)
    db.execute(text(
        "UPDATE price_bars p SET open = v.o, high = v.h, low = v.l, close = v.c "
        "FROM unnest(CAST(:t AS text[]), CAST(:d AS date[]), CAST(:o AS numeric[]), CAST(:h AS numeric[]), "
        "CAST(:l AS numeric[]), CAST(:c AS numeric[])) AS v(t, d, o, h, l, c) "
        "WHERE p.ticker = v.t AND p.bar_date = v.d"),
        {"t": [r["ticker"] for r in rows], "d": [r["bar_date"] for r in rows], "o": [r["open"] for r in rows],
         "h": [r["high"] for r in rows], "l": [r["low"] for r in rows], "c": [r["close"] for r in rows]})
    for s_ in data.get("splits_added") or []:
        db.execute(text("DELETE FROM fmp_splits WHERE symbol = :t AND date = :d AND source = :src"),
                   {"t": s_["ticker"], "d": s_["date"], "src": SPLIT_SOURCE})
    back = db.execute(text(
        "SELECT ticker, bar_date, close FROM price_bars "
        "WHERE (ticker, bar_date) IN (SELECT * FROM unnest(CAST(:t AS text[]), CAST(:d AS date[])))"),
        {"t": [r["ticker"] for r in rows], "d": [r["bar_date"] for r in rows]}).fetchall()
    got = {(t, d.isoformat()): float(c) for t, d, c in back}
    same = all(abs(got.get((r["ticker"], r["bar_date"]), -1) - float(r["close"])) < 1e-9 for r in rows)
    print(f"restored {len(rows)} bars; identical to the backup: {same} "
          f"(rows copied to price_bars_excluded stay there as the record)")
    if not same:
        db.rollback()
        sys.exit("STOP: restored bars differ from the backup; rolled back")
    if not a.apply:
        db.rollback()
        print("dry run (no --apply): rolled back")
        return
    from services.price_data_epoch import bump
    bump(db, "price_bars_scale_fix_2026_12 undo")
    db.commit()
    print(f"UNDONE {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} approved_by {a.approved_by}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "apply"):
        p = sub.add_parser(name)
        p.add_argument("out")
        p.add_argument("--seams", required=True)
        p.add_argument("--calls", required=True)
        p.add_argument("--yahoo-check", required=True)
        p.add_argument("--offline", action="store_true")
        p.add_argument("--today")
        if name == "plan":
            p.add_argument("--files-only", action="store_true")
            p.add_argument("--yahoo-only", action="store_true", help="fill OUT/yahoo, no database")
        else:
            p.add_argument("--plan-sha", required=True)
            p.add_argument("--approved-by", required=True)
            p.add_argument("--max-bars", type=int, required=True)
            p.add_argument("--max-tickers", type=int, required=True)
            p.add_argument("--apply", action="store_true")
    u = sub.add_parser("undo")
    u.add_argument("backup")
    u.add_argument("--approved-by", required=True)
    u.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    {"plan": cmd_plan, "apply": cmd_apply, "undo": cmd_undo}[a.cmd](a)


if __name__ == "__main__":
    main()
