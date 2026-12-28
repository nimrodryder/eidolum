"""READ ONLY. Split rule v6 (services/return_display) against Yahoo, before merge.

v6 run (12-28, after XAIR 135983): the bar judges v6 against v4 (live); the
column "v52_shown" shows v5.2 beside it, and "v6 changes" lists every call
where v6 differs from v5.2. Description of the v5.2 run follows.

v5.2 run (after v5r1, 12-27): v5.2 = v5 plus the ratio guard (only plain
split ratios are taken out; spin-offs such as VRNT 1.963 / VGR 1.41 go to
v4; ratios under 1.2 such as 21:20 stock dividends are skipped). Each call is
computed three ways: v4, v5 (guard off, as read in v5r1) and v5.2. The bar
judges v5.2 against v4; v5 is shown beside it only to list what the guard
changes. Bar check (4) is a REPORT, not pass/fail: changed calls Yahoo cannot
decide where v5.2 moves the shown return away from the stored return (the
verdict's own number); each is explained by hand before any merge ask.
The split table's ratios are counted by class (small / plain / other) and
every 'other' row is written to OUT/ratios_other.csv (PC only).

    python3 scripts/split_v5_check_readonly.py OUT --regress regress_ids.txt \
        --yahoo-dir YDIR [--files-only] [--check-connection] [--no-yahoo] [--deadline-min 25]

Every visible scored directional call whose window holds a date the split
table (fmp_splits) lists, plus every id in --regress (earlier failures and
the rgy1 rows): its shown return under rule v4 (today) and v5, computed in
this fresh process (jump cache empty). For each call that changes, and each
regress id: Yahoo's return over the call's own days at the call date's price
level (chart cached in YDIR as TICKER.json; fetched once if missing).

THE BAR (written to OUT/bar.txt before any Yahoo answer is read):
  PASS only if
   (1) no changed call that agreed with Yahoo under v4 disagrees under v5;
   (2) of changed calls Yahoo decides, v5 disagrees with Yahoo on at most 2%
       (at most 1 call when fewer than 50 are decided);
   (3) no regress id that agreed with Yahoo under v4 disagrees under v5.
  agree = |shown - Yahoo| <= max(3, 10% of |Yahoo|); a dash and a number
  never agree; Yahoo undecided (no chart, no bar within 10 days) is not counted.

Part 2, missing days (SITM 149729: its 11-20 'live' bar was moved aside on
26 Dec and no real bar replaced it, so the page exits on 11-19, +51% where
the stored verdict and Yahoo use 11-20, +35%): weekday trading-day bars in
price_bars_excluded with no row left in price_bars ("holes"), and every
visible scored call whose entry or exit day is a hole or sits within 3 days
of one with no stored bar in between. Written to holes.csv / holes_calls.csv.

Files in OUT: bar.txt, calls.csv (changed + regress rows: ids, dates, returns,
listed splits and big moves in the window with their ratios; no prices),
summary.txt. One read-only session, 60 s per statement.
"""
import argparse
import csv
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

SCORED = ("hit", "near", "miss", "correct", "incorrect")
CHUNK = 2000
UA = "Mozilla/5.0 (X11; Linux x86_64) price-check"
BAR = """THE BAR for rule v5 (set before the Yahoo answers are read):
PASS only if
 (1) no changed call that agreed with Yahoo under v4 disagrees under v5;
 (2) of changed calls Yahoo decides, v5 disagrees on at most 2% (at most 1 when fewer than 50 are decided);
 (3) no regress id that agreed with Yahoo under v4 disagrees under v5.
agree = |shown - Yahoo| <= max(3, 10% of |Yahoo|); dash vs number = disagree; Yahoo undecided is not counted.
(v6 run, 12-28) "v5" in (1)-(3) means v6 (v5.2 + other real moves no longer block a confirmed listed split, only when
that brings the shown value to the stored return), the rule to be merged; v5.2 is shown beside it. Check (4), REPORT only, each row explained by hand
before a merge ask: changed calls Yahoo cannot decide where v5.2 is further from the stored return than v4
(|v5.2 - stored| > max(3, 10% of |stored|) while |v4 - stored| is within it).
"""


