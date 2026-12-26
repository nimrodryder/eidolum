"""Second price source for the price-jump work: Yahoo daily closes.

READ ONLY. Checks, against Yahoo, (1) the calls the 26 Dec early-score fix
held for a hand check (held_calls.csv of its plan) and (2) the calls whose
entry or exit sat on a moderate or multi-day bad-bar candidate
(affected_calls.csv of bad_bar_candidates_files.py), and sorts every
bad-bar candidate on the tickers it fetched as bad / real / undecided.

    python3 scripts/bad_bar_yahoo_check.py OUT --held HELD.csv --bad-bars BAD.csv \
        --affected AFF.csv [--files-only] [--yahoo-test] [--all-candidates] \
        [--max-minutes 15] [--yahoo-dir DIR]

--files-only   check the three files, then stop (no database, no Yahoo).
--yahoo-test   fetch one public ticker (SPY, last 30 days) and print only the
               number of days and the last date; with --files-only, no database.
--yahoo-dir    read Yahoo answers from DIR/<TICKER>.json instead of the network
               (tests); every fetched answer is also kept in OUT/yahoo/.

How a call is checked
  Yahoo closes are split-adjusted; the script multiplies them by the splits
  Yahoo lists after the CALL date, so every close is at the call date's scale
  (the scale of the stored entry and target; a split between the call and the
  exit then does not fake a move). The call is scored on that series with the live rule
  (scored_before_close_readonly.rescore: exit = close nearest the evaluation
  date within 5 days, ties to the earlier day; stored entry unless it is more
  than 2% off the close nearest the call date).
  Same instrument? Yahoo (as traded or split-adjusted, the better) and price_bars must agree on the normal days (not a
  bad-bar candidate) within 6 days of the entry and the exit: at least 3 such
  days, 80% of them within 3% of their median ratio. Else: cannot decide.
Classes (TOL = 1.0 point of return)
  stored right                   Yahoo verdict = stored verdict, return within TOL
  verdict right, return off      same verdict, return off by more than TOL
  stored wrong, planned fix right  (held rows) Yahoo = the plan's new verdict
                                 and return within TOL
  stored wrong (, plan wrong too) Yahoo verdict differs from the stored one
                                 (and, for held rows, from the plan too)
  cannot decide: ...             no Yahoo data, other instrument, coin letters
Candidates
  table ratio R = bad close / close before; Yahoo ratio Y on the same two days
  (as traded and split-adjusted both tried). real: some Y within 10% of R.
  bad: every Y within 25% of 1 while R is 1.6x or more away (or no Yahoo bar on
  a weekend day). Otherwise undecided. Runs are tested on the first and the
  last bad day; both must say bad.
Prints only counts and ids. Prices stay in OUT on this machine.
"""
import argparse
import csv
import hashlib
import json
import math
import os
import random
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import scored_before_close_readonly as sbc  # noqa: E402

HELD_COLS = ["id", "ticker", "kind", "reason", "direction", "window_days", "old_outcome", "new_outcome",
             "old_return", "new_return", "old_entry", "implied_old_exit", "new_exit", "new_exit_date",
             "evaluation_date", "evaluated_at"]
BAD_COLS = ["ticker", "first_bad", "last_bad", "before", "after", "kind", "strength", "ratio", "prev_close",
            "bad_close", "sources", "calls"]
AFF_COLS = ["id", "ticker", "role", "bad_day", "kind", "strength", "outcome", "source_type",
            "prediction_date", "evaluation_date"]
COIN_LETTERS = {"BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "LTC", "BCH", "DOT", "AVAX", "LINK", "SHIB", "BNB",
                "XLM", "TRX", "UNI", "ATOM", "ETC", "SAND", "MATIC"}
PRED_SEL = """SELECT id, UPPER(ticker), direction, target_price, entry_price, prediction_date, evaluation_date,
                     window_days, outcome, actual_return, sp500_return, alpha, source_type, sector
                FROM predictions WHERE id = ANY(%s)"""
PRED_KEYS = ["id", "tk", "direction", "target_price", "entry_price", "prediction_date", "evaluation_date",
             "window_days", "outcome", "actual_return", "sp500_return", "alpha", "source_type", "sector"]
