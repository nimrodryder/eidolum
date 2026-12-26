"""Find price jumps in price_bars that are not real moves, and the scored calls
that span them. READ ONLY (read-only session, SELECT only, 60 s per statement).

A "break" is a close that is more than 1.6x or less than 0.625x the previous
stored close of the same ticker. Each break gets one class:
  split, table nominal   a split in fmp_splits lands between the two bars and
                         the jump matches its ratio (within 15%): real prices,
                         but a score that mixes both sides needs the factor
  one-day spike          the next bar is back within 15% of the bar before:
                         one bad bar
  source change          the two bars come from different sources (feeds that
                         disagree on scale, e.g. adjusted vs nominal)
  unexplained            none of the above (real crash or rally, wrong
                         ticker, a split missing from fmp_splits)
Then counts the scored ticker calls whose window (prediction_date,
evaluation_date] contains a break, by class, source and verdict, and lists
the 11 company-page tickers apart.

    python3 scripts/price_scale_breaks_readonly.py OUT [--files-only | --check-connection]
    (on the PC: railway run -s Postgres -- python3 ...)

Writes OUT/breaks.csv, OUT/crossing_calls.csv, OUT/summary.txt. The database
address comes from DATABASE_PUBLIC_URL and is never printed.
"""
import argparse
import csv
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scored_before_close_readonly as sbc  # noqa: E402  (connect: read-only + guards)

UP, DOWN = 1.6, 0.625
TOL = 0.15
BATCH = 300
PAGE = {"NVDA", "MU", "GOOGL", "AVGO", "AMD", "MSFT", "TSLA", "ORCL", "META", "AMZN", "PLTR"}