def session():
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("no DATABASE_PUBLIC_URL / DATABASE_URL in the environment")
    if ".railway.internal" in url:
        sys.exit("this is Railway's internal address; run with the public one (service Postgres)")
    os.environ["DATABASE_URL"] = url
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    try:
        eng = create_engine(url, connect_args={
            "options": "-c default_transaction_read_only=on -c statement_timeout=60000"})
        db = Session(eng)
        db.execute(text("SELECT 1"))
        ro = db.execute(text("SHOW transaction_read_only")).scalar()
    except Exception as e:  # never print the message: it can hold the host
        sys.exit(f"STOP: could not open the read-only session ({type(e).__name__})")
    if ro != "on":
        sys.exit("STOP: session is not read only")
    return db


def read_ids(path):
    ids = []
    with open(path) as f:
        for line in f:
            s = line.split("#")[0].strip()
            if s:
                if not s.isdigit():
                    sys.exit(f"STOP: {path}: not an id: {s!r}")
                ids.append(int(s))
    if not ids:
        sys.exit(f"STOP: {path} holds no ids")
    return sorted(set(ids))


# ---------------------------------------------------------------- Yahoo

def parse_chart(js):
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


def yahoo_symbol(tk):
    return tk.replace(".", "-") if "." in tk and len(tk.rsplit(".", 1)[1]) == 1 else tk


def yahoo(tk, ydir, offline):
    p = os.path.join(ydir, f"{tk.replace('/', '_')}.json")
    if os.path.exists(p):
        with open(p) as f:
            return parse_chart(json.load(f)), "cache"
    if offline:
        return None, "not cached"
    p1 = int(datetime(1990, 1, 1, tzinfo=timezone.utc).timestamp())
    p2 = int(time.time()) + 86400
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
    with open(p, "w") as f:
        json.dump(js, f)
    return parse_chart(js), "fetched"


def traded(ys, d):
    c = ys[0].get(d)
    if c is None:
        return None
    for sd, x in ys[1]:
        if sd > d:
            c *= x
    return c


def nearest_traded(ys, d, max_days=10):
    for k in range(0, max_days + 1):
        for dd in (d - timedelta(days=k), d + timedelta(days=k)):
            if dd in ys[0]:
                return dd, traded(ys, dd)
    return None


def yahoo_return(ys, direction, d0, d1):
    a0, a1 = nearest_traded(ys, d0), nearest_traded(ys, d1)
    if not (a0 and a1 and a0[1] and a1[1]):
        return None
    k = 1.0
    for sd, x in ys[1]:
        if d0 < sd <= a1[0]:
            k *= x
    raw = (a1[1] * k - a0[1]) / a0[1] * 100.0
    return round(max(-100.0, -raw if (direction or "").lower() == "bearish" else raw), 2)


def agree(v, y):
    if y is None:
        return None
    if v is None:
        return False
    return abs(v - y) <= max(3.0, 0.1 * abs(y))


# ---------------------------------------------------------------- part 2