TOL = 1.0
AGREE_TOL, AGREE_SHARE, AGREE_MIN = 0.03, 0.80, 3
REAL_TOL, FLAT_TOL, JUMP = 1.10, 1.25, 1.6
UA = "Mozilla/5.0 (X11; Linux x86_64) price-check"
CALL_COLS = ["id", "ticker", "group", "detail", "source_type", "stored_outcome", "stored_return",
             "planned_outcome", "planned_return", "yahoo_outcome", "yahoo_return", "yahoo_exit_date",
             "yahoo_exit", "yahoo_entry", "common_days", "agree_share", "scale", "still_as_held", "split_in_window", "class"]
CAND_COLS = ["ticker", "first_bad", "last_bad", "kind", "strength", "table_ratio", "yahoo_ratio_traded",
             "yahoo_ratio_adjusted", "class"]


# ----------------------------------------------------------------- files
def read_csv(path, cols):
    with open(path, newline="") as fh:
        rd = csv.DictReader(fh)
        if rd.fieldnames != cols:
            raise SystemExit(f"STOP: {path}: columns {rd.fieldnames} != {cols}")
        return list(rd)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def load_files(a):
    held = read_csv(a.held, HELD_COLS)
    bad = read_csv(a.bad_bars, BAD_COLS)
    aff = read_csv(a.affected, AFF_COLS)
    for r in bad:
        if r["kind"] not in ("spike", "run") or r["strength"] not in ("source", "extreme", "moderate"):
            raise SystemExit(f"STOP: unknown kind/strength in bad-bars row {r}")
        for k in ("first_bad", "last_bad", "before", "after"):
            date.fromisoformat(r[k])
        if float(r["prev_close"]) <= 0 or float(r["bad_close"]) <= 0:
            raise SystemExit(f"STOP: close <= 0 in bad-bars row {r}")
    for r in held:
        int(r["id"])
    for r in aff:
        int(r["id"])
        if r["role"] not in ("entry", "exit"):
            raise SystemExit(f"STOP: unknown role in affected row {r}")
    print(f"held {len(held)} rows ({len({r['id'] for r in held})} ids), sha256 {sha256(a.held)}")
    print(f"bad-bars {len(bad)} rows on {len({r['ticker'] for r in bad})} tickers, sha256 {sha256(a.bad_bars)}")
    print(f"affected {len(aff)} rows ({len({r['id'] for r in aff})} ids), sha256 {sha256(a.affected)}", flush=True)
    return held, bad, aff


# ----------------------------------------------------------------- Yahoo
def yahoo_symbol(tk):
    if "." in tk:
        base, suf = tk.rsplit(".", 1)
        if suf in ("A", "B", "C", "D", "E") and base.isalpha():
            return f"{base}-{suf}"          # share classes: BRK.B -> BRK-B
    return tk


def parse_chart(js):
    """(traded {date: close}, adjusted {date: close}, [(split day, factor)])."""
    res = (js.get("chart") or {}).get("result")
    if not res:
        err = (js.get("chart") or {}).get("error")
        if err:
            return None
        raise ValueError("unknown Yahoo answer shape")
    r = res[0]
    ts = r.get("timestamp") or []
    meta = r.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    closes = q.get("close") or []
    if len(closes) != len(ts):
        raise ValueError("timestamp and close lengths differ")
    adj = {}
    for t, c in zip(ts, closes):
        if c is not None and c > 0:
            adj[datetime.fromtimestamp(t + off, timezone.utc).date()] = float(c)
    splits = []
    for s in ((r.get("events") or {}).get("splits") or {}).values():
        num, den = float(s.get("numerator") or 0), float(s.get("denominator") or 0)
        if num > 0 and den > 0:
            splits.append((datetime.fromtimestamp(int(s["date"]) + off, timezone.utc).date(), num / den))
    traded = {}
    for d, c in adj.items():
        f = 1.0
        for sd, k in splits:
            if sd > d:
                f *= k
        traded[d] = c * f
    return traded, adj, sorted(splits)


def call_scale(ys, pdt):
    """Every close at the scale of the call date: split-adjusted close times the
    splits after the call date. Entry and target were stated at that scale, so
    a split between the call and the exit does not fake a move."""
    _, adj, splits = ys
    f = 1.0
    for sd, k in splits:
        if sd > pdt:
            f *= k
    return {d: c * f for d, c in adj.items()}


