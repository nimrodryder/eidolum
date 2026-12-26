"""READ-ONLY: which scored calls were scored before their exit-day close, and
what the price table gives them now (site-wide dry run), plus a state check of
the date-only relabel plan for the split tickers held by the Dec 2026 repair.

Why: jobs/historical_evaluator.py picks a call once ``evaluation_date < now``
(midnight UTC of the exit day) and takes the exit price with
``_closest_price`` (exact day, else the nearest bar within 5 days). A call
scored on its exit day before the close therefore reads another day's close.
The follow-up run of 26 Dec found 317 of 319 "not reproduced" December calls
were scored that way.

Part 1 (site-wide). Candidates: scored ticker calls (hit/near/miss) evaluated
less than 7 days after their evaluation_date. For each, the exit bar the rule
reads TODAY (exact day or nearest within 5 days) is found in price_bars; the
call counts as "early" when it was evaluated before 16:00 New York on that
bar's day (the bar could not have existed). Each candidate is re-scored with
the live verdict rule on today's table (entry re-lock as the evaluator does)
and compared with what is stored. Non-early candidates are the control: they
should reproduce.

Part 2 (split tickers, optional --relabel FILE = b_relabel.csv of the 26 Dec
follow-up run): checks each planned move / restore against the rows as they
are now, and re-scores the scored calls on those tickers on the relabelled
series.

Writes nothing to the database: one READ ONLY transaction, 60 s per
statement, rollback at the end. Every input file is read and checked before
the first query.

    python3 scripts/scored_before_close_readonly.py --out OUT [--relabel B_RELABEL_CSV]
        [--files-only | --check-connection]

--files-only        read and check the input files, never connect.
--check-connection  connect read-only, run SELECT 1 and read the column names
                    of the tables used (no data rows), then stop.
"""
import argparse
import bisect
import csv
import hashlib
import os
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

NY = ZoneInfo("America/New_York")
SCORED = ("hit", "near", "miss")
CAND_DAYS = 7          # evaluated within this many days after evaluation_date
WIN = 6                # bar window around a date (closest() looks 5 days)
BATCH = 4000
PAGE_TICKERS = {"NVDA", "MU", "GOOGL", "AVGO", "AMD", "MSFT", "TSLA", "ORCL", "META", "AMZN", "PLTR"}
RELABEL_COLS = ["ticker", "from", "to", "close", "table", "ratio", "action"]
NEEDED = {
    "predictions": {"id", "ticker", "direction", "target_price", "entry_price", "prediction_date",
                    "evaluation_date", "window_days", "outcome", "actual_return", "sp500_return", "alpha",
                    "prediction_type", "prediction_category", "sector", "source_type", "evaluated_at",
                    "forecaster_id"},
    "price_bars": {"ticker", "bar_date", "close", "source"},
    "price_bars_excluded": {"ticker", "bar_date", "close"},
}


def _f(x):
    try:
        return None if x in (None, "") else float(x)
    except (TypeError, ValueError):
        return None


def _d(x):
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return date.fromisoformat(str(x)[:10])


def _utc_naive(ts):
    if ts is None:
        return None
    if getattr(ts, "tzinfo", None) is not None:
        return ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts


def close_utc(day: date) -> datetime:
    """16:00 New York on ``day`` as naive UTC (20:00 or 21:00 UTC)."""
    return datetime.combine(day, time(16, 0), NY).astimezone(timezone.utc).replace(tzinfo=None)


class S:
    """Closes of one ticker with the evaluator's _closest_price lookup."""

    def __init__(self, bars):
        self.b = dict(bars)
        self.keys = sorted(self.b)

    def closest(self, day, max_days=5):
        # exact day, else nearest within max_days; on a tie the earlier day
        # wins (same as scanning ascending with a strict "<")
        if day in self.b:
            return day, self.b[day]
        best = None
        i = bisect.bisect_left(self.keys, day - timedelta(days=max_days))
        while i < len(self.keys) and self.keys[i] <= day + timedelta(days=max_days):
            k = self.keys[i]
            g = abs((k - day).days)
            if best is None or g < best[0]:
                best = (g, k)
            i += 1
        return (best[1], self.b[best[1]]) if best else (None, None)


