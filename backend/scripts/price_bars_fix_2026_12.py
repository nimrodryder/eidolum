#!/usr/bin/env python3
"""Repair the December 2026 price_bars date shift, and re-score what used it.

What went wrong (2026-12-25): jobs/price_bars_daily_increment.py took each
bar's date from Massive's `t` (end of the aggregate window) read in UTC, so a
day's bars could land on the next calendar day: Friday's close on Saturday,
each weekday holding the previous day's close, Mondays missing. Verdicts,
returns, entry prices and 13-week rows built from those bars are off.

DRY RUN BY DEFAULT. Nothing is written without --apply AND the plan's sha AND
the id of Nimrod's typed approval (project rule, eidolum-db-change-safely).

  plan   DIR --grouped GDIR --from D --to D
         Reads price_bars and predictions (read-only transaction) and the raw
         Massive grouped-daily files written by q2_massive_raw.py (one per
         requested trading day, so the date is the day we asked for). Writes
         DIR/bars_plan.csv, DIR/rescore_plan.csv, DIR/alpha13w_plan.csv,
         DIR/summary.json, DIR/PLAN_SHA256 (sha of the three plans).
  apply  DIR --confirm SHA --approved-by MSGID [--apply]
         Re-builds the plan from the database as it is now, refuses if its sha
         differs (drift), writes a backup (old values of every row touched),
         then in ONE transaction:
           * non-trading-day bars (weekends, NYSE holidays) in the range are
             MOVED to price_bars_excluded (migration 0032), never dropped;
           * trading-day bars that differ from the feed are updated, missing
             ones inserted (source 'massive_fix_1225');
           * scored calls whose entry or exit bar changed get outcome,
             actual_return, alpha, entry_price, evaluation_summary from the
             live rule (services/verdict_rule.verdict + the evaluator's
             helpers); evaluated_at is kept;
           * pending calls whose stored entry_price is exactly a wrong bar get
             the right close;
           * 13-week rows whose stock or SPY bar changed get recomputed values.
         Without --apply it stops after the drift check and backup preview.
  undo   BACKUP --confirm-undo --approved-by MSGID [--apply]
         Puts every old value back (and moved bars back into price_bars).

Run on the PC:  railway run --service Postgres -- python3 price_bars_fix_2026_12.py plan ...
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import psycopg2  # noqa: E402
import psycopg2.extras  # noqa: E402

from services.price_bars_check import is_trading_day  # noqa: E402
from services.price_bars_holes import refuse_holes  # noqa: E402
from services.price_data_epoch import bump_cursor  # noqa: E402

FIX_SOURCE = "massive_fix_1225"
SCORED = ("hit", "near", "miss")
TOL = 1e-6
HORIZON = 91
MAX_ABS_STOCK_RETURN = 2.0


# ---------------------------------------------------------------- helpers

def _connect(readonly: bool):
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ["DATABASE_URL"]
    con = psycopg2.connect(url)
    con.set_session(readonly=readonly, autocommit=False)
    cur = con.cursor()
    cur.execute("SET statement_timeout = '600s'")
    return con


def _f(x):
    return None if x is None else float(x)


def _d(x) -> date:
    return x if isinstance(x, date) and not isinstance(x, datetime) else (
        x.date() if isinstance(x, datetime) else date.fromisoformat(str(x)[:10]))


def load_grouped(gdir: str, d0: date, d1: date) -> dict:
    """{date: {ticker: (o,h,l,c,v)}} for every trading day in range with a file."""
    out = {}
    d = d0
    while d <= d1:
        p = os.path.join(gdir, f"grouped_{d.isoformat()}.json.gz")
        if is_trading_day(d) and os.path.exists(p):
            with gzip.open(p, "rt") as f:
                js = json.load(f)
            day = {}
            for r in js.get("results") or []:
                t = (r.get("T") or "").strip().upper()
                if not t or len(t) > 20 or r.get("c") is None or float(r["c"]) <= 0:
                    continue
                day[t] = (_f(r.get("o")), _f(r.get("h")), _f(r.get("l")), float(r["c"]),
                          int(r["v"]) if r.get("v") is not None else None)
            out[d] = day
        d += timedelta(days=1)
    return out


class S:
    """Closes of one ticker, {date: close}, with the evaluator's lookups."""

    def __init__(self, bars: dict):
        self.b = dict(bars)
        self.keys = sorted(self.b)

    def closest(self, day: date, max_days=5):
        # Evaluator _closest_price: exact date first, else nearest within 5
        # days (earlier wins a tie).
        if day in self.b:
            return day, self.b[day]
        best = None
        for k in self.keys:
            g = abs((k - day).days)
            if g <= max_days and (best is None or g < best[0]):
                best = (g, k)
        return (best[1], self.b[best[1]]) if best else (None, None)

    def first_after(self, day: date, within=7):
        for k in self.keys:
            if day < k <= day + timedelta(days=within):
                return k, self.b[k]
        return None, None

    def last_on_or_before(self, day: date, lo_excl: date):
        best = None
        for k in self.keys:
            if lo_excl < k <= day:
                best = k
        return (best, self.b[best]) if best else (None, None)