def fetch_yahoo(tk, start, end, out_dir, src_dir, stats):
    sym = yahoo_symbol(tk)
    cache = os.path.join(out_dir, "yahoo", f"{tk.replace('/', '_')}.json")
    if src_dir:
        p = os.path.join(src_dir, f"{tk.replace('/', '_')}.json")
        if not os.path.exists(p):
            stats["yahoo: no answer"] += 1
            return None
        js = json.load(open(p))
    elif os.path.exists(cache):
        js = json.load(open(cache))
        stats["yahoo: from cache"] += 1
    else:
        p1 = int(datetime.combine(start, datetime.min.time(), timezone.utc).timestamp())
        p2 = int(datetime.combine(end, datetime.min.time(), timezone.utc).timestamp())
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}"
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
                    try:
                        js = json.loads(e.read().decode())
                    except Exception:
                        js = {"chart": {"result": None, "error": {"code": "404"}}}
                    break
                if e.code in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(5 * (attempt + 1))
                    continue
                stats[f"yahoo: http {e.code}"] += 1
                return None
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < 3:
                    time.sleep(3 * (attempt + 1))
                    continue
                stats["yahoo: network error"] += 1
                print(f"  yahoo network error for one ticker: {type(e).__name__}", flush=True)
                return None
        time.sleep(0.35)
        if js is None:
            return None
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        json.dump(js, open(cache, "w"))
    parsed = parse_chart(js)
    if not parsed or not parsed[1]:
        stats["yahoo: no data for ticker"] += 1
        return None
    stats["yahoo: tickers with data"] += 1
    return parsed


def yahoo_test(out, src_dir):
    stats = Counter()
    end = date.today() + timedelta(days=1)
    got = fetch_yahoo("SPY", end - timedelta(days=31), end, os.path.join(out, "_test"), src_dir, stats)
    if not got:
        raise SystemExit(f"STOP: Yahoo test failed {dict(stats)}")
    days = sorted(got[1])
    print(f"yahoo test: SPY {len(days)} days, last {days[-1]}", flush=True)


# ----------------------------------------------------------------- checks
def near(ser, day, max_days=5):
    if not ser:
        return None, None
    return sbc.S(ser).closest(day, max_days)


def agreement(table, ys, days_around, skip_days):
    """Best of (traded, split-adjusted) against price_bars: the table may hold either."""
    best = (0, None, None)
    for ser in ys[:2]:
        got = _agreement(table, ser, days_around, skip_days)
        if got[1] is not None and (best[1] is None or got[1] > best[1]):
            best = got
        elif best[1] is None and got[0] > best[0]:
            best = got
    return best


def _agreement(table, traded, days_around, skip_days):
    ratios = []
    for d0 in days_around:
        for k in range(-6, 7):
            d = d0 + timedelta(days=k)
            if d in skip_days or d not in table or d not in traded or table[d] <= 0:
                continue
            ratios.append((d, traded[d] / table[d]))
    ratios = sorted(set(ratios))
    if len(ratios) < AGREE_MIN:
        return len(ratios), None, None
    med = statistics.median(r for _, r in ratios)
    ok = sum(1 for _, r in ratios if abs(r / med - 1) <= AGREE_TOL)
    return len(ratios), round(ok / len(ratios), 3), round(med, 4)


def ratio_class(tr_ratio, y_ratios, weekend_missing):
    if weekend_missing:
        return "bad"
    if not tr_ratio or tr_ratio <= 0:
        return "undecided"
    ys = [y for y in y_ratios if y and y > 0]
    if not ys:
        return "undecided"
    if any(abs(math.log(y / tr_ratio)) <= math.log(REAL_TOL) for y in ys):
        return "real"
    if abs(math.log(tr_ratio)) >= math.log(JUMP) and all(abs(math.log(y)) <= math.log(FLAT_TOL) for y in ys):
        return "bad"
    return "undecided"