def load_relabel(path):
    if not path:
        return None
    rd = csv.DictReader(open(path))
    missing = [c for c in RELABEL_COLS if c not in (rd.fieldnames or [])]
    if missing:
        raise SystemExit(f"{path}: missing columns {missing} (has {rd.fieldnames})")
    rows = []
    for r in rd:
        act = r["action"]
        if act not in ("keep", "move date", "restore from excluded", "no match: leave", "conflict: leave"):
            raise SystemExit(f"{path}: unknown action {act!r} in {r}")
        if act in ("move date", "restore from excluded", "keep"):
            if not (r["from"] and r["to"] and _f(r["close"]) is not None):
                raise SystemExit(f"{path}: {act} row without from/to/close: {r}")
            r["from"], r["to"], r["close"] = date.fromisoformat(r["from"]), date.fromisoformat(r["to"]), float(r["close"])
        r["ticker"] = r["ticker"].upper()
        rows.append(r)
    print(f"relabel file: {len(rows)} rows {dict(Counter(r['action'] for r in rows))}, "
          f"tickers {len({r['ticker'] for r in rows})}", flush=True)
    return rows


def connect():
    import psycopg2
    url = os.environ.get("DATABASE_PUBLIC_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("no DATABASE_PUBLIC_URL / DATABASE_URL in the environment")
    if ".railway.internal" in url:
        raise SystemExit("this is Railway's internal address; run with the public one (service Postgres)")
    con = psycopg2.connect(url)
    con.set_session(readonly=True, autocommit=False)
    cur = con.cursor()
    cur.execute("SET statement_timeout = '60s'")
    return con


def check_columns(cur):
    cur.execute("""SELECT table_name, column_name FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = ANY(%s)""", (list(NEEDED),))
    have = defaultdict(set)
    for t, c in cur.fetchall():
        have[t].add(c)
    bad = {t: sorted(cols - have[t]) for t, cols in NEEDED.items() if cols - have[t]}
    if bad:
        raise SystemExit(f"missing tables/columns: {bad}")


def fetch_bars(cur, pairs):
    """{TICKER: {date: close}} for every (ticker, day) +-WIN days, batched."""
    out = defaultdict(dict)
    pairs = sorted(pairs)
    for i in range(0, len(pairs), BATCH):
        chunk = pairs[i:i + BATCH]
        cur.execute("""SELECT pb.ticker, pb.bar_date, pb.close
                         FROM unnest(%s::text[], %s::date[]) AS q(tk, d)
                         JOIN price_bars pb ON pb.ticker = q.tk
                                           AND pb.bar_date BETWEEN q.d - %s AND q.d + %s""",
                    ([t for t, _ in chunk], [d for _, d in chunk], WIN, WIN))
        for t, bd, c in cur.fetchall():
            out[t.upper()][bd] = float(c)
        print(f"  bars batch {i // BATCH + 1}/{(len(pairs) + BATCH - 1) // BATCH}", flush=True)
    return out


def rescore(p, ser, verdict, bounded_return, call_alpha):
    """Re-score one call on ``ser`` like the evaluator. None if no price."""
    pdt, edt = _d(p["prediction_date"]), _d(p["evaluation_date"])
    x_d, x = ser.closest(edt)
    e_d, e = ser.closest(pdt)
    if x is None:
        return None
    ref = _f(p["entry_price"])
    if e and e > 0 and (not ref or ref <= 0 or abs(ref - e) / e > 0.02):
        ref = e
    if not ref or ref <= 0:
        return None
    out, raw, _ = verdict(p["direction"], ref, x, _f(p["target_price"]), p["window_days"])
    ret = bounded_return(-raw if p["direction"] == "bearish" else raw, p["window_days"])
    spy = _f(p["sp500_return"])
    alpha = call_alpha(p["direction"], ret, spy) if spy is not None else _f(p["alpha"])
    return {"exit_date": x_d, "exit": x, "entry": ref, "outcome": out, "ret": ret, "alpha": alpha}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--relabel")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--files-only", action="store_true")
    g.add_argument("--check-connection", action="store_true")
    a = ap.parse_args()

    from services.verdict_rule import verdict
    from services.eval_caps import bounded_return
    from services.call_alpha import call_alpha
    relabel = load_relabel(a.relabel)
    print(f"files: relabel {'given' if relabel is not None else 'not given'}; code imports ok", flush=True)
    if a.files_only:
        print("files-only: input files read and checked; no database connection made.", flush=True)
        return

    con = connect()
    cur = con.cursor()
    cur.execute("SELECT 1")
    check_columns(cur)
    if a.check_connection:
        con.rollback()
        con.close()
        print("check-connection: read-only connection ok, SELECT 1 ok, all needed columns present; no data rows read.",
              flush=True)
        return
    os.makedirs(a.out, exist_ok=True)
    started = datetime.now(timezone.utc)

    # ------------------------------------------------------------ part 1
    cur.execute("""SELECT COUNT(*) FILTER (WHERE outcome = ANY(%s)),
                          COUNT(*) FILTER (WHERE outcome = ANY(%s) AND evaluated_at IS NOT NULL
                                           AND evaluated_at < evaluation_date + %s * INTERVAL '1 day')
                     FROM predictions""", (list(SCORED), list(SCORED), CAND_DAYS))
    n_scored, n_cand_all = cur.fetchone()
    cur.execute("""SELECT id, UPPER(ticker), direction, target_price, entry_price, prediction_date,
                          evaluation_date, window_days, outcome, actual_return, sp500_return, alpha,
                          prediction_type, prediction_category, sector, source_type, evaluated_at, forecaster_id
                     FROM predictions
                    WHERE outcome = ANY(%s) AND evaluated_at IS NOT NULL AND evaluation_date IS NOT NULL
                      AND evaluated_at < evaluation_date + %s * INTERVAL '1 day'
                      AND COALESCE(prediction_category, 'ticker_call') = 'ticker_call'
                      AND COALESCE(prediction_type, 'price_target') <> 'position_disclosure'
                      AND COALESCE(sector, '') <> 'Crypto'""", (list(SCORED), CAND_DAYS))
    cols = ["id", "tk", "direction", "target_price", "entry_price", "prediction_date", "evaluation_date",
            "window_days", "outcome", "actual_return", "sp500_return", "alpha", "prediction_type",
            "prediction_category", "sector", "source_type", "evaluated_at", "forecaster_id"]
    cands = [dict(zip(cols, r)) for r in cur.fetchall()]
    print(f"part 1: scored {n_scored}, evaluated <{CAND_DAYS} d after the date {n_cand_all}, "
          f"ticker calls among them {len(cands)}", flush=True)
    pairs = set()
    for p in cands:
        pairs.add((p["tk"], _d(p["evaluation_date"])))
        pairs.add((p["tk"], _d(p["prediction_date"])))
    bars = fetch_bars(cur, pairs)
    sers = {t: S(v) for t, v in bars.items()}

    rows, stats = [], Counter()
    by_month, by_source, flips = defaultdict(Counter), defaultdict(Counter), Counter()
    for p in cands:
        ser = sers.get(p["tk"])
        r = rescore(p, ser, verdict, bounded_return, call_alpha) if ser else None
        if r is None:
            stats["no price in table"] += 1
            continue
        ev = _utc_naive(p["evaluated_at"])
        early = ev < close_utc(r["exit_date"])
        old_ret = _f(p["actual_return"])
        same_out = r["outcome"] == p["outcome"]
        same_ret = old_ret is not None and abs(r["ret"] - old_ret) <= 0.05
        cls = "same" if same_out and same_ret else ("return only" if same_out else "verdict changes")
        grp = "early" if early else "control"
        stats[f"{grp}: {cls}"] += 1
        m = str(_d(p["evaluation_date"]))[:7]
        if early:
            by_month[m][cls] += 1
            by_source[p["source_type"] or "?"][cls] += 1
            if cls == "verdict changes":
                flips[f"{p['outcome']}->{r['outcome']}"] += 1
        if cls != "same":
            rows.append({"id": p["id"], "ticker": p["tk"], "group": grp, "class": cls,
                         "source_type": p["source_type"], "forecaster_id": p["forecaster_id"],
                         "evaluation_date": _d(p["evaluation_date"]), "evaluated_at": ev,
                         "old_outcome": p["outcome"], "new_outcome": r["outcome"],
                         "old_return": old_ret, "new_return": r["ret"],
                         "old_alpha": _f(p["alpha"]), "new_alpha": r["alpha"],
                         "old_entry": _f(p["entry_price"]), "new_entry": r["entry"],
                         "new_exit": r["exit"], "new_exit_date": r["exit_date"],
                         "page_ticker": p["tk"] in PAGE_TICKERS})
    p1 = os.path.join(a.out, "early_changes.csv")
    with open(p1, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["id"])
        w.writeheader()
        w.writerows(sorted(rows, key=lambda x: x["id"]))

    # ------------------------------------------------------------ part 2
    lines2 = []
    if relabel is not None:
        tks = sorted({r["ticker"] for r in relabel})
        cur.execute("""SELECT UPPER(ticker), bar_date, close FROM price_bars
                        WHERE UPPER(ticker) = ANY(%s) AND bar_date BETWEEN %s AND %s""",
                    (tks, date(2026, 11, 10), date(2026, 12, 31)))
        cur_pb = defaultdict(dict)
        for t, bd, c in cur.fetchall():
            cur_pb[t][bd] = float(c)
        cur.execute("""SELECT UPPER(ticker), bar_date, close FROM price_bars_excluded
                        WHERE UPPER(ticker) = ANY(%s)""", (tks,))
        cur_ex = defaultdict(dict)
        for t, bd, c in cur.fetchall():
            cur_ex[t][bd] = float(c)
        chk, after = Counter(), {t: dict(cur_pb[t]) for t in tks}
        moves = [r for r in relabel if r["action"] in ("move date", "restore from excluded")]
        # remove every moved row first, then place it, so chains of moves work
        ok_moves = []
        for r in moves:
            t, src = r["ticker"], (cur_pb if r["action"] == "move date" else cur_ex)
            c = src[t].get(r["from"])
            if c is None or abs(c - r["close"]) > 0.00005 * max(1.0, abs(r["close"])):
                chk[f"{r['action']}: source row changed or gone"] += 1
                continue
            ok_moves.append(r)
        for r in ok_moves:
            if r["action"] == "move date":
                after[r["ticker"]].pop(r["from"], None)
        for r in ok_moves:
            t = r["ticker"]
            if r["to"] in after[t] and abs(after[t][r["to"]] - r["close"]) > 0.00005 * max(1.0, abs(r["close"])):
                chk[f"{r['action']}: target day taken by another close"] += 1
                continue
            after[t][r["to"]] = r["close"]
            chk[f"{r['action']}: still valid"] += 1
        for r in relabel:
            if r["action"] == "keep":
                c = cur_pb[r["ticker"]].get(r["from"])
                chk["keep: still there" if c is not None and abs(c - r["close"]) <= 0.00005 * max(1.0, abs(r["close"]))
                    else "keep: changed or gone"] += 1
        cur.execute("""SELECT id, UPPER(ticker), direction, target_price, entry_price, prediction_date,
                              evaluation_date, window_days, outcome, actual_return, sp500_return, alpha,
                              prediction_type, prediction_category, sector, source_type, evaluated_at, forecaster_id
                         FROM predictions
                        WHERE UPPER(ticker) = ANY(%s)
                          AND ((evaluation_date::date BETWEEN %s AND %s) OR (prediction_date::date BETWEEN %s AND %s))""",
                    (tks, date(2026, 11, 30), date(2026, 12, 31), date(2026, 11, 30), date(2026, 12, 31)))
        b_calls = [dict(zip(cols, r)) for r in cur.fetchall()]
        b_rows, bstat = [], Counter()
        for p in b_calls:
            if p["outcome"] not in SCORED:
                bstat[f"not scored ({p['outcome']})"] += 1
                continue
            o = rescore(p, S(cur_pb[p["tk"]]), verdict, bounded_return, call_alpha)
            n = rescore(p, S(after[p["tk"]]), verdict, bounded_return, call_alpha)
            if o is None or n is None:
                bstat["scored, no price"] += 1
                continue
            if (o["outcome"], o["ret"], o["exit_date"], o["entry"]) == (n["outcome"], n["ret"], n["exit_date"], n["entry"]):
                bstat["scored, relabel changes nothing"] += 1
                continue
            cls = "verdict changes" if n["outcome"] != p["outcome"] else "return only"
            bstat[f"scored, {cls}"] += 1
            b_rows.append({"id": p["id"], "ticker": p["tk"], "source_type": p["source_type"], "class": cls,
                           "old_outcome": p["outcome"], "new_outcome": n["outcome"],
                           "old_return": _f(p["actual_return"]), "new_return": n["ret"],
                           "old_exit_date": o["exit_date"], "new_exit_date": n["exit_date"],
                           "old_entry": _f(p["entry_price"]), "new_entry": n["entry"]})
        p2 = os.path.join(a.out, "relabel_calls.csv")
        with open(p2, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(b_rows[0]) if b_rows else ["id"])
            w.writeheader()
            w.writerows(b_rows)
        lines2 = ["", f"PART 2. split tickers relabel check ({len(tks)} tickers)",
                  f" rows: {dict(chk)}",
                  f" calls on these tickers (pred or exit date 30 Nov-31 Dec): {len(b_calls)} {dict(bstat)}",
                  f" relabel_calls.csv sha256 {sha256(p2)}"]
    con.rollback()
    con.close()

    early_n = sum(v for k, v in stats.items() if k.startswith("early"))
    lines = [f"READ-ONLY scored-before-close check, {started:%Y-%m-%dT%H:%M:%SZ}", "",
             "PART 1. site-wide",
             f" scored calls (hit/near/miss): {n_scored}",
             f" evaluated less than {CAND_DAYS} days after the evaluation date: {n_cand_all}; ticker calls checked: {len(cands)}",
             f" result: {dict(sorted(stats.items()))}",
             f" early (scored before the close of the bar used today): {early_n}",
             f" early verdict changes: {sum(flips.values())} {dict(flips.most_common())}",
             f" early by evaluation month: " + "; ".join(f"{m} {dict(c)}" for m, c in sorted(by_month.items())),
             f" early by source: " + "; ".join(f"{s} {dict(c)}" for s, c in sorted(by_source.items())),
             f" early on the 11 page tickers with a change: "
             f"{sum(1 for r in rows if r['group'] == 'early' and r['page_ticker'])}",
             f" control (not early) that do not reproduce: "
             f"{sum(v for k, v in stats.items() if k.startswith('control') and not k.endswith('same'))} "
             f"of {sum(v for k, v in stats.items() if k.startswith('control'))}",
             f" early_changes.csv rows {len(rows)} sha256 {sha256(p1)}"] + lines2
    open(os.path.join(a.out, "summary.txt"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)


if __name__ == "__main__":
    main()