def sha_of(paths) -> str:
    h = hashlib.sha256()
    for p in paths:
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


# ---------------------------------------------------------------- planning

def build_plan(con, grouped: dict, d0: date, d1: date):
    cur = con.cursor(cursor_factory=psycopg2.extras.DictCursor)

    # 1. bars in the range as stored
    cur.execute("""SELECT ticker, bar_date, open, high, low, close, volume, source
                     FROM price_bars WHERE bar_date BETWEEN %s AND %s""", (d0, d1))
    stored = {(r["ticker"], r["bar_date"]): r for r in cur.fetchall()}

    bars_plan = []   # dicts
    for (t, bd), r in sorted(stored.items()):
        if not is_trading_day(bd):
            bars_plan.append({"action": "move", "ticker": t, "bar_date": bd.isoformat(),
                              "old": [_f(r["open"]), _f(r["high"]), _f(r["low"]), _f(r["close"]),
                                      r["volume"], r["source"]], "new": None})
    # Per-bar scale guard. The feed is split-adjusted as of today, our stored
    # bars are as of the day after each bar. A split since then changes the
    # feed's scale for every earlier day, and writing that would put a fake
    # jump into the series (split_price_scale). The date shift is NOT a scale
    # change: the feed's close for day D is already stored, a day or two later.
    # So a feed bar is written only when
    #   * its close is found among the ticker's stored closes D-1..D+3, or
    #   * it replaces a provisional row ('live' quote, 'live_eval') within 20%,
    #   * or (insert) the nearest stored close within 5 days is within 20%,
    #     or the ticker has no stored close within 5 days at all,
    #   * or (update) the stored close on that date is within 20%. Needed
    #     because after 12-12 the job skipped every other day (its "last day
    #     fetched" was the shifted date), so the true close of 12-15, 12-17,
    #     12-22, 12-24 was never stored anywhere and cannot be found exactly;
    #     the stored row there holds the day before (plan 3 held 49k bars).
    # A split moves the scale by far more than 20%. If ANY bar of a ticker is
    # held, every feed bar of that ticker is held, so a series never mixes
    # two scales. Weekend rows are still moved. Held bars go to held_bars.csv.
    stored_by_t = defaultdict(dict)
    for (t, bd), r in stored.items():
        stored_by_t[t][bd] = _f(r["close"])
    # neighbours outside the range too (for the first/last days)
    cur.execute("""SELECT ticker, bar_date, close FROM price_bars
                    WHERE bar_date BETWEEN %s AND %s AND bar_date NOT BETWEEN %s AND %s""",
                (d0 - timedelta(days=6), d1 + timedelta(days=6), d0, d1))
    for t, bd, c in cur.fetchall():
        stored_by_t[t][bd] = float(c)

    def _found(t, bd, c):
        st = stored_by_t.get(t) or {}
        for k in range(-1, 4):
            oc = st.get(bd + timedelta(days=k))
            if oc is not None and abs(oc - c) <= max(0.0001, 0.00005 * c):
                return True
        return False

    def _nearest(t, bd):
        st = stored_by_t.get(t) or {}
        for g in range(1, 6):
            for k in (-g, g):
                if bd + timedelta(days=k) in st:
                    return st[bd + timedelta(days=k)]
        return None

    held_bars = []
    for bd, day in sorted(grouped.items()):
        for t, (o, h, l, c, v) in day.items():
            # price_bars is NUMERIC(14,4); the feed has 5 decimals. Compare and
            # write at the stored precision, or a re-plan after apply shows
            # sub-cent "updates" on penny warrants (25 Dec after-check: 253).
            o, h, l, c = (None if x is None else round(float(x), 4) for x in (o, h, l, c))
            r = stored.get((t, bd))
            new = [o, h, l, c, v, FIX_SOURCE]
            if r is None:
                ok = _found(t, bd, c)
                if not ok:
                    nb = _nearest(t, bd)
                    ok = nb is None or 0.8 <= c / nb <= 1.25
                if ok:
                    bars_plan.append({"action": "insert", "ticker": t, "bar_date": bd.isoformat(),
                                      "old": None, "new": new})
                else:
                    held_bars.append((t, bd.isoformat(), "insert", None, c))
                continue
            oc = _f(r["close"])
            same = abs(oc - c) <= max(TOL, 0.00005 * c) and (
                r["volume"] is None or v is None or int(r["volume"]) == int(v))
            if same:
                continue
            ok = _found(t, bd, c) or (oc is not None and oc > 0 and 0.8 <= c / oc <= 1.25)
            if ok:
                bars_plan.append({"action": "update", "ticker": t, "bar_date": bd.isoformat(),
                                  "old": [_f(r["open"]), _f(r["high"]), _f(r["low"]), oc,
                                          r["volume"], r["source"]],
                                  "new": new})
            else:
                held_bars.append((t, bd.isoformat(), "update", oc, c))
    # whole-ticker hold: no mixed scales inside one series
    held_t = {t for t, *_ in held_bars}
    keep = []
    for b in bars_plan:
        if b["action"] != "move" and b["ticker"] in held_t:
            held_bars.append((b["ticker"], b["bar_date"], b["action"] + "_ticker_held",
                              b["old"][3] if b["old"] else None, b["new"][3]))
        else:
            keep.append(b)
    bars_plan = keep
    split_like = sorted(held_t)
    changed = {(b["ticker"], date.fromisoformat(b["bar_date"])) for b in bars_plan}
    tickers = sorted({t for t, _ in changed} | {"SPY"})

    # 2. full old and new series for affected tickers, wide enough for 13w
    lo = d0 - timedelta(days=HORIZON + 30)
    cur.execute("""SELECT ticker, bar_date, close FROM price_bars
                    WHERE ticker = ANY(%s) AND bar_date BETWEEN %s AND %s""",
                (tickers, lo, d1 + timedelta(days=10)))
    old_ser = defaultdict(dict)
    for t, bd, c in cur.fetchall():
        old_ser[t][bd] = float(c)
    new_ser = {t: dict(v) for t, v in old_ser.items()}
    for b in bars_plan:
        t, bd = b["ticker"], date.fromisoformat(b["bar_date"])
        if t not in new_ser:
            new_ser[t] = {}
        if b["action"] == "move":
            new_ser[t].pop(bd, None)
        else:
            new_ser[t][bd] = b["new"][3]
    O = {t: S(v) for t, v in old_ser.items()}
    N = {t: S(v) for t, v in new_ser.items()}

    # 3. predictions that could have read a changed bar
    from services.verdict_rule import verdict
    from services.eval_caps import bounded_return
    from services.call_alpha import call_alpha
    from jobs.historical_evaluator import _build_summary

    cur.execute("""
        SELECT id, UPPER(ticker) AS tk, direction, target_price, entry_price, prediction_date,
               evaluation_date, window_days, outcome, actual_return, sp500_return, alpha,
               prediction_type, prediction_category, evaluation_summary, sector,
               source_type, verified_by, created_at, evaluated_at
          FROM predictions
         WHERE UPPER(ticker) = ANY(%s)
           AND ((evaluation_date::date BETWEEN %s AND %s) OR (prediction_date::date BETWEEN %s AND %s))
    """, (tickers, d0 - timedelta(days=6), d1 + timedelta(days=6), d0 - timedelta(days=6), d1 + timedelta(days=6)))
    preds = cur.fetchall()

    rescore, not_reproduced, skipped_types = [], 0, defaultdict(int)
    for p in preds:
        t = p["tk"]
        if t not in O:
            continue
        cat = p["prediction_category"] or "ticker_call"
        ptype = p["prediction_type"] or "price_target"
        if cat != "ticker_call" or ptype in ("position_disclosure",) or (p["sector"] or "") == "Crypto":
            skipped_types[f"{cat}/{ptype}"] += 1
            continue
        pdt, edt = _d(p["prediction_date"]), (_d(p["evaluation_date"]) if p["evaluation_date"] else None)
        oe_d, oe = O[t].closest(pdt)
        ne_d, ne = N[t].closest(pdt)
        stored_entry = _f(p["entry_price"])
        row = {"id": p["id"], "ticker": t, "direction": p["direction"], "status": p["outcome"],
               "source_type": p["source_type"] or "", "verified_by": p["verified_by"] or "",
               "created_at": str(p["created_at"])[:19], "evaluated_at": str(p["evaluated_at"])[:19]}

        if p["outcome"] not in SCORED:
            # pending: only fix an entry that IS a wrong bar
            if stored_entry and oe and ne and abs(stored_entry - oe) < 0.005 and abs(oe - ne) >= 0.005:
                row.update(kind="pending_entry", old_entry=stored_entry, new_entry=ne,
                           old_bar_date=str(oe_d), new_bar_date=str(ne_d))
                rescore.append(row)
            continue
        if edt is None:
            continue
        ox_d, ox = O[t].closest(edt)
        nx_d, nx = N[t].closest(edt)
        if ox is None or nx is None:
            continue

        def ref_for(hist):
            ref = stored_entry
            if hist and hist > 0:
                if not ref or ref <= 0 or abs(ref - hist) / hist > 0.02:
                    ref = hist
            return ref

        ref_o, ref_n = ref_for(oe), ref_for(ne)
        if not ref_o or not ref_n:
            continue
        if abs(ref_o - ref_n) < 1e-9 and abs(ox - nx) < 1e-9:
            continue  # nothing this call read has changed
        tgt = _f(p["target_price"])
        out_o, raw_o, _ = verdict(p["direction"], ref_o, ox, tgt, p["window_days"])
        ret_o = bounded_return(-raw_o if p["direction"] == "bearish" else raw_o, p["window_days"])
        reproduced = out_o == p["outcome"] and p["actual_return"] is not None and abs(ret_o - float(p["actual_return"])) <= 0.05
        out_n, raw_n, tused = verdict(p["direction"], ref_n, nx, tgt, p["window_days"])
        ret_n = bounded_return(-raw_n if p["direction"] == "bearish" else raw_n, p["window_days"])
        spy = _f(p["sp500_return"])
        alpha_n = call_alpha(p["direction"], ret_n, spy) if spy is not None else _f(p["alpha"])
        row.update(kind="scored" if reproduced else "held_not_reproduced", reproduced=bool(reproduced),
                   old_calc_outcome=out_o, old_calc_return=ret_o, old_calc_entry=ref_o, old_calc_exit=ox,
                   old_outcome=p["outcome"], new_outcome=out_n,
                   old_return=_f(p["actual_return"]), new_return=ret_n,
                   old_alpha=_f(p["alpha"]), new_alpha=alpha_n,
                   old_entry=stored_entry, new_entry=ref_n,
                   old_exit=ox, new_exit=nx, old_exit_date=str(ox_d), new_exit_date=str(nx_d),
                   new_summary=_build_summary(t, p["direction"], out_n, ref_n, nx, tused, ret_n),
                   old_summary=p["evaluation_summary"])
        if not reproduced:
            not_reproduced += 1
        elif ne_d is not None and ne_d == nx_d:
            # entry and exit now read the same bar (call made and checked on
            # the same day, or a weekend call): a person decides
            row["kind"] = "held_hand_check"; row["hold_reason"] = "entry bar == exit bar"
        elif p["actual_return"] is not None and abs(ret_n - float(p["actual_return"])) > 25:
            row["kind"] = "held_hand_check"; row["hold_reason"] = "return moves > 25 pts"
        rescore.append(row)

    # A held ticker keeps its old bars (only weekend rows move), so its calls
    # are not re-scored here: they wait for the same hand step as the bars.
    for row in rescore:
        if row["ticker"] in held_t:
            row["hold_reason"] = f"ticker held ({row['kind']})"
            row["kind"] = "held_ticker"

    # 4. 13-week rows touching a changed bar
    cur.execute("""
        SELECT a.prediction_id, a.forecaster_id, a.alpha_13w, a.stock_return, a.spy_return,
               a.entry_date, a.window_close, UPPER(p.ticker) AS tk, p.direction, p.prediction_date
          FROM prediction_alpha_13w a JOIN predictions p ON p.id = a.prediction_id
         WHERE UPPER(p.ticker) = ANY(%s)
           AND (a.entry_date BETWEEN %s AND %s OR a.entry_date + 91 BETWEEN %s AND %s
                OR a.entry_date BETWEEN %s AND %s)
    """, (tickers, d0 - timedelta(days=7), d1 + timedelta(days=7), d0 - timedelta(days=7),
          d1 + timedelta(days=7), d0 - timedelta(days=HORIZON + 7), d1))
    a13, held_13w = [], 0
    spyO, spyN = O.get("SPY"), N.get("SPY")
    for r in cur.fetchall():
        t = r["tk"]
        if t not in N or spyN is None:
            continue
        sgn = 1 if r["direction"] == "bullish" else -1
        cd = _d(r["prediction_date"])

        def calc(ser, spy):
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
            return (round(sgn * ((x / e - 1) - (sx / se - 1)) * 100, 2), round((x / e - 1) * 100, 2),
                    round((sx / se - 1) * 100, 2), e_d)

        o, n = calc(O[t], spyO), calc(N[t], spyN)
        if n is None or o == n:
            continue
        if t in held_t:
            held_13w += 1
            continue
        a13.append({"prediction_id": r["prediction_id"], "ticker": t,
                    "stored": [float(r["alpha_13w"]), float(r["stock_return"]), float(r["spy_return"]), str(r["entry_date"])],
                    "old_calc": list(o[:3]) + [str(o[3])] if o else None,
                    "new": list(n[:3]) + [str(n[3])]})

    summary = {
        "range": [d0.isoformat(), d1.isoformat()],
        "grouped_days": len(grouped),
        "bars": {k: sum(1 for b in bars_plan if b["action"] == k) for k in ("move", "update", "insert")},
        "bars_tickers": len({b["ticker"] for b in bars_plan}),
        "held_bar_tickers": split_like[:200],
        "held_tickers": len(split_like),
        "bars_by_source_updated": _count(b["old"][5] for b in bars_plan if b["action"] in ("update", "move")),
        "scored_changed": sum(1 for r in rescore if r["kind"] == "scored"),
        "held_not_reproduced": sum(1 for r in rescore if r["kind"] == "held_not_reproduced"),
        "held_hand_check": sum(1 for r in rescore if r["kind"] == "held_hand_check"),
        "held_bars": len(held_bars),
        "held_outcome_flips": _count(f"{r['old_outcome']}->{r['new_outcome']}" for r in rescore
                                     if r["kind"] == "held_not_reproduced" and r["old_outcome"] != r["new_outcome"]),
        "scored_outcome_flips": _count(f"{r['old_outcome']}->{r['new_outcome']}" for r in rescore
                                       if r["kind"] == "scored" and r["old_outcome"] != r["new_outcome"]),
        "scored_not_reproduced_by_old_bars": not_reproduced,
        "pending_entry_fixed": sum(1 for r in rescore if r["kind"] == "pending_entry"),
        "skipped_types": dict(skipped_types),
        "alpha13w_changed": len(a13),
        "held_ticker_calls": sum(1 for r in rescore if r["kind"] == "held_ticker"),
        "held_ticker_13w": held_13w,
    }
    summary["_held_bars"] = held_bars
    return bars_plan, rescore, a13, summary