def classify(b, splits):
    """b = dict(ticker, prev_date, bar_date, prev_close, close, next_close, source, prev_source)."""
    r = b["close"] / b["prev_close"]
    for d, ratio in splits.get(b["ticker"], ()):
        # ratio = new shares per old share; a 4-for-1 makes the close 1/4
        if b["prev_date"] < d <= b["bar_date"] and abs(r * ratio - 1) <= TOL:
            return "split, table nominal"
    if b["next_close"] is not None and abs(b["next_close"] / b["prev_close"] - 1) <= TOL:
        return "one-day spike"
    if (b["source"] or "") != (b["prev_source"] or ""):
        return "source change"
    return "unexplained"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--files-only", action="store_true")
    g.add_argument("--check-connection", action="store_true")
    a = ap.parse_args()
    print("code imports ok", flush=True)
    if a.files_only:
        print("files-only: no database connection made.", flush=True)
        return
    con = sbc.connect()
    cur = con.cursor()
    cur.execute("SELECT 1")
    cur.execute("""SELECT table_name, column_name FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name IN ('price_bars', 'fmp_splits', 'predictions')""")
    have = defaultdict(set)
    for t, c in cur.fetchall():
        have[t].add(c)
    need = {"price_bars": {"ticker", "bar_date", "close", "source"},
            "fmp_splits": {"symbol", "date", "numerator", "denominator"},
            "predictions": {"id", "ticker", "prediction_date", "evaluation_date", "outcome", "source_type"}}
    bad = {t: sorted(c - have[t]) for t, c in need.items() if c - have[t]}
    if bad:
        raise SystemExit(f"missing tables/columns: {bad}")
    if a.check_connection:
        con.rollback()
        con.close()
        print("check-connection: read-only connection ok, columns present; no rows read.", flush=True)
        return
    os.makedirs(a.out, exist_ok=True)
    started = datetime.now(timezone.utc)

    cur.execute("""SELECT UPPER(symbol), date::date, numerator::float / denominator::float FROM fmp_splits
                    WHERE numerator > 0 AND denominator > 0 AND numerator <> denominator""")
    splits = defaultdict(list)
    for t, d, r in cur.fetchall():
        splits[t].append((d, r))
    cur.execute("SELECT DISTINCT ticker FROM price_bars")
    tickers = sorted(t for (t,) in cur.fetchall())
    print(f"tickers {len(tickers)}, split rows {sum(len(v) for v in splits.values())}", flush=True)

    breaks = []
    for i in range(0, len(tickers), BATCH):
        cur.execute("""
            SELECT ticker, prev_date, bar_date, prev_close, close, next_close, source, prev_source FROM (
              SELECT ticker, bar_date, close::float AS close, source,
                     LAG(bar_date) OVER w AS prev_date, LAG(close::float) OVER w AS prev_close,
                     LAG(source) OVER w AS prev_source, LEAD(close::float) OVER w AS next_close
                FROM price_bars WHERE ticker = ANY(%s)
              WINDOW w AS (PARTITION BY ticker ORDER BY bar_date)) x
             WHERE prev_close > 0 AND close > 0 AND (close / prev_close > %s OR close / prev_close < %s)""",
                    (tickers[i:i + BATCH], UP, DOWN))
        for row in cur.fetchall():
            b = dict(zip(["ticker", "prev_date", "bar_date", "prev_close", "close", "next_close", "source",
                          "prev_source"], row))
            b["ticker"] = b["ticker"].upper()
            b["ratio"] = round(b["close"] / b["prev_close"], 4)
            b["class"] = classify(b, splits)
            breaks.append(b)
        print(f"  bars batch {i // BATCH + 1}/{(len(tickers) + BATCH - 1) // BATCH}: breaks so far {len(breaks)}",
              flush=True)
    spike_days = {(b["ticker"], b["bar_date"]) for b in breaks if b["class"] == "one-day spike"}
    for b in breaks:
        if b["class"] != "one-day spike" and (b["ticker"], b["prev_date"]) in spike_days:
            b["class"] = "one-day spike"      # the bar after a spike, back to normal
    bcols = ["ticker", "prev_date", "bar_date", "prev_close", "close", "next_close", "ratio", "source",
             "prev_source", "class"]
    with open(os.path.join(a.out, "breaks.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=bcols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(breaks, key=lambda b: (b["ticker"], b["bar_date"])))

    # scored calls whose window spans a break (spikes count only if the spike day is the exit or entry area)
    crossing = []
    by_t = defaultdict(list)
    for b in breaks:
        by_t[b["ticker"]].append((b["bar_date"], b["class"]))
    bt = sorted(by_t)
    for i in range(0, len(bt), 1000):
        cur.execute("""SELECT id, UPPER(ticker), outcome, COALESCE(source_type, ''), prediction_date::date,
                              evaluation_date::date
                         FROM predictions
                        WHERE UPPER(ticker) = ANY(%s) AND outcome IN ('hit', 'near', 'miss')
                          AND evaluation_date IS NOT NULL
                          AND COALESCE(prediction_category, 'ticker_call') = 'ticker_call'""", (bt[i:i + 1000],))
        for pid, t, o, src, pd, ed in cur.fetchall():
            for d, c in by_t[t]:
                if pd < d <= ed + timedelta(days=5):
                    crossing.append((pid, t, d, c, o, src, pd, ed))
        print(f"  calls batch {i // 1000 + 1}/{(len(bt) + 999) // 1000}: rows so far {len(crossing)}", flush=True)
    con.rollback()
    con.close()
    with open(os.path.join(a.out, "crossing_calls.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "ticker", "break_date", "class", "outcome", "source_type", "prediction_date",
                    "evaluation_date"])
        w.writerows(sorted(crossing))

    per_call = {}
    rank = ["unexplained", "source change", "one-day spike", "split, table nominal"]
    for pid, t, d, c, o, s, _, _ in crossing:
        if pid not in per_call or rank.index(c) < rank.index(per_call[pid][0]):
            per_call[pid] = (c, t, o, s)
    lines = [f"price_scale_breaks_readonly {started:%Y-%m-%dT%H:%M:%SZ} (tool-run, read only)",
             f"breaks (close >{UP}x or <{DOWN}x the previous bar): {len(breaks)} on "
             f"{len({b['ticker'] for b in breaks})} tickers"]
    for c, n in Counter(b["class"] for b in breaks).most_common():
        lines.append(f"  {c}: {n} breaks, {len({b['ticker'] for b in breaks if b['class'] == c})} tickers")
    lines.append(f"breaks by year: {dict(sorted(Counter(str(b['bar_date'])[:4] for b in breaks).items()))}")
    lines.append(f"scored ticker calls spanning a break: {len(per_call)} (worst class per call)")
    for c, n in Counter(v[0] for v in per_call.values()).most_common():
        lines.append(f"  {c}: {n}")
    lines.append(f"  by source: {dict(Counter(v[3] or '?' for v in per_call.values()).most_common())}")
    lines.append(f"  by verdict: {dict(Counter(v[2] for v in per_call.values()).most_common())}")
    pg = Counter((v[1], v[0]) for v in per_call.values() if v[1] in PAGE)
    lines.append(f"  on the 11 page tickers: {sum(pg.values())} {dict(sorted(pg.items()))}")
    pgb = [b for b in breaks if b["ticker"] in PAGE]
    lines.append(f"breaks on the 11 page tickers: {len(pgb)} "
                 + "; ".join(f"{b['ticker']} {b['bar_date']} x{b['ratio']} {b['class']}" for b in pgb[:20]))
    with open(os.path.join(a.out, "summary.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