def check_candidate(r, ys):
    traded, adj = ys[0], ys[1]
    b = date.fromisoformat(r["before"])
    pc = float(r["prev_close"])
    tr0 = float(r["bad_close"]) / pc
    days = [date.fromisoformat(r["first_bad"])]
    if r["last_bad"] != r["first_bad"]:
        days.append(date.fromisoformat(r["last_bad"]))
    classes, first = [], (None, None)
    for i, d in enumerate(days):
        tr = tr0                       # unrounded; a run keeps about the same level
        yt = traded[d] / traded[b] if d in traded and b in traded else None
        ya = adj[d] / adj[b] if d in adj and b in adj else None
        wk = d.weekday() >= 5 and d not in adj
        classes.append(ratio_class(tr, (yt, ya), wk))
        if i == 0:
            first = (yt, ya)
    if all(c == "bad" for c in classes):
        cls = "bad"
    elif classes[0] == "real":
        cls = "real"
    else:
        cls = "undecided"
    return {"ticker": r["ticker"], "first_bad": r["first_bad"], "last_bad": r["last_bad"], "kind": r["kind"],
            "strength": r["strength"], "table_ratio": r["ratio"],
            "yahoo_ratio_traded": round(first[0], 4) if first[0] else "",
            "yahoo_ratio_adjusted": round(first[1], 4) if first[1] else "", "class": cls}


def classify(p, y, planned, agree, ys):
    if p["tk"] in COIN_LETTERS or (p.get("sector") or "") == "Crypto":
        return "cannot decide: coin letters"
    if not ys:
        return "cannot decide: no Yahoo data"
    n, share, _ = agree
    if share is None:
        return "cannot decide: too few common days"
    if share < AGREE_SHARE:
        return "cannot decide: Yahoo and table disagree"
    if y is None:
        return "cannot decide: no Yahoo price near the dates"
    so, sr = p["outcome"], sbc._f(p["actual_return"])
    if y["outcome"] == so and sr is not None and abs(y["ret"] - sr) <= TOL:
        return "stored right"
    if planned and planned[0] and y["outcome"] == planned[0] and planned[1] is not None \
            and abs(y["ret"] - planned[1]) <= TOL and (y["outcome"] != so or sr is None or abs(sr - planned[1]) > TOL):
        return "stored wrong, planned fix right"
    if y["outcome"] == so:
        return "verdict right, return off"
    return "stored wrong, plan wrong too" if planned else "stored wrong"