def _count(it):
    c = defaultdict(int)
    for x in it:
        c[str(x)] += 1
    return dict(sorted(c.items(), key=lambda kv: -kv[1]))


def write_plan(out: str, bars_plan, rescore, a13, summary) -> str:
    os.makedirs(out, exist_ok=True)
    p1, p2, p3 = (os.path.join(out, n) for n in ("bars_plan.csv", "rescore_plan.csv", "alpha13w_plan.csv"))
    with open(p1, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["action", "ticker", "bar_date", "old", "new"])
        for b in sorted(bars_plan, key=lambda b: (b["ticker"], b["bar_date"], b["action"])):
            w.writerow([b["action"], b["ticker"], b["bar_date"], json.dumps(b["old"]), json.dumps(b["new"])])
    keys = ["id", "kind", "ticker", "direction", "status", "source_type", "verified_by", "created_at",
            "evaluated_at", "reproduced", "old_calc_outcome", "old_calc_return", "old_calc_entry",
            "old_calc_exit", "hold_reason", "old_outcome", "new_outcome",
            "old_return", "new_return", "old_alpha", "new_alpha", "old_entry", "new_entry",
            "old_exit", "new_exit", "old_exit_date", "new_exit_date", "old_bar_date", "new_bar_date",
            "new_summary"]
    with open(p2, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rescore, key=lambda r: r["id"]):
            w.writerow(r)
    with open(p3, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["prediction_id", "ticker", "stored", "old_calc", "new"])
        for r in sorted(a13, key=lambda r: r["prediction_id"]):
            w.writerow([r["prediction_id"], r["ticker"], json.dumps(r["stored"]), json.dumps(r["old_calc"]), json.dumps(r["new"])])
    held = summary.pop("_held_bars", [])
    with open(os.path.join(out, "held_bars.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ticker", "bar_date", "action", "stored_close", "feed_close"])
        w.writerows(held)
    sha = sha_of([p1, p2, p3])
    summary["plan_sha256"] = sha
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    with open(os.path.join(out, "PLAN_SHA256"), "w") as f:
        f.write(sha + "\n")
    return sha


