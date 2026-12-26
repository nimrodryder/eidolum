"""Re-score calls that were scored before their exit-day close, and put the
split tickers' December bars on their right day. plan | apply | undo.

Background (Dec 2026): scripts/scored_before_close_readonly.py found that the
live scorer made a call due at midnight UTC of its evaluation day and then took
the nearest stored bar, up to 5 days away, so a call scored before the close
got another day's price (8,872 such calls, 26 Dec read). PR 238 stops new
cases. The 25 Dec price repair also held 499 split tickers, whose bars from
7-24 Dec still sit one day late (relabel plan b_relabel.csv from the follow-up
run).

PLAN (read only; writes files only)
  Bars, relabel tickers only:
    move     a price_bars row filed one day late gets its trading day
             (UPDATE of bar_date; nothing is deleted).
    restore  a weekend row that the 25 Dec repair moved to price_bars_excluded
             is copied back to price_bars on its trading day; the excluded row
             stays and its reason is extended.
    Only rows that are still as the relabel file says (same close at the
    source, target day free after the other moves) are planned; the rest are
    counted and left.
  Calls (ticker calls; no crypto, no position disclosures):
    early     scored before the close of the exit bar the live rule picks on
              the corrected table. New exit = that bar's close.
    relabel   scored calls on relabel tickers whose entry or exit bar changes
              with the relabel (scored after the close too).
    Entry = the stored entry_price (the one the scorer used), replaced only
    when it IS a bar the relabel moves away (or is missing). So a change comes
    from the price fix alone, not from recomputing other things. A call is
    planned only if its verdict changes or its return moves by more than
    0.05 points.
    pending   pending calls on relabel tickers whose stored entry IS a bar the
              relabel moves away get the right bar's close (entry only).
  Bad bars (optional, --bad-bars CSV from scripts/bad_bar_candidates_files.py):
    exclude  a one-day spike bar (kind "spike", strength in --bad-strength,
             default source,extreme) still holding the same close is MOVED to
             price_bars_excluded (copied there, then taken out of price_bars).
    bad      scored calls whose exit bar (live rule) or stored entry IS such a
             bar are re-scored without it. Held for a hand check unless the
             stored score is shown to come from the bad bar (implied exit within
             1% of the bad close, or the stored entry equals it), and always
             when a split falls after the call or the new return is at the cap.
    pending  pending calls whose stored entry IS a bad bar get the right close.
  13-week alpha rows on relabel tickers whose window touches a moved bar, and
  on bad-bar tickers whose entry or exit day is a bad bar.
  Noise gauge (not written): the same rule on calls scored within 7 days but
  after the close; how many would "change" shows how much of the change is
  recompute noise.
  Files: OUT/bars_plan.csv, OUT/calls_plan.csv, OUT/alpha13w_plan.csv,
  OUT/summary.json; PLAN_SHA256 = sha256 over the three CSVs.

APPLY: checks the files' sha, re-builds the plan from the database (read only)
and refuses if the sha differs; dry run unless --apply; needs --approved-by
<message id of Nimrod's typed approval>. Writes a backup of every row it
touches, then one transaction.

UNDO: puts the backup back; dry run unless --confirm-undo --approved-by --apply.

    python3 scripts/early_score_fix_2026_12.py plan OUT --relabel B_RELABEL_CSV [--bad-bars BAD_BARS_CSV] [--skip-ids IDS_TXT] [--files-only | --check-connection]
    python3 scripts/early_score_fix_2026_12.py apply OUT --relabel B_RELABEL_CSV [--bad-bars BAD_BARS_CSV] --confirm SHA [--max-calls N --max-flips N --max-bars N] [--apply --approved-by ID]
    python3 scripts/early_score_fix_2026_12.py undo BACKUP.json.gz [--confirm-undo --approved-by ID --apply]

The database address is read from DATABASE_PUBLIC_URL at run time (railway
run -s Postgres); it is never printed or written.
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import scored_before_close_readonly as sbc  # noqa: E402

SCORED = ("hit", "near", "miss")
TOL_RET = 0.05                 # points of return
MAX_EXIT_JUMP = 0.25           # new exit vs the exit the stored return implies; more = held for a hand check
TOL_PRICE = 0.005              # "is this bar" for a stored entry
REL_D0, REL_D1 = date(2026, 11, 30), date(2026, 12, 31)   # relabel window (bars 7-24 Dec, +-)
A13_LOAD_D0 = date(2026, 8, 15)                            # 13w windows reaching into December
HORIZON, MAX_ABS_STOCK_RETURN = 91, 2.0                    # as jobs/refresh_alpha_13w + the 25 Dec fix
REASON_TAG = "early-score fix 2026-12"
BAD_WIN = 14                   # bars loaded around a bad day (calls +-6 days, closest() +-5)
BAD_CALL_DAYS = 6              # calls with entry or exit target this close to a bad day are checked
BAD_EXIT_TOL = 0.01            # stored return must imply the bad close within 1% to count as "from the bad bar"
COIN_LETTERS = {"BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "LTC", "BCH", "DOT", "AVAX", "LINK", "SHIB", "BNB",
                "XLM", "TRX", "UNI", "ATOM", "ETC", "SAND", "MATIC"}   # same letters as a coin: crypto thread's job
BAD_COLS = ["ticker", "first_bad", "last_bad", "before", "after", "kind", "strength", "ratio", "prev_close",
            "bad_close", "sources", "calls"]

BARS_COLS = ["ticker", "action", "from", "to", "close"]
CALLS_COLS = ["id", "ticker", "kind", "class", "source_type", "forecaster_id", "prediction_date",
              "evaluation_date", "evaluated_at", "old_outcome", "new_outcome", "old_return", "new_return",
              "old_alpha", "new_alpha", "old_entry", "new_entry", "old_exit_date", "new_exit_date", "new_exit",
              "new_summary"]
A13_COLS = ["prediction_id", "ticker", "old", "new"]
HELD_COLS = ["id", "ticker", "kind", "reason", "direction", "window_days", "old_outcome", "new_outcome",
             "old_return", "new_return", "old_entry", "implied_old_exit", "new_exit", "new_exit_date",
             "evaluation_date", "evaluated_at"]
PRED_COLS = ["id", "tk", "direction", "target_price", "entry_price", "prediction_date", "evaluation_date",
             "window_days", "outcome", "actual_return", "sp500_return", "alpha", "prediction_type",
             "prediction_category", "sector", "source_type", "evaluated_at", "forecaster_id"]
PRED_SEL = """SELECT id, UPPER(ticker), direction, target_price, entry_price, prediction_date, evaluation_date,
                     window_days, outcome, actual_return, sp500_return, alpha, prediction_type,
                     prediction_category, sector, source_type, evaluated_at, forecaster_id
                FROM predictions p
               WHERE COALESCE(prediction_category, 'ticker_call') = 'ticker_call'
                 AND COALESCE(prediction_type, 'price_target') <> 'position_disclosure'
                 AND COALESCE(sector, '') <> 'Crypto'"""


# ----------------------------------------------------------------- helpers
def sha_of(paths):
    h = hashlib.sha256()
    for p in paths:
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def _fmt(x):
    if x is None:
        return ""
    if isinstance(x, float):
        return f"{x:.6f}".rstrip("0").rstrip(".")
    return str(x)


def _same(a, b):
    return a is not None and b is not None and abs(a - b) <= 0.00005 * max(1.0, abs(b))


class S13(sbc.S):
    """sbc.S plus the 13-week lookups of the 25 Dec fix."""

    def first_after(self, day, within=7):
        for k in self.keys:
            if day < k <= day + timedelta(days=within):
                return k, self.b[k]
        return None, None

    def last_on_or_before(self, day, lo_excl):
        best = None
        for k in self.keys:
            if lo_excl < k <= day:
                best = k
        return (best, self.b[best]) if best else (None, None)


def calc13(ser, spy, direction, cd):
    """Same arithmetic as price_bars_fix_2026_12 (alpha, stock, spy, entry day)."""
    sgn = 1 if direction == "bullish" else -1
    e_d, e = ser.first_after(cd)
    if e_d is None:
        return None
    x_d, x = ser.last_on_or_before(e_d + timedelta(days=HORIZON), e_d + timedelta(days=HORIZON - 7))
    _, se = spy.last_on_or_before(e_d, e_d - timedelta(days=7))
    if x_d is None or se is None:
        return None
    _, sx = spy.last_on_or_before(x_d, x_d - timedelta(days=7))
    if sx is None or e <= 0 or se <= 0 or abs(x / e - 1) > MAX_ABS_STOCK_RETURN:
        return None
    return [round(sgn * ((x / e - 1) - (sx / se - 1)) * 100, 2), round((x / e - 1) * 100, 2),
            round((sx / se - 1) * 100, 2), str(e_d)]


def score_fixed_entry(p, ser, old_ser, fns):
    """Exit = live rule on ``ser``; entry = stored, unless it is a bar that
    moved away (``old_ser`` given) or missing. None if no price."""
    verdict, bounded_return, call_alpha, build_summary = fns
    pdt, edt = sbc._d(p["prediction_date"]), sbc._d(p["evaluation_date"])
    x_d, x = ser.closest(edt)
    if x is None:
        return None
    ref = sbc._f(p["entry_price"])
    ne_d, ne = ser.closest(pdt)
    if old_ser is not None and ref:
        oe_d, oe = old_ser.closest(pdt)
        if oe is not None and ne is not None and abs(ref - oe) < TOL_PRICE and abs(oe - ne) >= TOL_PRICE:
            ref = ne
    if not ref or ref <= 0:
        ref = ne
    if not ref or ref <= 0:
        return None
    out, raw, tused = verdict(p["direction"], ref, x, sbc._f(p["target_price"]), p["window_days"])
    ret = bounded_return(-raw if p["direction"] == "bearish" else raw, p["window_days"])
    spy = sbc._f(p["sp500_return"])
    alpha = call_alpha(p["direction"], ret, spy) if spy is not None else sbc._f(p["alpha"])
    return {"exit_date": x_d, "exit": x, "entry": ref, "outcome": out, "ret": ret, "alpha": alpha,
            "summary": build_summary(p["tk"], p["direction"], out, ref, x, tused, ret)}


def implied_exit(p, old_ret):
    """Exit price the stored return stands for (None if it cannot be told)."""
    e = sbc._f(p["entry_price"])
    if old_ret is None or not e:
        return None
    s = -1 if p["direction"] == "bearish" else 1
    return e * (1 + s * old_ret / 100.0)


def load_splits(cur):
    """{TICKER: [split dates]} from fmp_splits (prod table); {} if it is missing."""
    cur.execute("SELECT to_regclass('public.fmp_splits') IS NOT NULL")
    if not cur.fetchone()[0]:
        print("WARNING: no fmp_splits table; split hold uses price jumps only", flush=True)
        return {}
    cur.execute("SELECT UPPER(symbol), date::date FROM fmp_splits WHERE numerator > 0 AND denominator > 0 "
                "AND numerator <> denominator")
    out = defaultdict(list)
    for t, d in cur.fetchall():
        out[t].append(d)
    return out


def load_bad(path, strengths):
    """{TICKER: {day: close}} of one-day spike bars of the chosen strengths."""
    if not path:
        return {}
    with open(path, newline="") as f:
        rd = csv.DictReader(f)
        if rd.fieldnames != BAD_COLS:
            raise SystemExit(f"{path}: columns {rd.fieldnames} != {BAD_COLS}")
        rows = list(rd)
    out, n = defaultdict(dict), Counter()
    for r in rows:
        if r["kind"] not in ("spike", "run") or r["strength"] not in ("source", "extreme", "moderate"):
            raise SystemExit(f"{path}: unknown kind/strength in {r}")
        if r["kind"] != "spike" or r["strength"] not in strengths:
            n[f"{r['kind']}/{r['strength']}: not used"] += 1
            continue
        if r["first_bad"] != r["last_bad"]:
            raise SystemExit(f"{path}: spike with two days: {r}")
        c = float(r["bad_close"])
        if c <= 0:
            raise SystemExit(f"{path}: bad close <= 0: {r}")
        out[r["ticker"].upper()][date.fromisoformat(r["first_bad"])] = c
        n[f"{r['kind']}/{r['strength']}: used"] += 1
    print(f"bad-bars file: {len(rows)} rows {dict(sorted(n.items()))}", flush=True)
    return out


def split_like(a, b, tol=0.02):
    """k when a/b or b/a is within tol of a whole number k >= 2 (a split factor), else 0."""
    if not a or not b or a <= 0 or b <= 0:
        return 0
    r = max(a / b, b / a)
    k = round(r)
    return k if k >= 2 and abs(r / k - 1) <= tol else 0


def bad_hold(p, n, old_ret, role, bad_close, splits, fns):
    """'' when the stored score demonstrably used the bad bar, else why not."""
    from services.eval_caps import max_return_pct, RETURN_FLOOR
    pdt = sbc._d(p["prediction_date"])
    if splits and any(d > pdt for d in splits.get(p["tk"], ())):
        return "split after the call"
    cap = max_return_pct(p["window_days"])
    if abs(n["ret"]) >= cap - 1e-9 or n["ret"] <= RETURN_FLOOR + 1e-9:
        return "new return at cap"
    k = split_like(bad_close, n["entry"] if role == "entry" else n["exit"])
    if k:
        # SITM 12-26: a 3:1 split missing from fmp_splits left one nominal bar
        # among split-adjusted ones; it looked like a spike but was the call's scale
        return f"spike ratio looks like a {k}:1 split"
    if role == "entry":
        return ""                              # stored entry equals the bad close (checked by the caller)
    if old_ret is None:
        return "stored exit unknown"
    if abs(old_ret) >= cap - 1e-9 or old_ret <= RETURN_FLOOR + 1e-9:
        verdict, bounded_return = fns[0], fns[1]
        e = sbc._f(p["entry_price"])
        if not e:
            return "stored exit unknown"
        _, raw, _ = verdict(p["direction"], e, bad_close, sbc._f(p["target_price"]), p["window_days"])
        r = bounded_return(-raw if p["direction"] == "bearish" else raw, p["window_days"])
        return "" if abs(r - old_ret) <= TOL_RET else "stored return not from the bad bar"
    ix = implied_exit(p, old_ret)
    if not ix or abs(ix / bad_close - 1) > BAD_EXIT_TOL:
        return "stored return not from the bad bar"
    return ""


def held_reason(p, n, old_ret, splits=None):
    """Why a change must be checked by hand before it is written, or ''.

    The early-score fault took a neighbour day's close, so a real fix moves
    the exit by about one day's move. A capped return hides the real exit,
    and a big jump points at a bad bar (wrong scale or ticker) on one side."""
    from services.eval_caps import max_return_pct, RETURN_FLOOR
    pdt = sbc._d(p["prediction_date"])
    if splits and any(d > pdt for d in splits.get(p["tk"], ())):
        # stored scores of these were rebuilt at the call's price scale (Wall St
        # fix 23 Dec); the table may hold nominal or back-adjusted closes
        return "split after the call"
    cap = max_return_pct(p["window_days"])
    for r in (old_ret, n["ret"]):
        if r is None or abs(r) >= cap - 1e-9 or r <= RETURN_FLOOR + 1e-9:
            return "return at cap"
    ix = implied_exit(p, old_ret)
    if not ix or ix <= 0:
        return "stored exit unknown"
    if abs(n["exit"] / ix - 1) > MAX_EXIT_JUMP:
        return "exit jump > 25%"
    return ""


def _fns():
    from services.verdict_rule import verdict
    from services.eval_caps import bounded_return
    from services.call_alpha import call_alpha
    from jobs.historical_evaluator import _build_summary
    return verdict, bounded_return, call_alpha, _build_summary


# ----------------------------------------------------------------- plan
def plan_bars(cur, relabel, stats):
    """-> (bars_plan rows, before {TK: {d: c}}, after {TK: {d: c}}, real ticker names)."""
    tks = sorted({r["ticker"] for r in relabel})
    cur.execute("""SELECT ticker, bar_date, close FROM price_bars
                    WHERE UPPER(ticker) = ANY(%s) AND bar_date BETWEEN %s AND %s""", (tks, A13_LOAD_D0, REL_D1))
    before, real = defaultdict(dict), {}
    for t, bd, c in cur.fetchall():
        before[t.upper()][bd] = float(c)
        real.setdefault(t.upper(), t)
    cur.execute("""SELECT ticker, bar_date, close, COUNT(*) OVER (PARTITION BY ticker, bar_date)
                     FROM price_bars_excluded WHERE UPPER(ticker) = ANY(%s)""", (tks,))
    ex, ex_dup = defaultdict(dict), set()
    for t, bd, c, n in cur.fetchall():
        ex[t.upper()][bd] = float(c)
        real.setdefault(t.upper(), t)
        if n > 1:
            ex_dup.add((t.upper(), bd))
    after = {t: dict(before[t]) for t in tks}
    cand = []
    for r in relabel:
        if r["action"] not in ("move date", "restore from excluded"):
            continue
        t = r["ticker"]
        if r["action"] == "move date":
            if not r["to"] < r["from"]:
                raise SystemExit(f"relabel row moves forward in time, not expected: {r}")
            ok = _same(before[t].get(r["from"]), r["close"])
        else:
            ok = _same(ex[t].get(r["from"]), r["close"]) and (t, r["from"]) not in ex_dup
        if not ok:
            stats[f"bars {r['action']}: source changed or not unique, left"] += 1
            continue
        cand.append(r)
    for r in cand:
        if r["action"] == "move date":
            after[r["ticker"]].pop(r["from"], None)
    plan = []
    for r in sorted(cand, key=lambda r: (r["ticker"], r["to"], r["action"])):
        t = r["ticker"]
        if r["to"] in after[t]:
            stats[f"bars {r['action']}: target day taken, left"] += 1
            if r["action"] == "move date":
                after[t][r["from"]] = r["close"]
            continue
        after[t][r["to"]] = r["close"]
        plan.append({"ticker": real.get(t, t), "action": "move" if r["action"] == "move date" else "restore",
                     "from": r["from"], "to": r["to"], "close": r["close"]})
        stats[f"bars {r['action']}: planned"] += 1
    return plan, before, after, real


def plan_bad(cur, bad, rel_t, rel_moved, stats):
    """-> (exclude rows, before {TK: {d: c}} around the bad days, after = before minus the bad days,
    {TK: {day: bad close}} of the bars planned)."""
    pairs = sorted((t, d) for t, days in bad.items() for d in days)
    before = defaultdict(dict)
    real = {}
    for i in range(0, len(pairs), 2000):
        chunk = pairs[i:i + 2000]
        cur.execute("""SELECT pb.ticker, pb.bar_date, pb.close
                         FROM unnest(%s::text[], %s::date[]) AS q(tk, d)
                         JOIN price_bars pb ON pb.ticker = q.tk
                                           AND pb.bar_date BETWEEN q.d - %s AND q.d + %s""",
                    ([t for t, _ in chunk], [d for _, d in chunk], BAD_WIN, BAD_WIN))
        for t, bd, c in cur.fetchall():
            before[t.upper()][bd] = float(c)
            real.setdefault(t.upper(), t)
    plan, used = [], defaultdict(dict)
    for t, d in pairs:
        c = bad[t][d]
        if t in rel_t and REL_D0 <= d <= REL_D1 or (t, d) in rel_moved:
            stats["bars exclude: inside the relabel window, left"] += 1
            continue
        if not _same(before[t].get(d), c):
            stats["bars exclude: close changed or bar gone, left"] += 1
            continue
        plan.append({"ticker": real.get(t, t), "action": "exclude", "from": d, "to": d, "close": c})
        used[t][d] = c
        stats["bars exclude: planned"] += 1
    after = {t: {d: c for d, c in before[t].items() if d not in used.get(t, {})} for t in before}
    return plan, before, after, used, real


def build_plan(con, relabel, bad=None, skip_ids=frozenset()):
    fns = _fns()
    cur = con.cursor()
    stats = Counter()
    splits = load_splits(cur)
    bars_plan, before, after, _ = plan_bars(cur, relabel, stats) if relabel else ([], {}, {}, {})
    rel_t = set(after)
    rel_moved = {(r["ticker"].upper(), r["from"]) for r in bars_plan} | {(r["ticker"].upper(), r["to"]) for r in bars_plan}
    ex_plan, b_before, b_after, b_used, b_real = (plan_bad(cur, bad, rel_t, rel_moved, stats) if bad
                                                  else ([], {}, {}, {}, {}))
    bars_plan = bars_plan + ex_plan
    calls, seen, held = [], set(), []

    def add(p, n, kind, old_exit_date=None, hold=None):
        if p["id"] in skip_ids:
            stats[f"calls {kind}: in another plan (--skip-ids), left"] += 1
            seen.add(p["id"])
            return
        old_ret = sbc._f(p["actual_return"])
        same_out = n["outcome"] == p["outcome"]
        if same_out and old_ret is not None and abs(n["ret"] - old_ret) <= TOL_RET:
            stats[f"calls {kind}: unchanged"] += 1
            return
        why = held_reason(p, n, old_ret, splits) if hold is None else hold
        if why:
            stats[f"calls {kind}: held ({why})"] += 1
            seen.add(p["id"])
            implied = implied_exit(p, old_ret)
            held.append({"id": p["id"], "ticker": p["tk"], "kind": kind, "reason": why, "direction": p["direction"],
                         "window_days": p["window_days"], "old_outcome": p["outcome"], "new_outcome": n["outcome"],
                         "old_return": old_ret, "new_return": n["ret"], "old_entry": sbc._f(p["entry_price"]),
                         "implied_old_exit": round(implied, 6) if implied else None, "new_exit": n["exit"],
                         "new_exit_date": n["exit_date"], "evaluation_date": sbc._d(p["evaluation_date"]),
                         "evaluated_at": str(sbc._utc_naive(p["evaluated_at"]))[:19]})
            return
        cls = "return only" if same_out else "verdict changes"
        stats[f"calls {kind}: {cls}"] += 1
        seen.add(p["id"])
        calls.append({"id": p["id"], "ticker": p["tk"], "kind": kind, "class": cls,
                      "source_type": p["source_type"] or "", "forecaster_id": p["forecaster_id"],
                      "prediction_date": sbc._d(p["prediction_date"]), "evaluation_date": sbc._d(p["evaluation_date"]),
                      "evaluated_at": str(sbc._utc_naive(p["evaluated_at"]))[:19],
                      "old_outcome": p["outcome"], "new_outcome": n["outcome"], "old_return": old_ret,
                      "new_return": n["ret"], "old_alpha": sbc._f(p["alpha"]), "new_alpha": n["alpha"],
                      "old_entry": sbc._f(p["entry_price"]), "new_entry": n["entry"],
                      "old_exit_date": old_exit_date, "new_exit_date": n["exit_date"], "new_exit": n["exit"],
                      "new_summary": n["summary"]})

    # --- relabel calls (scored + pending) on relabel tickers
    if rel_t:
        cur.execute(PRED_SEL + """ AND UPPER(ticker) = ANY(%s)
                       AND (evaluation_date::date BETWEEN %s AND %s OR prediction_date::date BETWEEN %s AND %s)""",
                    (sorted(rel_t), REL_D0, REL_D1, REL_D0, REL_D1))
        for row in cur.fetchall():
            p = dict(zip(PRED_COLS, row))
            o_ser, n_ser = sbc.S(before[p["tk"]]), sbc.S(after[p["tk"]])
            pdt = sbc._d(p["prediction_date"])
            if p["outcome"] not in SCORED:
                ref = sbc._f(p["entry_price"])
                oe_d, oe = o_ser.closest(pdt)
                ne_d, ne = n_ser.closest(pdt)
                if p["id"] in skip_ids:
                    continue
                if ref and oe is not None and ne is not None and abs(ref - oe) < TOL_PRICE and abs(oe - ne) >= TOL_PRICE:
                    stats["calls pending: entry fixed"] += 1
                    calls.append({"id": p["id"], "ticker": p["tk"], "kind": "pending entry", "class": "entry only",
                                  "source_type": p["source_type"] or "", "forecaster_id": p["forecaster_id"],
                                  "prediction_date": pdt, "evaluation_date": sbc._d(p["evaluation_date"]),
                                  "evaluated_at": "", "old_outcome": p["outcome"], "new_outcome": p["outcome"],
                                  "old_return": None, "new_return": None, "old_alpha": None, "new_alpha": None,
                                  "old_entry": ref, "new_entry": ne, "old_exit_date": oe_d, "new_exit_date": ne_d,
                                  "new_exit": None, "new_summary": ""})
                    seen.add(p["id"])
                continue
            if p["evaluation_date"] is None:
                continue
            o = score_fixed_entry(p, o_ser, None, fns)
            n = score_fixed_entry(p, n_ser, o_ser, fns)
            if n is None:
                stats["calls relabel: no price after relabel"] += 1
                continue
            if o is not None and (o["exit_date"], o["exit"], o["entry"]) == (n["exit_date"], n["exit"], n["entry"]):
                continue                       # the relabel does not touch this call; early check below
            add(p, n, "relabel", o["exit_date"] if o else None)

    # --- calls whose entry or exit is a bad bar (scored + pending)
    if b_used:
        pairs = sorted((t, d) for t, days in b_used.items() for d in days)
        rows = {}
        for i in range(0, len(pairs), 2000):
            chunk = pairs[i:i + 2000]
            cur.execute(PRED_SEL + """ AND id IN (
                    SELECT p2.id FROM unnest(%s::text[], %s::date[]) AS q(tk, d)
                      JOIN predictions p2 ON UPPER(p2.ticker) = q.tk
                       AND (p2.prediction_date::date BETWEEN q.d - %s AND q.d + %s
                            OR p2.evaluation_date::date BETWEEN q.d - %s AND q.d + %s))""",
                        ([t for t, _ in chunk], [d for _, d in chunk]) + (BAD_CALL_DAYS,) * 4)
            for row in cur.fetchall():
                rows[row[0]] = dict(zip(PRED_COLS, row))
        # bars around each call's own entry and exit day too (the bad day may be only one of them)
        more = set()
        for p in rows.values():
            for x in (p["prediction_date"], p["evaluation_date"]):
                if x is not None:
                    more.add((b_real.get(p["tk"], p["tk"]), sbc._d(x)))
        for t, v in sbc.fetch_bars(cur, more).items():
            for d, c in v.items():
                b_before[t].setdefault(d, c)
                if d not in b_used.get(t, {}):
                    b_after.setdefault(t, {})[d] = c
        for pid in sorted(rows):
            p = rows[pid]
            if pid in seen:
                continue
            o_ser, n_ser = sbc.S(b_before[p["tk"]]), sbc.S(b_after[p["tk"]])
            pdt = sbc._d(p["prediction_date"])
            ref = sbc._f(p["entry_price"])
            oe_d, oe = o_ser.closest(pdt)
            entry_bad = oe_d in b_used[p["tk"]] and ref is not None and abs(ref - oe) < TOL_PRICE
            if p["outcome"] not in SCORED:
                ne_d, ne = n_ser.closest(pdt)
                if pid in skip_ids:
                    continue
                if entry_bad and ne is not None:
                    stats["calls pending: entry on a bad bar fixed"] += 1
                    calls.append({"id": p["id"], "ticker": p["tk"], "kind": "pending entry", "class": "entry only",
                                  "source_type": p["source_type"] or "", "forecaster_id": p["forecaster_id"],
                                  "prediction_date": pdt, "evaluation_date": sbc._d(p["evaluation_date"]),
                                  "evaluated_at": "", "old_outcome": p["outcome"], "new_outcome": p["outcome"],
                                  "old_return": None, "new_return": None, "old_alpha": None, "new_alpha": None,
                                  "old_entry": ref, "new_entry": ne, "old_exit_date": oe_d, "new_exit_date": ne_d,
                                  "new_exit": None, "new_summary": ""})
                    seen.add(pid)
                elif entry_bad:
                    stats["calls pending: entry on a bad bar, no other bar near, left"] += 1
                continue
            if p["evaluation_date"] is None:
                continue
            ox_d, _ = o_ser.closest(sbc._d(p["evaluation_date"]))
            exit_bad = ox_d in b_used[p["tk"]]
            if not (entry_bad or exit_bad):
                continue
            n = score_fixed_entry(p, n_ser, o_ser, fns)
            if n is None:
                stats["calls bad: no price without the bad bar"] += 1
                seen.add(pid)
                continue
            role = "exit" if exit_bad else "entry"
            if p["tk"] in COIN_LETTERS:
                stats["calls bad: coin-letter ticker, left for the crypto fix"] += 1
                seen.add(pid)
                continue
            hold = bad_hold(p, n, sbc._f(p["actual_return"]), role,
                            b_used[p["tk"]][ox_d if exit_bad else oe_d], splits, fns)
            if not hold and exit_bad and entry_bad:
                hold = bad_hold(p, n, sbc._f(p["actual_return"]), "entry", b_used[p["tk"]][oe_d], splits, fns)
            add(p, n, "bad", ox_d, hold=hold)
            seen.add(pid)

    # --- early-scored calls, site-wide
    cur.execute(PRED_SEL + """ AND outcome = ANY(%s) AND evaluated_at IS NOT NULL AND evaluation_date IS NOT NULL
                   AND evaluated_at < evaluation_date + %s * INTERVAL '1 day'""", (list(SCORED), sbc.CAND_DAYS))
    cands = [dict(zip(PRED_COLS, r)) for r in cur.fetchall()]
    pairs = set()
    for p in cands:
        pairs.add((p["tk"], sbc._d(p["evaluation_date"])))
        pairs.add((p["tk"], sbc._d(p["prediction_date"])))
    got = sbc.fetch_bars(cur, pairs)
    for t in rel_t:                            # corrected table for relabel tickers
        if t in got:
            merged = {d: c for d, c in got[t].items() if not (REL_D0 <= d <= REL_D1)}
            merged.update({d: c for d, c in after[t].items() if REL_D0 <= d <= REL_D1})
            got[t] = merged
    for t, days in b_used.items():             # corrected table for bad-bar tickers
        if t in got:
            got[t] = {d: c for d, c in got[t].items() if d not in days}
    sers = {t: sbc.S(v) for t, v in got.items()}
    noise = Counter()
    for p in cands:
        if p["id"] in seen:
            continue
        ser = sers.get(p["tk"])
        n = score_fixed_entry(p, ser, sbc.S(before[p["tk"]]) if p["tk"] in rel_t else None, fns) if ser else None
        if n is None:
            stats["calls early: no price in table"] += 1
            continue
        if sbc._utc_naive(p["evaluated_at"]) < sbc.close_utc(n["exit_date"]):
            add(p, n, "early")
        else:
            old_ret = sbc._f(p["actual_return"])
            same = n["outcome"] == p["outcome"] and old_ret is not None and abs(n["ret"] - old_ret) <= TOL_RET
            noise["same" if same else ("return only" if n["outcome"] == p["outcome"] else "verdict changes")] += 1

    # --- 13-week rows on relabel tickers
    a13 = []
    if rel_t:
        cur.execute("SELECT bar_date, close FROM price_bars WHERE ticker = 'SPY' AND bar_date BETWEEN %s AND %s",
                    (A13_LOAD_D0 - timedelta(days=10), REL_D1))
        spy = S13({d: float(c) for d, c in cur.fetchall()})
        cur.execute("""SELECT a.prediction_id, UPPER(p.ticker), p.direction, p.prediction_date,
                              a.alpha_13w, a.stock_return, a.spy_return, a.entry_date
                         FROM prediction_alpha_13w a JOIN predictions p ON p.id = a.prediction_id
                        WHERE UPPER(p.ticker) = ANY(%s)
                          AND (a.entry_date BETWEEN %s AND %s OR a.entry_date + 91 BETWEEN %s AND %s)""",
                    (sorted(rel_t), REL_D0, REL_D1, REL_D0, REL_D1))
        for pid, tk, direction, pdate, al, sr, sp, ed in cur.fetchall():
            cd = sbc._d(pdate)
            o = calc13(S13(before[tk]), spy, direction, cd)
            n = calc13(S13(after[tk]), spy, direction, cd)
            if n is None or o == n:
                continue
            stats["13w rows changed"] += 1
            a13.append({"prediction_id": pid, "ticker": tk,
                        "old": json.dumps([float(al), float(sr), float(sp), str(ed)]), "new": json.dumps(n)})

    # --- 13-week rows on bad-bar tickers whose entry or exit day is a bad bar
    if b_used:
        pairs = sorted((t, d) for t, days in b_used.items() for d in days)
        a13rows = {}
        for i in range(0, len(pairs), 2000):
            chunk = pairs[i:i + 2000]
            cur.execute("""SELECT DISTINCT a.prediction_id, UPPER(p.ticker), p.direction, p.prediction_date,
                                  a.alpha_13w, a.stock_return, a.spy_return, a.entry_date
                             FROM unnest(%s::text[], %s::date[]) AS q(tk, d)
                             JOIN predictions p ON UPPER(p.ticker) = q.tk
                             JOIN prediction_alpha_13w a ON a.prediction_id = p.id
                            WHERE a.entry_date BETWEEN q.d - 8 AND q.d + 8
                               OR a.entry_date + %s BETWEEN q.d - 8 AND q.d + 8""",
                        ([t for t, _ in chunk], [d for _, d in chunk], HORIZON))
            for r in cur.fetchall():
                a13rows[r[0]] = r
        done13 = {r["prediction_id"] for r in a13}
        need = defaultdict(list)
        for pid, tk, direction, pdate, al, sr, sp, ed in a13rows.values():
            if pid not in done13:
                need[tk].append(sbc._d(pdate))
        if need:
            d0 = min(min(v) for v in need.values()) - timedelta(days=10)
            d1 = max(max(v) for v in need.values()) + timedelta(days=HORIZON + 15)
            cur.execute("SELECT bar_date, close FROM price_bars WHERE ticker = 'SPY' AND bar_date BETWEEN %s AND %s",
                        (d0, d1))
            spy13 = S13({d: float(c) for d, c in cur.fetchall()})
            full = {}
            for tk, days in need.items():
                cur.execute("""SELECT bar_date, close FROM price_bars WHERE ticker = %s
                                  AND bar_date BETWEEN %s AND %s""",
                            (tk, min(days) - timedelta(days=10), max(days) + timedelta(days=HORIZON + 15)))
                full[tk] = {d: float(c) for d, c in cur.fetchall()}
            for pid, tk, direction, pdate, al, sr, sp, ed in sorted(a13rows.values()):
                if pid in done13:
                    continue
                cd = sbc._d(pdate)
                o = calc13(S13(full[tk]), spy13, direction, cd)
                n = calc13(S13({d: c for d, c in full[tk].items() if d not in b_used[tk]}), spy13, direction, cd)
                if n is None or o == n:
                    continue
                stats["13w rows changed (bad bars)"] += 1
                a13.append({"prediction_id": pid, "ticker": tk,
                            "old": json.dumps([float(al), float(sr), float(sp), str(ed)]), "new": json.dumps(n)})

    calls.sort(key=lambda r: r["id"])
    bars_plan.sort(key=lambda r: (r["ticker"], str(r["to"]), r["action"]))
    a13.sort(key=lambda r: r["prediction_id"])
    held.sort(key=lambda r: r["id"])
    meta = {"held_for_hand_check": len(held),"stats": dict(sorted(stats.items())),
            "flips": dict(Counter(f"{r['kind']}: {r['old_outcome']}->{r['new_outcome']}" for r in calls
                                  if r["class"] == "verdict changes").most_common()),
            "by_source": dict(sorted(Counter(f"{r['source_type'] or '?'}: {r['class']}" for r in calls).items())),
            "bars": dict(Counter(r["action"] for r in bars_plan)), "calls": len(calls), "alpha13w": len(a13),
            "noise_gauge_scored_after_close": dict(noise)}
    return bars_plan, calls, a13, held, meta


def plan_paths(out):
    return [os.path.join(out, n) for n in ("bars_plan.csv", "calls_plan.csv", "alpha13w_plan.csv", "held_calls.csv")]


def write_plan(out, bars_plan, calls, a13, held, meta):
    os.makedirs(out, exist_ok=True)
    for path, cols, rows in zip(plan_paths(out), (BARS_COLS, CALLS_COLS, A13_COLS, HELD_COLS),
                                (bars_plan, calls, a13, held)):
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
            w.writeheader()
            for r in rows:
                w.writerow({k: _fmt(r[k]) for k in cols})
    sha = sha_of(plan_paths(out))
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(dict(meta, plan_sha=sha, built_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
                  f, indent=1, default=str)
    return sha


def read_plan(out):
    res = []
    for path in plan_paths(out)[:3]:
        with open(path) as f:
            res.append(list(csv.DictReader(f)))
    return res


def load_skip(path):
    if not path:
        return frozenset()
    ids = set()
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                if not line.isdigit():
                    raise SystemExit(f"{path}: not a prediction id: {line!r}")
                ids.add(int(line))
    print(f"skip-ids file: {len(ids)} ids left to another plan", flush=True)
    return frozenset(ids)


def check_inputs(a):
    relabel = sbc.load_relabel(a.relabel)
    bad = load_bad(a.bad_bars, set(a.bad_strength.split(",")))
    a.skip = load_skip(a.skip_ids)
    _fns()
    print("files: relabel, bad-bars and skip-ids read and checked; code imports ok", flush=True)
    return relabel, bad


def readonly_plan(relabel, bad=None, skip_ids=frozenset()):
    con = sbc.connect()
    try:
        cur = con.cursor()
        cur.execute("SELECT 1")
        sbc.check_columns(cur)
        return build_plan(con, relabel, bad, skip_ids)
    finally:
        con.rollback()
        con.close()


# ----------------------------------------------------------------- commands
def cmd_plan(a):
    relabel, bad = check_inputs(a)
    if a.files_only:
        print("files-only: no database connection made.", flush=True)
        return
    if a.check_connection:
        con = sbc.connect()
        cur = con.cursor()
        cur.execute("SELECT 1")
        sbc.check_columns(cur)
        con.rollback()
        con.close()
        print("check-connection: read-only connection ok, SELECT 1 ok, columns present; no rows read.", flush=True)
        return
    bars_plan, calls, a13, held, meta = readonly_plan(relabel, bad, a.skip)
    sha = write_plan(a.out, bars_plan, calls, a13, held, meta)
    print(json.dumps(meta, indent=1, default=str))
    print(f"PLAN_SHA256 {sha}")


def _write_con():
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url or ".railway.internal" in url:
        raise SystemExit("need the public database address (railway run -s Postgres)")
    con = psycopg2.connect(url)
    con.set_session(readonly=False, autocommit=False)
    con.cursor().execute("SET statement_timeout = '600s'")
    return con


def _temp(cur, name, cols, rows):
    import psycopg2.extras
    cur.execute(f"CREATE TEMP TABLE {name} ({cols}) ON COMMIT DROP")
    if rows:
        psycopg2.extras.execute_values(cur, f"INSERT INTO {name} VALUES %s", rows, page_size=5000)


def cmd_apply(a):
    import psycopg2.extras
    relabel, bad = check_inputs(a)
    sha_file = sha_of(plan_paths(a.out))
    if sha_file != a.confirm:
        raise SystemExit(f"REFUSED: plan files sha {sha_file} != --confirm {a.confirm}")
    b2, c2, a2, h2, m2 = readonly_plan(relabel, bad, a.skip)
    drift = a.out.rstrip("/") + "_recheck"
    sha_now = write_plan(drift, b2, c2, a2, h2, m2)
    if sha_now != a.confirm:
        raise SystemExit(f"REFUSED: the database changed since the plan (now {sha_now}); see {drift}/summary.json")
    bars, calls, a13 = read_plan(a.out)
    flips = sum(1 for r in calls if r["class"] == "verdict changes")
    for name, have, cap in (("calls", len(calls), a.max_calls), ("verdict changes", flips, a.max_flips),
                            ("bars", len(bars), a.max_bars)):
        if cap is not None and have > cap:
            raise SystemExit(f"REFUSED: plan has {have} {name}, above the approved limit {cap}; nothing written")
    print(f"re-plan matches ({sha_now}): bars {len(bars)}, calls {len(calls)}, 13w {len(a13)}", flush=True)
    if not a.apply:
        print("DRY RUN: nothing written (add --apply --approved-by <id>)")
        return
    if not a.approved_by:
        raise SystemExit("REFUSED: --approved-by <message id of Nimrod's typed approval> is required")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    print(f"apply start {stamp}, plan {a.confirm}, approved by {a.approved_by}", flush=True)
    con = _write_con()
    cur = con.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    bk = {"stamp": stamp, "plan_sha": a.confirm, "approved_by": a.approved_by, "bars_plan": bars,
          "predictions": [], "price_bars": [], "excluded": [], "alpha13w": []}
    try:
        ids = [int(r["id"]) for r in calls]
        cur.execute("""SELECT id, outcome, actual_return, alpha, entry_price, evaluation_summary
                         FROM predictions WHERE id = ANY(%s) ORDER BY id""", (ids,))
        bk["predictions"] = [dict(r) for r in cur.fetchall()]
        keys = sorted({(r["ticker"], r["from"]) for r in bars} | {(r["ticker"], r["to"]) for r in bars})
        _temp(cur, "_k", "ticker text, bar_date date", keys)
        cur.execute("""SELECT b.ticker, b.bar_date::text AS bar_date, b.open, b.high, b.low, b.close, b.volume,
                              b.adj_close, b.source, b.fetched_at::text AS fetched_at
                         FROM price_bars b JOIN _k USING (ticker, bar_date) ORDER BY 1, 2""")
        bk["price_bars"] = [dict(r) for r in cur.fetchall()]
        _temp(cur, "_kr", "ticker text, bar_date date",
              [(r["ticker"], r["from"]) for r in bars if r["action"] == "restore"])
        cur.execute("""SELECT e.ticker, e.bar_date::text AS bar_date, e.reason
                         FROM price_bars_excluded e JOIN _kr USING (ticker, bar_date) ORDER BY 1, 2""")
        bk["excluded"] = [dict(r) for r in cur.fetchall()]
        aids = [int(r["prediction_id"]) for r in a13]
        cur.execute("""SELECT prediction_id, alpha_13w, stock_return, spy_return, entry_date::text AS entry_date,
                              window_close::text AS window_close
                         FROM prediction_alpha_13w WHERE prediction_id = ANY(%s) ORDER BY 1""", (aids,))
        bk["alpha13w"] = [dict(r) for r in cur.fetchall()]
        bpath = os.path.join(a.out, f"backup_{stamp}.json.gz")
        with gzip.open(bpath, "wt") as f:
            json.dump(bk, f, default=str)
        print(f"backup written: {bpath} (predictions {len(bk['predictions'])}, bars {len(bk['price_bars'])}, "
              f"excluded {len(bk['excluded'])}, 13w {len(bk['alpha13w'])})", flush=True)

        # bad bars: copied to price_bars_excluded, then taken out of price_bars
        ex = [(r["ticker"], r["from"], float(r["close"])) for r in bars if r["action"] == "exclude"]
        _temp(cur, "_exb", "ticker text, d date, c numeric", ex)
        cur.execute("""INSERT INTO price_bars_excluded (ticker, bar_date, open, high, low, close, volume, adj_close,
                                                         source, fetched_at, reason, plan_sha)
                       SELECT b.ticker, b.bar_date, b.open, b.high, b.low, b.close, b.volume, b.adj_close, b.source,
                              b.fetched_at, %s, %s
                         FROM price_bars b JOIN _exb x
                           ON x.ticker = b.ticker AND x.d = b.bar_date AND abs(b.close - x.c) <= 0.0001""",
                    (f"{REASON_TAG}: one-day spike bar (bad row)", a.confirm))
        if cur.rowcount != len(ex):
            raise RuntimeError(f"excludes copied: {cur.rowcount} rows, {len(ex)} planned")
        cur.execute("""DELETE FROM price_bars b USING _exb x
                        WHERE x.ticker = b.ticker AND x.d = b.bar_date AND abs(b.close - x.c) <= 0.0001""")
        if cur.rowcount != len(ex):
            raise RuntimeError(f"excludes taken out: {cur.rowcount} rows, {len(ex)} planned")

        # bars: moves one target day at a time, oldest first, so a chain of
        # one-day moves never hits the primary key; then the restores
        mv = [r for r in bars if r["action"] == "move"]
        for day in sorted({r["to"] for r in mv}):
            part = [(r["ticker"], r["from"], r["to"], float(r["close"])) for r in mv if r["to"] == day]
            cur.execute("DROP TABLE IF EXISTS _mv")
            _temp(cur, "_mv", "ticker text, f date, t date, c numeric", part)
            cur.execute("""UPDATE price_bars b SET bar_date = m.t FROM _mv m
                            WHERE b.ticker = m.ticker AND b.bar_date = m.f AND abs(b.close - m.c) <= 0.0001""")
            if cur.rowcount != len(part):
                raise RuntimeError(f"moves to {day}: {cur.rowcount} rows matched, {len(part)} planned")
        rs = [(r["ticker"], r["from"], r["to"], float(r["close"])) for r in bars if r["action"] == "restore"]
        _temp(cur, "_rs", "ticker text, f date, t date, c numeric", rs)
        cur.execute("""INSERT INTO price_bars (ticker, bar_date, open, high, low, close, volume, adj_close, source, fetched_at)
                       SELECT e.ticker, r.t, e.open, e.high, e.low, e.close, e.volume, e.adj_close, e.source, COALESCE(e.fetched_at, NOW())
                         FROM price_bars_excluded e JOIN _rs r
                           ON r.ticker = e.ticker AND r.f = e.bar_date AND abs(e.close - r.c) <= 0.0001""")
        if cur.rowcount != len(rs):
            raise RuntimeError(f"restores: {cur.rowcount} rows, {len(rs)} planned")
        cur.execute("""UPDATE price_bars_excluded e
                          SET reason = e.reason || ' | restored to ' || r.t::text || ' by ' || %s || ' ' || %s
                         FROM _rs r WHERE r.ticker = e.ticker AND r.f = e.bar_date""", (REASON_TAG, a.confirm[:12]))

        sc = [(int(r["id"]), r["new_outcome"], float(r["new_return"]),
               float(r["new_alpha"]) if r["new_alpha"] else None, float(r["new_entry"]), r["new_summary"])
              for r in calls if r["kind"] != "pending entry"]
        psycopg2.extras.execute_values(cur, """
            UPDATE predictions p SET outcome = v.o, actual_return = v.r::float, alpha = v.a::float,
                   entry_price = v.e::float, evaluation_summary = v.s
              FROM (VALUES %s) AS v(id, o, r, a, e, s) WHERE p.id = v.id AND p.outcome IN ('hit','near','miss')""",
            sc, page_size=1000)
        pe = [(int(r["id"]), float(r["new_entry"])) for r in calls if r["kind"] == "pending entry"]
        psycopg2.extras.execute_values(cur, """
            UPDATE predictions p SET entry_price = v.e::float FROM (VALUES %s) AS v(id, e)
             WHERE p.id = v.id AND p.outcome NOT IN ('hit','near','miss')""", pe, page_size=1000)
        av = [(int(r["prediction_id"]), *json.loads(r["new"])) for r in a13]
        psycopg2.extras.execute_values(cur, """
            UPDATE prediction_alpha_13w a SET alpha_13w = v.al::real, stock_return = v.sr::real,
                   spy_return = v.sp::real, entry_date = v.ed::date, window_close = v.ed::date + 91
              FROM (VALUES %s) AS v(id, al, sr, sp, ed) WHERE a.prediction_id = v.id""", av, page_size=1000)
        # after-checks inside the transaction
        mr = [r for r in bars if r["action"] != "exclude"]
        _temp(cur, "_bk", "ticker text, bar_date date, c numeric",
              [(r["ticker"], r["to"], float(r["close"])) for r in mr])
        cur.execute("""SELECT COUNT(*) AS n FROM _bk k JOIN price_bars b
                           ON b.ticker = k.ticker AND b.bar_date = k.bar_date AND abs(b.close - k.c) <= 0.0001""")
        if cur.fetchone()["n"] != len(mr):
            raise RuntimeError("after-check: not every planned bar sits on its new day")
        cur.execute("""SELECT COUNT(*) AS n FROM _exb x JOIN price_bars b ON b.ticker = x.ticker AND b.bar_date = x.d""")
        if cur.fetchone()["n"]:
            raise RuntimeError("after-check: an excluded bad bar is still in price_bars")
        cur.execute("""SELECT COUNT(*) AS n FROM _exb x JOIN price_bars_excluded e
                           ON e.ticker = x.ticker AND e.bar_date = x.d AND e.plan_sha = %s""", (a.confirm,))
        if cur.fetchone()["n"] != len(ex):
            raise RuntimeError("after-check: not every bad bar is in price_bars_excluded")
        _temp(cur, "_chk", "id bigint, o text, e float", [(int(r["id"]), r["new_outcome"], float(r["new_entry"]))
                                                           for r in calls])
        cur.execute("""SELECT COUNT(*) AS n FROM _chk c JOIN predictions p ON p.id = c.id
                        WHERE p.outcome IS DISTINCT FROM c.o OR abs(p.entry_price - c.e) > 1e-6""")
        bad = cur.fetchone()["n"]
        if bad:
            raise RuntimeError(f"after-check: {bad} planned calls do not hold their new values")
        con.commit()
    except BaseException:
        con.rollback()
        con.close()
        raise
    con.close()
    print(f"APPLIED {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} (calls {len(calls)}, "
          f"bars {len(bars)}, 13w {len(a13)}).")
    print(f"undo: python3 scripts/{os.path.basename(__file__)} undo {bpath} --confirm-undo --approved-by <id> --apply")


def cmd_undo(a):
    import psycopg2.extras
    with gzip.open(a.backup, "rt") as f:
        bk = json.load(f)
    bars = bk["bars_plan"]
    print(f"backup {a.backup} (plan {bk['plan_sha'][:12]}): predictions {len(bk['predictions'])}, "
          f"bar moves/restores {len(bars)}, 13w {len(bk['alpha13w'])}")
    if not (a.apply and a.confirm_undo and a.approved_by):
        print("DRY RUN: nothing written (needs --confirm-undo --approved-by <id> --apply)")
        return
    con = _write_con()
    cur = con.cursor()
    try:
        # restores: the copy put into price_bars goes (the original never left
        # price_bars_excluded); its reason goes back to the backup's text
        rs = [(r["ticker"], r["from"], r["to"]) for r in bars if r["action"] == "restore"]
        _temp(cur, "_rs", "ticker text, f date, t date", rs)
        cur.execute("DELETE FROM price_bars b USING _rs r WHERE b.ticker = r.ticker AND b.bar_date = r.t")
        if cur.rowcount != len(rs):
            raise RuntimeError(f"undo restores: {cur.rowcount} rows, {len(rs)} expected")
        _temp(cur, "_ex", "ticker text, bar_date date, reason text",
              [(e["ticker"], e["bar_date"], e["reason"]) for e in bk["excluded"]])
        cur.execute("""UPDATE price_bars_excluded e SET reason = x.reason FROM _ex x
                        WHERE e.ticker = x.ticker AND e.bar_date = x.bar_date""")
        # bad bars: back into price_bars from the backup; the copy this plan put
        # into price_bars_excluded goes
        exk = {(r["ticker"], r["from"]) for r in bars if r["action"] == "exclude"}
        exrows = [b for b in bk["price_bars"] if (b["ticker"], b["bar_date"]) in exk]
        if len(exrows) != len(exk):
            raise RuntimeError(f"undo excludes: backup holds {len(exrows)} of {len(exk)} bars")
        psycopg2.extras.execute_values(cur, """
            INSERT INTO price_bars (ticker, bar_date, open, high, low, close, volume, adj_close, source, fetched_at)
            SELECT v.t, v.d::date, v.o::numeric, v.h::numeric, v.l::numeric, v.c::numeric, v.vol::bigint,
                   v.ac::numeric, v.src, v.fa::timestamptz FROM (VALUES %s) AS v(t, d, o, h, l, c, vol, ac, src, fa)""",
            [(b["ticker"], b["bar_date"], b["open"], b["high"], b["low"], b["close"], b["volume"], b["adj_close"],
              b["source"], b["fetched_at"]) for b in exrows], page_size=1000)
        _temp(cur, "_exu", "ticker text, d date", sorted(exk))
        cur.execute("""DELETE FROM price_bars_excluded e USING _exu x
                        WHERE e.ticker = x.ticker AND e.bar_date = x.d AND e.plan_sha = %s""", (bk["plan_sha"],))
        if cur.rowcount != len(exk):
            raise RuntimeError(f"undo excludes: {cur.rowcount} copies removed, {len(exk)} expected")
        # moves back, newest original day first
        mv = [r for r in bars if r["action"] == "move"]
        for day in sorted({r["from"] for r in mv}, reverse=True):
            part = [(r["ticker"], r["from"], r["to"]) for r in mv if r["from"] == day]
            cur.execute("DROP TABLE IF EXISTS _mv")
            _temp(cur, "_mv", "ticker text, f date, t date", part)
            cur.execute("UPDATE price_bars b SET bar_date = m.f FROM _mv m WHERE b.ticker = m.ticker AND b.bar_date = m.t")
            if cur.rowcount != len(part):
                raise RuntimeError(f"undo moves from {day}: {cur.rowcount} rows, {len(part)} expected")
        psycopg2.extras.execute_values(cur, """
            UPDATE predictions p SET outcome = v.o, actual_return = v.r::float, alpha = v.a::float,
                   entry_price = v.e::float, evaluation_summary = v.s
              FROM (VALUES %s) AS v(id, o, r, a, e, s) WHERE p.id = v.id""",
            [(r["id"], r["outcome"], r["actual_return"], r["alpha"], r["entry_price"], r["evaluation_summary"])
             for r in bk["predictions"]], page_size=1000)
        psycopg2.extras.execute_values(cur, """
            UPDATE prediction_alpha_13w a SET alpha_13w = v.al::real, stock_return = v.sr::real,
                   spy_return = v.sp::real, entry_date = v.ed::date, window_close = v.wc::date
              FROM (VALUES %s) AS v(id, al, sr, sp, ed, wc) WHERE a.prediction_id = v.id""",
            [(r["prediction_id"], r["alpha_13w"], r["stock_return"], r["spy_return"], r["entry_date"],
              r["window_close"]) for r in bk["alpha13w"]], page_size=1000)
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    print(f"UNDONE {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("plan")
    p.add_argument("out")
    p.add_argument("--relabel", required=True)
    p.add_argument("--bad-bars", help="bad_bars.csv from scripts/bad_bar_candidates_files.py")
    p.add_argument("--bad-strength", default="source,extreme")
    p.add_argument("--skip-ids", help="file of prediction ids another plan writes; left untouched here")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--files-only", action="store_true")
    g.add_argument("--check-connection", action="store_true")
    p = sp.add_parser("apply")
    p.add_argument("out")
    p.add_argument("--relabel", required=True)
    p.add_argument("--bad-bars", help="the same bad_bars.csv the plan used")
    p.add_argument("--bad-strength", default="source,extreme")
    p.add_argument("--skip-ids", help="file of prediction ids another plan writes; left untouched here")
    p.add_argument("--confirm", required=True)
    p.add_argument("--max-calls", type=int, help="refuse if the plan changes more calls than this")
    p.add_argument("--max-flips", type=int, help="refuse if more verdicts change than this")
    p.add_argument("--max-bars", type=int, help="refuse if more bars move than this")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--approved-by")
    p = sp.add_parser("undo")
    p.add_argument("backup")
    p.add_argument("--confirm-undo", action="store_true")
    p.add_argument("--approved-by")
    p.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    {"plan": cmd_plan, "apply": cmd_apply, "undo": cmd_undo}[a.cmd](a)


if __name__ == "__main__":
    main()