def holes_part(db, out_dir, visible_where_sql, deadline):
    """Trading-day bars moved aside with nothing left in price_bars, and the
    visible scored calls that take their entry or exit near one."""
    from sqlalchemy import text
    from services.price_bars_check import is_trading_day
    t0 = time.time()
    rows = db.execute(text("""
        SELECT e.ticker, e.bar_date, MIN(e.source), MIN(e.reason)
          FROM price_bars_excluded e
         WHERE EXTRACT(ISODOW FROM e.bar_date) BETWEEN 1 AND 5
           AND NOT EXISTS (SELECT 1 FROM price_bars b WHERE b.ticker = e.ticker AND b.bar_date = e.bar_date)
         GROUP BY e.ticker, e.bar_date""")).fetchall()
    db.rollback()
    holes = {}
    for tk, d, src, why in rows:
        d = as_d(d)
        if is_trading_day(d):
            holes.setdefault(tk, {})[d] = (src, (why or "")[:60])
    n = sum(len(v) for v in holes.values())
    with open(os.path.join(out_dir, "holes.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["ticker", "bar_date", "source", "reason"])
        for tk in sorted(holes):
            for d in sorted(holes[tk]):
                w.writerow([tk, d, *holes[tk][d]])
    L = [f"PART 2 missing days: {n} trading-day bars moved aside with no row left, on {len(holes)} tickers "
         f"({time.time() - t0:.0f}s); by source {dict(Counter(v[0] for h in holes.values() for v in h.values()))}"]
    if not holes or time.time() > deadline:
        if holes:
            L.append("  calls near them: not counted (deadline)")
        return L
    names = sorted(holes)
    calls = []
    for i in range(0, len(names), 500):
        calls += db.execute(text(f"""
            SELECT p.id, p.ticker, p.prediction_date, p.evaluation_date, p.window_days, p.outcome
              FROM predictions p
             WHERE p.outcome = ANY(:o) AND p.ticker = ANY(:t) AND {visible_where_sql('p', True)}"""),
            {"o": list(SCORED), "t": names[i:i + 500]}).fetchall()
        db.rollback()
    hit = []
    for pid, tk, pd, ed, wd, oc in calls:
        d0 = as_d(pd)
        d1 = as_d(ed) if ed else d0 + timedelta(days=wd or 90)
        for side, d in (("entry", d0), ("exit", d1)):
            near = [h for h in holes.get(tk, {}) if abs((h - d).days) <= 3
                    and all(not is_trading_day(x) or x in holes[tk] or x == h
                            for x in (min(h, d) + timedelta(days=k) for k in range(abs((h - d).days) + 1)))]
            if near:
                hit.append((pid, tk, oc, side, d, min(near, key=lambda h: abs((h - d).days))))
    with open(os.path.join(out_dir, "holes_calls.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "ticker", "outcome", "side", "call_day", "hole_day"])
        w.writerows(hit)
    L.append(f"  visible scored calls with entry or exit at a missing day: {len({h[0] for h in hit})} "
             f"(entry {sum(1 for h in hit if h[3] == 'entry')}, exit {sum(1 for h in hit if h[3] == 'exit')}) "
             f"on {len({h[1] for h in hit})} tickers; first 40:")
    L += [f"    {h[0]} {h[1]} {h[2]} {h[3]} {h[4]} hole {h[5]}" for h in hit[:40]]
    return L


def detail_part(db, out_dir, ids, ys, ydir, offline):
    """Stored fields of named suspect ids (AGIG 639074/5, BDRBF 455364 ...) to
    OUT/detail.csv (PC only: it holds the stored entry and target), and one
    summary line per id with ratios only: target/entry and Yahoo's close at
    the call date's scale / stored entry (about 1 = same instrument and scale)."""
    from sqlalchemy import text
    rows = db.execute(text("""
        SELECT id, ticker, direction, outcome, entry_price, target_price, prediction_date, evaluation_date,
               window_days, actual_return FROM predictions WHERE id = ANY(:i) ORDER BY id"""),
        {"i": list(ids)}).fetchall()
    db.rollback()
    with open(os.path.join(out_dir, "detail.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "ticker", "direction", "outcome", "entry_price", "target_price", "prediction_date",
                    "evaluation_date", "window_days", "actual_return"])
        w.writerows(rows)
    L = [f"DETAIL {len(rows)} of {len(ids)} named ids (id ticker direction outcome | target/entry | "
         f"Yahoo at call date / entry | Yahoo return | stored return):"]
    for pid, tk, di, oc, en, tg, pd, ed, wd, ar in rows:
        y = ys.get((tk or "").upper())
        if y is None and tk:
            y, _st = yahoo((tk or "").upper(), ydir, offline)
        d0 = as_d(pd)
        d1 = as_d(ed) if ed else d0 + timedelta(days=wd or 90)
        at = nearest_traded(y, d0) if y else None
        r_te = round(float(tg) / float(en), 3) if en and tg else None
        r_ye = round(at[1] / float(en), 3) if (at and at[1] and en) else None
        yr = yahoo_return(y, di, d0, d1) if y else None
        L.append(f"  {pid} {tk} {di} {oc} | {r_te} | {r_ye} | {yr} | {ar}")
    return L


# ---------------------------------------------------------------- main

def as_d(x):
    return x.date() if isinstance(x, datetime) else x


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--regress", required=True)
    ap.add_argument("--yahoo-dir", required=True)
    ap.add_argument("--files-only", action="store_true")
    ap.add_argument("--check-connection", action="store_true")
    ap.add_argument("--no-yahoo", action="store_true", help="cached charts only, no network")
    ap.add_argument("--deadline-min", type=float, default=25.0)
    ap.add_argument("--detail-ids", default="", help="file of ids: write their stored fields to OUT/detail.csv (PC only)")
    a = ap.parse_args(argv)
    t_start = time.time()
    deadline = t_start + a.deadline_min * 60
    regress = read_ids(a.regress)
    rg_set = set(regress)
    os.makedirs(a.yahoo_dir, exist_ok=True)
    cached = sum(1 for f in os.listdir(a.yahoo_dir) if f.endswith(".json"))
    print(f"inputs: regress ids {len(regress)}; Yahoo charts cached {cached}", flush=True)
    if a.files_only:
        print("files-only: inputs ok, no database")
        return 0
    db = session()
    if a.check_connection:
        print("connection ok, read only")
        return 0
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "bar.txt"), "w") as f:
        f.write(BAR)
    from sqlalchemy import text
    from services.prediction_visibility import visible_where_sql
    from services import return_display as rd

    t0 = time.time()
    split_days, ratio_cls, ratio_other = {}, Counter(), []
    for sym, d, nu, de in db.execute(text(
            "SELECT UPPER(symbol), date, numerator, denominator FROM fmp_splits WHERE date IS NOT NULL")).fetchall():
        split_days.setdefault(sym, []).append(as_d(d))
        f = (float(nu) / float(de)) if nu and de else 0.0
        k = rd._split_ratio_class(f)
        ratio_cls[k] += 1
        if k == "other":
            ratio_other.append((sym, as_d(d), nu, de, round(f, 6)))
    db.rollback()
    with open(os.path.join(a.out, "ratios_other.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["ticker", "date", "numerator", "denominator", "ratio"])
        w.writerows(sorted(ratio_other))
    names = sorted(split_days)
    print(f"split table: {sum(len(v) for v in split_days.values())} rows on {len(names)} tickers "
          f"({time.time() - t0:.0f}s)", flush=True)
    sel = f"""SELECT p.id, p.ticker, p.direction, p.entry_price, p.prediction_date, p.evaluation_date,
                     p.window_days, p.outcome, p.actual_return
                FROM predictions p
               WHERE p.outcome = ANY(:o) AND p.direction IN ('bullish', 'bearish')
                 AND {visible_where_sql('p', True)} AND """
    raw = []
    for i in range(0, len(names), 500):
        part = names[i:i + 500]
        part = sorted(set(part) | {n.lower() for n in part})
        raw += db.execute(text(sel + "p.ticker = ANY(:t)"), {"o": list(SCORED), "t": part}).fetchall()
        db.rollback()
    raw += db.execute(text(sel + "p.id = ANY(:rg)"), {"o": list(SCORED), "rg": regress}).fetchall()
    db.rollback()

    def in_window(r):
        d0 = as_d(r[4])
        d1 = as_d(r[5]) if r[5] else d0 + timedelta(days=r[6] or 90)
        return any(d0 < d <= d1 for d in split_days.get((r[1] or "").upper(), []))

    seen, rows = set(), []
    for r in raw:
        if r[0] not in seen and r[1] and (r[0] in rg_set or in_window(r)):
            seen.add(r[0])
            rows.append(r)
    found_rg = {r[0] for r in rows} & set(regress)
    print(f"candidates {len(rows)} on {len({r[1] for r in rows})} tickers ({time.time() - t0:.0f}s); "
          f"regress ids found visible+scored {len(found_rg)} of {len(regress)}", flush=True)

    items = [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8]) for r in rows]  # r[8] stored return (v6)
    old, new, raw5, partial = {}, {}, {}, False
    rd._JUMP_CACHE.clear()
    t0 = time.time()
    for i in range(0, len(items), CHUNK):
        if time.time() > deadline:
            partial = True
            break
        part = items[i:i + CHUNK]
        rd._V5 = False
        old.update(rd.verified_true_returns_batch(db, part))
        rd._V5 = True
        rd._V6 = False
        raw5.update(rd.verified_true_returns_batch(db, part))   # v5.2 (the rule before v6)
        rd._V6 = True
        new.update(rd.verified_true_returns_batch(db, part))    # v6, the rule to be merged
        db.rollback()
        print(f"  returns {min(i + CHUNK, len(items))}/{len(items)} ({time.time() - t0:.0f}s)", flush=True)
    rd._V5 = True
    meta = {r[0]: r for r in rows}

    def changed(pid):
        o, n = old.get(pid), new.get(pid)
        return (o is None) != (n is None) or (o is not None and abs(o - n) > 0.005)

    done = [pid for pid in meta if pid in old]
    ch = sorted(pid for pid in done if changed(pid))

    guard_diff = [pid for pid in done if (raw5.get(pid) is None) != (new.get(pid) is None)
                  or (raw5.get(pid) is not None and abs(raw5[pid] - new[pid]) > 0.005)]
    want = sorted(set(ch) | (found_rg & set(done)) | set(guard_diff))
    tks = sorted({meta[p][1].upper() for p in want})
    listed = rd._listed_splits(db, tks) if tks else {}
    jumps = rd._split_jumps(db, tks) if tks else {}
    moves = rd._other_moves_r(db, tks) if tks else {}
    db.rollback()
    print(f"changed {len(ch)} of {len(done)} computed; Yahoo rows {len(want)} on {len(tks)} tickers", flush=True)

    ys, ystat = {}, Counter()
    for tk in tks:
        if time.time() > deadline:
            partial = True
            break
        ys[tk], st = yahoo(tk, a.yahoo_dir, a.no_yahoo)
        ystat[st if ys[tk] else f"{st} (no data)"] += 1

    out = []
    for pid in want:
        _id, tk, di, en, pd, ed, wd, oc, ar = meta[pid]
        d0 = as_d(pd)
        d1 = as_d(ed) if ed else d0 + timedelta(days=wd or 90)
        y = ys.get(tk.upper())
        yr = yahoo_return(y, di, d0, d1) if y else None
        o, n = old.get(pid), new.get(pid)
        inside = lambda lst: [(d, r) for d, r in lst if d and d0 < d <= d1]  # noqa: E731
        out.append({
            "id": pid, "ticker": tk, "direction": di, "outcome": oc, "prediction_date": d0, "evaluation_date": d1,
            "stored_return": None if ar is None else round(float(ar), 2), "v4_shown": o, "v5_shown": n,
            "v52_shown": raw5.get(pid),
            "yahoo": yr, "v4_agrees": agree(o, yr), "v5_agrees": agree(n, yr), "changed": pid in set(ch),
            "regress": pid in found_rg,
            "listed_in_window": " ".join(f"{d}:{round(f, 4)}" for d, f in inside(listed.get(tk.upper(), []))),
            "split_sized_jumps": " ".join(f"{d}:x{round(r, 4)}" for d, r in inside(jumps.get(tk.upper(), []))),
            "other_big_moves": " ".join(f"{d}:x{round(r, 4)}" for d, r in inside(moves.get(tk.upper(), []))),
        })
    with open(os.path.join(a.out, "calls.csv"), "w", newline="") as f:
        cols = list(out[0].keys()) if out else ["id"]
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(out)

    chg = [r for r in out if r["changed"]]
    dec = [r for r in chg if r["yahoo"] is not None]
    worse = [r for r in chg if r["v4_agrees"] is True and r["v5_agrees"] is False]
    bad = [r for r in dec if r["v5_agrees"] is False]
    rg_worse = [r for r in out if r["regress"] and r["v4_agrees"] is True and r["v5_agrees"] is False]
    lim = 1 if len(dec) < 50 else 0.02 * len(dec)
    away = [r for r in chg if r["yahoo"] is None and agree(r["v4_shown"], r["stored_return"]) is True
            and agree(r["v5_shown"], r["stored_return"]) is False]
    in_cand = {(r[1] or "").upper() for r in rows}
    other_in = [o for o in ratio_other if o[0] in in_cand]
    verdict = "PASS" if (not worse and len(bad) <= lim and not rg_worse and not partial) else "FAIL"
    if chg and not dec:
        verdict = "UNDECIDED (Yahoo decides none of the changed calls; not a pass)"
    if partial:
        verdict += " (PARTIAL: deadline reached, not a pass)"
    L = [f"split_v5_check_readonly {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} (tool-run, read only, "
         f"fresh process, {time.time() - t_start:.0f}s)",
         f"candidates {len(rows)} (visible scored directional calls with a listed split in the window + regress ids); "
         f"computed {len(done)}; changed by v5 {len(chg)}",
         f"Yahoo charts: {dict(ystat)}",
         f"changed and decided by Yahoo {len(dec)}: v5 agrees {sum(1 for r in dec if r['v5_agrees'])}, "
         f"v4 agreed {sum(1 for r in dec if r['v4_agrees'])}; changed but Yahoo undecided {len(chg) - len(dec)}",
         f"BAR (1) agreed under v4, not under v5: {len(worse)}",
         f"BAR (2) v5 disagrees with Yahoo: {len(bad)} of {len(dec)} decided (limit {lim:g})",
         f"BAR (3) regress ids made worse: {len(rg_worse)} (regress ids found {len(found_rg)} of {len(regress)})",
         f"VERDICT {verdict}",
         f"CHECK (4) REPORT: undecided changed calls moved away from the stored return: {len(away)}",
         f"split table ratios by class: {dict(ratio_cls)}; 'other' rows on candidate tickers {len(other_in)} "
         f"(all 'other' rows in ratios_other.csv, PC only)",
         f"calls where v6 changes the result (v5.2 vs v6): {len(guard_diff)}",
         "regress ids (id ticker outcome v4 v5 Yahoo stored | listed | split-sized | other moves):"]
    fmt = lambda r: (f"  {r['id']} {r['ticker']} {r['outcome']} {r['prediction_date']}..{r['evaluation_date']} "  # noqa: E731
                     f"v4 {r['v4_shown']} v6 {r['v5_shown']} v5.2 {r['v52_shown']} Yahoo {r['yahoo']} stored {r['stored_return']} | "
                     f"{r['listed_in_window']} | {r['split_sized_jumps']} | {r['other_big_moves']}")
    L += [fmt(r) for r in out if r["regress"]]
    L.append(f"check (4) moved away from stored ({len(away)}):")
    L += [fmt(r) for r in away]
    L.append(f"'other' ratios on candidate tickers ({len(other_in)}), first 40: ticker date ratio")
    L += [f"  {o[0]} {o[1]} {o[4]}" for o in other_in[:40]]
    L.append(f"v6 changes (v5.2 vs v6) ({len(guard_diff)}):")
    L += [fmt(r) for r in out if r["id"] in set(guard_diff)]
    L.append(f"made worse ({len(worse)}):")
    L += [fmt(r) for r in worse]
    L.append(f"v5 disagrees with Yahoo ({len(bad)}), first 60:")
    L += [fmt(r) for r in bad[:60]]
    L.append(f"changed, first 120 by id ({len(chg)}):")
    L += [fmt(r) for r in chg[:120]]
    if a.detail_ids:
        L += detail_part(db, a.out, read_ids(a.detail_ids), ys, a.yahoo_dir, a.no_yahoo)
    L += holes_part(db, a.out, visible_where_sql, deadline)
    txt = "\n".join(L) + "\n"
    with open(os.path.join(a.out, "summary.txt"), "w") as f:
        f.write(txt)
    print(txt)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # a driver message can hold the host: print type and place only
        import traceback
        tb = traceback.extract_tb(e.__traceback__)
        where = next((f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(tb)
                      if f.filename.endswith("split_v5_check_readonly.py")), "?")
        sys.exit(f"STOP: {type(e).__name__} at {where} (message not printed)")