# ---------------------------------------------------------------- apply / undo

def _read_plan(out: str):
    bars, resc, a13 = [], [], []
    with open(os.path.join(out, "bars_plan.csv")) as f:
        for r in csv.DictReader(f):
            bars.append({"action": r["action"], "ticker": r["ticker"], "bar_date": r["bar_date"],
                         "old": json.loads(r["old"]), "new": json.loads(r["new"])})
    with open(os.path.join(out, "rescore_plan.csv")) as f:
        resc = list(csv.DictReader(f))
    with open(os.path.join(out, "alpha13w_plan.csv")) as f:
        for r in csv.DictReader(f):
            a13.append({"prediction_id": int(r["prediction_id"]), "new": json.loads(r["new"])})
    with open(os.path.join(out, "summary.json")) as f:
        meta = json.load(f)
    return bars, resc, a13, meta


def cmd_apply(args):
    bars, resc, a13, meta = _read_plan(args.dir)
    sha_file = sha_of([os.path.join(args.dir, n) for n in ("bars_plan.csv", "rescore_plan.csv", "alpha13w_plan.csv")])
    if sha_file != args.confirm:
        sys.exit(f"REFUSED: plan files sha {sha_file} != --confirm {args.confirm}")
    # Drift check: rebuild from the database as it is now.
    d0, d1 = (date.fromisoformat(x) for x in meta["range"])
    con = _connect(readonly=True)
    grouped = load_grouped(args.grouped, d0, d1)
    b2, r2, a2, s2 = build_plan(con, grouped, d0, d1)
    con.rollback(); con.close()
    tmp = args.dir.rstrip("/") + "_drift"
    sha_now = write_plan(tmp, b2, r2, a2, s2)
    if sha_now != args.confirm:
        sys.exit(f"REFUSED: database changed since the plan (now {sha_now}); see {tmp}/summary.json")
    print(f"drift check OK ({sha_now}); bars {meta['bars']}, scored {meta['scored_changed']}, "
          f"pending entries {meta['pending_entry_fixed']}, 13w {meta['alpha13w_changed']}")
    if not args.apply:
        print("DRY RUN: nothing written (add --apply)")
        return
    if not args.approved_by:
        sys.exit("REFUSED: --approved-by <message id of Nimrod's typed approval> is required")

    con = _connect(readonly=False)
    cur = con.cursor(cursor_factory=psycopg2.extras.DictCursor)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    backup = {"stamp": stamp, "plan_sha": args.confirm, "approved_by": args.approved_by,
              "bars": [], "predictions": [], "alpha13w": []}
    keys_bars = [(b["ticker"], b["bar_date"]) for b in bars]
    if keys_bars:
        cur.execute("CREATE TEMP TABLE _plan_keys (ticker text, bar_date date)")
        psycopg2.extras.execute_values(cur, "INSERT INTO _plan_keys VALUES %s", keys_bars, page_size=5000)
        cur.execute("""SELECT b.ticker, b.bar_date::text AS bar_date, b.open, b.high, b.low, b.close, b.volume,
                              b.adj_close, b.source, b.fetched_at::text AS fetched_at
                         FROM price_bars b JOIN _plan_keys k ON k.ticker = b.ticker AND k.bar_date = b.bar_date""")
        backup["bars"] = [dict(r) for r in cur.fetchall()]
    ids = [int(r["id"]) for r in resc]
    if ids:
        cur.execute("""SELECT id, outcome, actual_return, alpha, entry_price, evaluation_summary, evaluated_at::text AS evaluated_at
                         FROM predictions WHERE id = ANY(%s)""", (ids,))
        backup["predictions"] = [dict(r) for r in cur.fetchall()]
    aids = [r["prediction_id"] for r in a13]
    if aids:
        cur.execute("""SELECT prediction_id, alpha_13w, stock_return, spy_return, entry_date::text, window_close::text
                         FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)""", (aids,))
        backup["alpha13w"] = [dict(r) for r in cur.fetchall()]
    bpath = os.path.join(args.dir, f"backup_{stamp}.json.gz")
    with gzip.open(bpath, "wt") as f:
        json.dump(backup, f, default=str)
    print(f"backup written: {bpath}")

    try:
        move_dates = sorted({b["bar_date"] for b in bars if b["action"] == "move"})
        for d in move_dates:
            cur.execute("""INSERT INTO price_bars_excluded
                             (ticker, bar_date, open, high, low, close, volume, adj_close, source, fetched_at, reason, plan_sha)
                           SELECT ticker, bar_date, open, high, low, close, volume, adj_close, source, fetched_at,
                                  'not a trading day (2026-12 date shift)', %s
                             FROM price_bars WHERE bar_date = %s""", (args.confirm, d))
            cur.execute("DELETE FROM price_bars WHERE bar_date = %s", (d,))
        rows = [(b["ticker"], b["bar_date"], *b["new"][:5]) for b in bars if b["action"] in ("update", "insert")]
        psycopg2.extras.execute_values(cur, f"""
            INSERT INTO price_bars (ticker, bar_date, open, high, low, close, volume, source)
            SELECT v.t, v.d::date, v.o::numeric, v.h::numeric, v.l::numeric, v.c::numeric, v.v::bigint, '{FIX_SOURCE}'
              FROM (VALUES %s) AS v(t, d, o, h, l, c, v)
            ON CONFLICT (ticker, bar_date) DO UPDATE SET open = EXCLUDED.open, high = EXCLUDED.high,
                low = EXCLUDED.low, close = EXCLUDED.close, volume = EXCLUDED.volume,
                source = EXCLUDED.source, fetched_at = NOW()
        """, rows, page_size=1000)
        sc = [(int(r["id"]), r["new_outcome"], float(r["new_return"]),
               float(r["new_alpha"]) if r["new_alpha"] not in ("", None) else None,
               float(r["new_entry"]), r["new_summary"]) for r in resc if r["kind"] == "scored"]
        psycopg2.extras.execute_values(cur, """
            UPDATE predictions p SET outcome = v.o, actual_return = v.r::float, alpha = v.a::float,
                   entry_price = v.e::float, evaluation_summary = v.s
              FROM (VALUES %s) AS v(id, o, r, a, e, s) WHERE p.id = v.id
        """, sc, page_size=1000)
        pe = [(int(r["id"]), float(r["new_entry"])) for r in resc if r["kind"] == "pending_entry"]
        psycopg2.extras.execute_values(cur, """
            UPDATE predictions p SET entry_price = v.e::float FROM (VALUES %s) AS v(id, e)
             WHERE p.id = v.id AND p.outcome NOT IN ('hit','near','miss')
        """, pe, page_size=1000)
        av = [(r["prediction_id"], r["new"][0], r["new"][1], r["new"][2], r["new"][3]) for r in a13]
        psycopg2.extras.execute_values(cur, """
            UPDATE prediction_alpha_13w a SET alpha_13w = v.al::real, stock_return = v.sr::real,
                   spy_return = v.sp::real, entry_date = v.ed::date, window_close = v.ed::date + 91
              FROM (VALUES %s) AS v(id, al, sr, sp, ed) WHERE a.prediction_id = v.id
        """, av, page_size=1000)
        # moved days are weekends/holidays; stop if any leaves a trading day empty under a call
        cur.execute("SELECT ticker, bar_date FROM price_bars_excluded WHERE plan_sha = %s", (args.confirm,))
        refuse_holes(cur, [(r[0], r[1]) for r in cur.fetchall()])
        bump_cursor(cur, "price_bars_fix_2026_12 apply")
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    print(f"APPLIED. undo: python3 {os.path.basename(__file__)} undo {bpath} --confirm-undo --approved-by <id> --apply")


