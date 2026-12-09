"""Sort the remaining retry-zombie 'delisted' calls into scorable vs truly dead.

Rows: outcome='delisted' with the retry-zombie reason ("Ticker unreachable via
FMP/Tiingo/Polygon after 5 retry attempts"). For each row, look in price_bars:
  entry bar = first close within 7 days after prediction_date
  eval bar  = last close within 7 days before evaluation_date
Classes:
  verified   both bars exist AND the call's stored entry_price is within 15% of
             the entry bar close (same company, same share basis)
  no_entry   both bars exist but the call has no stored entry_price (identity unproven)
  mismatch   both bars exist but entry_price is >15% off (reused symbol, split, bad data)
  no_bars    a bar is missing (real delisting / no data) -> stays delisted
With --apply, 'verified' rows and 'no_entry' rows for calls made since 2025-01-01 are
re-opened (outcome -> pending, retry_count 0).

Usage: python3 recheck_delisted_calls_2026_12_09.py <out_dir>           # dry run, read-only
       python3 recheck_delisted_calls_2026_12_09.py <out_dir> --apply   # backup, then re-open 'verified'
Needs DATABASE_PUBLIC_URL in env. Writes classes.csv.gz (id, ticker, class, ...) to out_dir."""
import csv, gzip, os, sys, time
from collections import Counter, defaultdict
import psycopg2

OUT = sys.argv[1]; APPLY = "--apply" in sys.argv
os.makedirs(OUT, exist_ok=True)
ZOMBIE = "Ticker unreachable via FMP/Tiingo/Polygon after 5 retry attempts"
TOL = 0.15

conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
cur = conn.cursor()
cur.execute("SET statement_timeout = '900s'")
cur.execute("""
SELECT p.id, UPPER(p.ticker), p.forecaster_id, p.prediction_date::date, p.evaluation_date::date,
       p.entry_price, e.bar_date, e.close, x.bar_date, x.close
FROM predictions p
LEFT JOIN LATERAL (SELECT bar_date, close FROM price_bars b
                   WHERE b.ticker = UPPER(p.ticker)
                     AND b.bar_date >= p.prediction_date::date AND b.bar_date <= p.prediction_date::date + 7
                   ORDER BY bar_date ASC LIMIT 1) e ON TRUE
LEFT JOIN LATERAL (SELECT bar_date, close FROM price_bars b
                   WHERE b.ticker = UPPER(p.ticker)
                     AND b.bar_date <= p.evaluation_date::date AND b.bar_date > p.evaluation_date::date - 7
                   ORDER BY bar_date DESC LIMIT 1) x ON TRUE
WHERE p.outcome = 'delisted' AND p.evaluation_summary = %s
""", (ZOMBIE,))
rows = cur.fetchall()
conn.rollback()

out = []
for pid, t, fid, pd, ed, ep, ebd, ec, xbd, xc in rows:
    if pd is None or ed is None or ec is None or xc is None or float(ec) <= 0:
        cls, dev = "no_bars", None
    elif ep is None or float(ep) <= 0:
        cls, dev = "no_entry", None
    else:
        dev = abs(float(ep) - float(ec)) / float(ec)
        cls = "verified" if dev <= TOL else "mismatch"
    out.append((pid, t, fid, pd, ed, ep, ec, xc, cls, None if dev is None else round(dev, 3)))

print(f"retry-zombie delisted rows: {len(out)}")
c = Counter(r[8] for r in out)
for k in ("verified", "no_entry", "mismatch", "no_bars"): print(f"  {k:9s} {c[k]}")
by_year = defaultdict(Counter)
for r in out: by_year[r[4].year if r[4] else None][r[8]] += 1
print("by evaluation year (verified / no_entry / mismatch / no_bars):")
for y in sorted(by_year, key=lambda v: (v is None, v)):
    b = by_year[y]; print(f"  {y}: {b['verified']} / {b['no_entry']} / {b['mismatch']} / {b['no_bars']}")
for k in ("verified", "mismatch", "no_entry", "no_bars"):
    tc = Counter(r[1] for r in out if r[8] == k)
    print(f"top tickers [{k}]:", tc.most_common(25))
mm = [r for r in out if r[8] == "mismatch"]
print("mismatch samples (ticker, pred_date, stored entry, bar close):",
      [(r[1], str(r[3]), float(r[5]), float(r[6])) for r in sorted(mm, key=lambda r: -r[9])[:15]])
print("verified forecasters:", len({r[2] for r in out if r[8] == "verified"}))

path = os.path.join(OUT, "delisted_recheck_classes.csv.gz")
with gzip.open(path, "wt", newline="") as f:
    w = csv.writer(f); w.writerow(["id", "ticker", "forecaster_id", "prediction_date", "evaluation_date",
                                   "entry_price", "entry_bar_close", "eval_bar_close", "class", "entry_deviation"])
    w.writerows(out)
print("wrote", path)
if not APPLY:
    print("DRY RUN - nothing written to the database. Re-run with --apply to re-open the 'verified' rows."); sys.exit(0)

# Re-open: verified, plus no_entry calls made since 2025-01-01 (recent calls:
# the symbol is the same company the analyst covered; reuse risk is for old calls).
RECENT = __import__("datetime").date(2025, 1, 1)
ids = [r[0] for r in out if r[8] == "verified" or (r[8] == "no_entry" and r[3] >= RECENT)]
print("to re-open (verified + recent no_entry):", len(ids))
stamp = time.strftime("%Y%m%d_%H%M%S")
bpath = os.path.join(OUT, f"delisted_recheck_backup_{stamp}.csv.gz")
cur.execute("""SELECT id, ticker, outcome, evaluation_summary, evaluated_at, retry_count, last_retry_at
               FROM predictions WHERE id = ANY(%s)""", (ids,))
bk = cur.fetchall(); conn.rollback()
with gzip.open(bpath, "wt", newline="") as f:
    w = csv.writer(f); w.writerow(["id", "ticker", "outcome", "evaluation_summary", "evaluated_at", "retry_count", "last_retry_at"])
    w.writerows(bk)
print("backup written:", bpath, len(bk), "rows")
done = 0
for i in range(0, len(ids), 5000):
    cur.execute("""UPDATE predictions SET outcome = 'pending', evaluation_summary = NULL, evaluated_at = NULL,
                   retry_count = 0, last_retry_at = NULL
                   WHERE id = ANY(%s) AND outcome = 'delisted' AND evaluation_summary = %s""", (ids[i:i + 5000], ZOMBIE))
    done += cur.rowcount; conn.commit()
print("re-opened:", done, "of", len(ids))