# ----------------------------------------------------------------- main
def read_db(ids):
    t0 = time.time()
    con = sbc.connect()
    cur = con.cursor()
    cur.execute(PRED_SEL, (ids,))
    preds = {}
    for r in cur.fetchall():
        p = dict(zip(PRED_KEYS, r))
        for k in ("target_price", "entry_price", "actual_return", "sp500_return", "alpha"):
            p[k] = sbc._f(p[k])
        for k in ("prediction_date", "evaluation_date"):
            p[k] = str(sbc._d(p[k])) if p[k] is not None else None
        preds[p["id"]] = p
    print(f"database: {len(preds)} of {len(ids)} calls found", flush=True)
    pairs = set()
    for p in preds.values():
        pairs.add((p["tk"], sbc._d(p["prediction_date"])))
        pairs.add((p["tk"], sbc._d(p["evaluation_date"])))
    table = sbc.fetch_bars(cur, pairs)
    con.rollback()
    con.close()
    print(f"database closed after {time.time() - t0:.0f}s", flush=True)
    return preds, {tk: dict(b) for tk, b in table.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--held", required=True)
    ap.add_argument("--bad-bars", required=True)
    ap.add_argument("--affected", required=True)
    ap.add_argument("--files-only", action="store_true")
    ap.add_argument("--yahoo-test", action="store_true")
    ap.add_argument("--all-candidates", action="store_true")
    ap.add_argument("--max-minutes", type=float, default=15.0)
    ap.add_argument("--yahoo-dir")
    ap.add_argument("--db-cache", help="JSON of the call rows and price_bars read; read instead of the "
                                       "database when it exists, written after the read when it does not")
    ap.add_argument("--candidates-only", action="store_true",
                    help="files only: sort the candidates from --yahoo-dir, no database, no calls")
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.out, exist_ok=True)
    print(f"bad_bar_yahoo_check start {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z "
          f"script sha256 {sha256(__file__)}", flush=True)
    held, bad, aff = load_files(a)
    if a.yahoo_test:
        yahoo_test(a.out, a.yahoo_dir)
    if a.files_only:
        print("files-only: stop before the database")
        return

    from services.verdict_rule import verdict
    from services.eval_caps import bounded_return
    from services.call_alpha import call_alpha

    held_by = {int(r["id"]): r for r in held}
    aff_by = defaultdict(list)
    for r in aff:
        aff_by[int(r["id"])].append(r)
    ids = sorted(set(held_by) | set(aff_by))
    if a.candidates_only:
        if not a.yahoo_dir:
            raise SystemExit("STOP: --candidates-only needs --yahoo-dir (no network, no database)")
        a.all_candidates = True
        ids, preds, table = [], {}, {}
        held_by, aff_by = {}, defaultdict(list)
        print("candidates-only: no database, Yahoo answers from --yahoo-dir", flush=True)
    elif a.db_cache and os.path.exists(a.db_cache):
        js = json.load(open(a.db_cache))
        if sorted(js["ids"]) != ids:
            raise SystemExit("STOP: --db-cache was written for other ids")
        preds = {int(k): v for k, v in js["preds"].items()}
        table = {tk: {date.fromisoformat(d): c for d, c in bars.items()} for tk, bars in js["table"].items()}
        print(f"db-cache {a.db_cache} sha256 {sha256(a.db_cache)}: {len(preds)} calls, no database", flush=True)
    else:
        preds, table = read_db(ids)
        if a.db_cache:
            json.dump({"ids": ids, "preds": {str(k): v for k, v in preds.items()},
                       "table": {tk: {str(d): c for d, c in bars.items()} for tk, bars in table.items()}},
                      open(a.db_cache, "w"), default=str)
            print(f"db-cache written {a.db_cache} sha256 {sha256(a.db_cache)}", flush=True)
    cand_days = defaultdict(set)
    for r in bad:
        d, e = date.fromisoformat(r["first_bad"]), date.fromisoformat(r["last_bad"])
        while d <= e:
            cand_days[r["ticker"].upper()].add(d)
            d += timedelta(days=1)

    # Yahoo: call tickers first, then (optional) every other candidate ticker
    span = defaultdict(lambda: [date.max, date.min])

    def widen(tk, d):
        s = span[tk]
        s[0], s[1] = min(s[0], d - timedelta(days=15)), max(s[1], d + timedelta(days=15))
    for p in preds.values():
        widen(p["tk"], sbc._d(p["prediction_date"]))
        widen(p["tk"], sbc._d(p["evaluation_date"]))
    call_tk = sorted(span)
    other = []
    for r in bad:
        tk = r["ticker"].upper()
        if tk in COIN_LETTERS:
            continue
        if tk not in call_tk and tk not in other:
            other.append(tk)
        if tk in call_tk or a.all_candidates:
            widen(tk, date.fromisoformat(r["before"]))
            widen(tk, date.fromisoformat(r["after"]))
    order = [t for t in call_tk if t not in COIN_LETTERS] + (sorted(other) if a.all_candidates else [])
    stats, ydata = Counter(), {}
    deadline = t0 + a.max_minutes * 60
    for i, tk in enumerate(order, 1):
        if time.time() > deadline:
            stats["yahoo: not fetched (time limit)"] += len(order) - i + 1
            print(f"  time limit: {len(order) - i + 1} tickers not fetched", flush=True)
            break
        s, e = span[tk]
        ydata[tk] = fetch_yahoo(tk, s, e + timedelta(days=1), a.out, a.yahoo_dir, stats)
        if i % 25 == 0 or i == len(order):
            print(f"  yahoo {i}/{len(order)} tickers", flush=True)

    # calls
    rows, counts, flips = [], Counter(), Counter()
    for cid in ids:
        p = preds.get(cid)
        h = held_by.get(cid)
        group = "held" if h else "affected"
        detail = (f"{h['kind']}: {h['reason']}" if h else
                  "; ".join(sorted({f"{r['role']} {r['kind']}/{r['strength']}" for r in aff_by[cid]})))
        if p is None:
            counts[(group, "cannot decide: call not found")] += 1
            continue
        if p["outcome"] not in sbc.SCORED:
            counts[(group, f"skipped: not scored ({p['outcome']})")] += 1
            continue
        ys = ydata.get(p["tk"])
        tb = table.get(p["tk"], {})
        pdt, edt = sbc._d(p["prediction_date"]), sbc._d(p["evaluation_date"])
        agree = agreement(tb, ys, (pdt, edt), cand_days.get(p["tk"], set())) if ys else (0, None, None)
        y = sbc.rescore(p, sbc.S(call_scale(ys, pdt)), verdict, bounded_return, call_alpha) if ys else None
        split_in = bool(ys) and any(pdt < sd <= edt + timedelta(days=5) for sd, _ in ys[2])
        planned = (h["new_outcome"], sbc._f(h["new_return"])) if h else None
        still = ""
        if h:
            still = "yes" if (p["outcome"] == h["old_outcome"] and sbc._f(p["actual_return"]) is not None
                              and h["old_return"] not in ("", "None")
                              and abs(sbc._f(p["actual_return"]) - float(h["old_return"])) <= 0.01) else "no"
        cls = classify(p, y, planned, agree, ys)
        counts[(group, cls)] += 1
        if cls.startswith("stored wrong") and y and y["outcome"] != p["outcome"]:
            flips[f"{p['outcome']}->{y['outcome']}"] += 1
        if y and sbc._f(p["entry_price"]) and abs(y["entry"] / sbc._f(p["entry_price"]) - 1) > 0.02:
            counts[(group, "info: Yahoo close at the call date >2% from the stored entry")] += 1
        rows.append({"id": cid, "ticker": p["tk"], "group": group, "detail": detail,
                     "source_type": p["source_type"] or "", "stored_outcome": p["outcome"],
                     "stored_return": sbc._f(p["actual_return"]),
                     "planned_outcome": planned[0] if planned else "",
                     "planned_return": planned[1] if planned else "",
                     "yahoo_outcome": y["outcome"] if y else "", "yahoo_return": y["ret"] if y else "",
                     "yahoo_exit_date": y["exit_date"] if y else "",
                     "yahoo_exit": round(y["exit"], 6) if y else "", "yahoo_entry": round(y["entry"], 6) if y else "",
                     "common_days": agree[0], "agree_share": agree[1] if agree[1] is not None else "",
                     "scale": agree[2] if agree[2] is not None else "", "still_as_held": still,
                     "split_in_window": "yes" if split_in else "", "class": cls})
    p_calls = os.path.join(a.out, "calls_check.csv")
    with open(p_calls, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CALL_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    # candidates on fetched tickers
    crow, ccount = [], Counter()
    for r in bad:
        tk = r["ticker"].upper()
        ys = ydata.get(tk)
        key = f"{r['kind']}/{r['strength']}"
        if tk not in ydata:
            ccount[(key, "not fetched")] += 1
            continue
        if not ys:
            ccount[(key, "no Yahoo data")] += 1
            continue
        c = check_candidate(r, ys)
        crow.append(c)
        ccount[(key, c["class"])] += 1
    p_cand = os.path.join(a.out, "candidates_check.csv")
    with open(p_cand, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAND_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(crow)

    lines = ["bad_bar_yahoo_check (tool-run; Yahoo as the second source; read only)",
             f"calls checked: {len(ids)} (held {len(held_by)}, affected {len(set(aff_by) - set(held_by))} more)"]
    for g in ("held", "affected"):
        lines.append(f"  {g}:")
        for (gg, c), n in sorted(counts.items()):
            if gg == g:
                lines.append(f"    {c}: {n}")
    lines.append(f"  verdict changes Yahoo implies (stored wrong rows): {dict(sorted(flips.items()))}")
    still = Counter(r["still_as_held"] for r in rows if r["group"] == "held")
    lines.append(f"  held rows still as in the plan: {dict(still)}")
    lines.append("candidates on fetched tickers (kind/strength: class n):")
    for (k, c), n in sorted(ccount.items()):
        lines.append(f"  {k}: {c} {n}")
    lines.append(f"yahoo: {dict(sorted(stats.items()))}")
    ex = defaultdict(list)
    for r in rows:
        if len(ex[r["class"]]) < 8:
            ex[r["class"]].append(str(r["id"]))
    lines.append("example ids by class: " + "; ".join(f"{c}: {' '.join(v)}" for c, v in sorted(ex.items())))
    lines.append(f"calls_check.csv rows {len(rows)} sha256 {sha256(p_calls)}")
    lines.append(f"candidates_check.csv rows {len(crow)} sha256 {sha256(p_cand)}")
    lines.append(f"time {time.time() - t0:.0f}s")
    txt = "\n".join(lines) + "\n"
    open(os.path.join(a.out, "summary.txt"), "w").write(txt)
    print(txt, flush=True)


if __name__ == "__main__":
    random.seed(0)
    main()