def cmd_undo(args):
    with gzip.open(args.backup, "rt") as f:
        bk = json.load(f)
    print(f"backup {args.backup}: bars {len(bk['bars'])}, predictions {len(bk['predictions'])}, 13w {len(bk['alpha13w'])}")
    if not (args.apply and args.confirm_undo and args.approved_by):
        print("DRY RUN: nothing written (needs --confirm-undo --approved-by <id> --apply)")
        return
    con = _connect(readonly=False)
    cur = con.cursor()
    try:
        # bars inserted by the fix (no old row) are moved out; old rows go back
        cur.execute("CREATE TEMP TABLE _old_keys (ticker text, bar_date date) ON COMMIT DROP")
        psycopg2.extras.execute_values(cur, "INSERT INTO _old_keys VALUES %s",
                                       [(b["ticker"], b["bar_date"]) for b in bk["bars"]], page_size=5000)
        cur.execute("""INSERT INTO price_bars_excluded
                         (ticker, bar_date, open, high, low, close, volume, adj_close, source, fetched_at, reason, plan_sha)
                       SELECT b.ticker, b.bar_date, b.open, b.high, b.low, b.close, b.volume, b.adj_close,
                              b.source, b.fetched_at, 'undo of 2026-12 fix', %s
                         FROM price_bars b
                        WHERE b.source = %s
                          AND NOT EXISTS (SELECT 1 FROM _old_keys k WHERE k.ticker = b.ticker AND k.bar_date = b.bar_date)""",
                    (bk["plan_sha"], FIX_SOURCE))
        cur.execute("""DELETE FROM price_bars b WHERE b.source = %s
                          AND NOT EXISTS (SELECT 1 FROM _old_keys k WHERE k.ticker = b.ticker AND k.bar_date = b.bar_date)""",
                    (FIX_SOURCE,))
        # moved weekend rows come back from the backup below; drop their excluded copies' role
        cur.execute("DELETE FROM price_bars_excluded WHERE plan_sha = %s AND reason LIKE 'not a trading day%%'",
                    (bk["plan_sha"],))
        psycopg2.extras.execute_values(cur, """
            INSERT INTO price_bars (ticker, bar_date, open, high, low, close, volume, adj_close, source, fetched_at)
            SELECT v.t, v.d::date, v.o::numeric, v.h::numeric, v.l::numeric, v.c::numeric, v.v::bigint,
                   v.a::numeric, v.s, v.f::timestamptz FROM (VALUES %s) AS v(t, d, o, h, l, c, v, a, s, f)
            ON CONFLICT (ticker, bar_date) DO UPDATE SET open = EXCLUDED.open, high = EXCLUDED.high,
                low = EXCLUDED.low, close = EXCLUDED.close, volume = EXCLUDED.volume,
                adj_close = EXCLUDED.adj_close, source = EXCLUDED.source, fetched_at = EXCLUDED.fetched_at
        """, [(b["ticker"], b["bar_date"], b["open"], b["high"], b["low"], b["close"], b["volume"],
               b["adj_close"], b["source"], b["fetched_at"]) for b in bk["bars"]], page_size=1000)
        psycopg2.extras.execute_values(cur, """
            UPDATE predictions p SET outcome = v.o, actual_return = v.r::float, alpha = v.a::float,
                   entry_price = v.e::float, evaluation_summary = v.s
              FROM (VALUES %s) AS v(id, o, r, a, e, s) WHERE p.id = v.id
        """, [(r["id"], r["outcome"], r["actual_return"], r["alpha"], r["entry_price"],
               r["evaluation_summary"]) for r in bk["predictions"]], page_size=1000)
        psycopg2.extras.execute_values(cur, """
            UPDATE prediction_alpha_13w a SET alpha_13w = v.al::real, stock_return = v.sr::real,
                   spy_return = v.sp::real, entry_date = v.ed::date, window_close = v.wc::date
              FROM (VALUES %s) AS v(id, al, sr, sp, ed, wc) WHERE a.prediction_id = v.id
        """, [(r["prediction_id"], r["alpha_13w"], r["stock_return"], r["spy_return"], r["entry_date"],
               r["window_close"]) for r in bk["alpha13w"]], page_size=1000)
        bump_cursor(cur, "price_bars_fix_2026_12 undo")
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    print("UNDONE")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("dir"); p.add_argument("--grouped", required=True)
    p.add_argument("--from", dest="d0", required=True); p.add_argument("--to", dest="d1", required=True)
    a = sub.add_parser("apply"); a.add_argument("dir"); a.add_argument("--grouped", required=True)
    a.add_argument("--confirm", required=True); a.add_argument("--approved-by"); a.add_argument("--apply", action="store_true")
    u = sub.add_parser("undo"); u.add_argument("backup"); u.add_argument("--confirm-undo", action="store_true")
    u.add_argument("--approved-by"); u.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    if args.cmd == "plan":
        d0, d1 = date.fromisoformat(args.d0), date.fromisoformat(args.d1)
        con = _connect(readonly=True)
        grouped = load_grouped(args.grouped, d0, d1)
        bars, resc, a13, summ = build_plan(con, grouped, d0, d1)
        con.rollback(); con.close()
        sha = write_plan(args.dir, bars, resc, a13, summ)
        print(json.dumps(summ, indent=1))
        print(f"PLAN_SHA256 {sha}")
    elif args.cmd == "apply":
        cmd_apply(args)
    else:
        cmd_undo(args)


if __name__ == "__main__":
    main()
