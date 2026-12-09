"""Re-open calls wrongly marked 'delisted' during the 2026 price outage.

retry_no_data's zombie purge marked any US ticker 'delisted' after 5 failed
price fetches. While FMP returned 429s (Jun-Dec 2026) that killed calls on
live tickers (STX, WDC, SNDK, ONTO, LASR, ...). This script moves those rows
back to outcome='pending' (retry_count=0) so the historical evaluator scores
them from price_bars.

Only rows that satisfy ALL of:
  * outcome = 'delisted'
  * evaluation_summary = the retry-zombie text (not foreign/digit/FMP-stale)
  * evaluation date on/after 2026-06-01 (the outage window)
  * price_bars has a bar for the ticker in the last 30 days

Usage: python3 restore_wrongly_delisted_2026_12_09.py <backup_dir>          # dry run, read-only
       python3 restore_wrongly_delisted_2026_12_09.py <backup_dir> --apply  # backup, then update
Needs DATABASE_PUBLIC_URL in env."""
import csv, gzip, os, sys, time
import psycopg2

OUT = sys.argv[1]; APPLY = "--apply" in sys.argv
os.makedirs(OUT, exist_ok=True)
ZOMBIE = "Ticker unreachable via FMP/Tiingo/Polygon after 5 retry attempts"
# Outage window only: calls evaluated since 2026-06-01 on tickers that traded
# in the last 30 days. Older retry-zombies are left alone (many are real
# delistings or reused symbols).
WHERE = """
  p.outcome = 'delisted' AND p.evaluation_summary = %(z)s
  AND p.evaluation_date >= '2026-06-01'
  AND EXISTS (SELECT 1 FROM price_bars b
              WHERE b.ticker = UPPER(p.ticker)
                AND b.bar_date >= CURRENT_DATE - 30)
"""
conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
cur = conn.cursor()
cur.execute("SET statement_timeout = '300s'")

cur.execute("SELECT evaluation_summary, COUNT(*) FROM predictions WHERE outcome='delisted' GROUP BY 1 ORDER BY 2 DESC LIMIT 8")
print("all 'delisted' rows by reason:")
for s, n in cur.fetchall(): print(f"  {n:7d}  {(s or '')[:90]}")
cur.execute(f"SELECT COUNT(*), COUNT(DISTINCT UPPER(p.ticker)), COUNT(DISTINCT p.forecaster_id), MIN(p.evaluation_date), MAX(p.evaluation_date) FROM predictions p WHERE {WHERE}", {"z": ZOMBIE})
n, nt, nf, lo, hi = cur.fetchone()
print(f"\nto re-open: {n} calls, {nt} tickers, {nf} forecasters, evaluation dates {lo} .. {hi}")
cur.execute("SELECT COUNT(*) FROM predictions p WHERE p.outcome = 'delisted' AND p.evaluation_summary = %(z)s", {"z": ZOMBIE})
print("retry-zombie rows left as delisted:", cur.fetchone()[0] - n)
cur.execute(f"""SELECT UPPER(p.ticker), MIN(p.prediction_date)::date, MAX(b.mx) FROM predictions p
               JOIN LATERAL (SELECT MIN(bar_date) AS mx FROM price_bars b WHERE b.ticker = UPPER(p.ticker)) b ON TRUE
               WHERE {WHERE} GROUP BY 1 HAVING MIN(p.prediction_date)::date < MAX(b.mx) ORDER BY 1 LIMIT 40""", {"z": ZOMBIE})
print("possible reused symbols (call made before the ticker's first bar):", cur.fetchall())
cur.execute(f"SELECT UPPER(p.ticker), COUNT(*) FROM predictions p WHERE {WHERE} GROUP BY 1 ORDER BY 2 DESC LIMIT 25", {"z": ZOMBIE})
print("top tickers:", cur.fetchall())
cur.execute(f"SELECT EXTRACT(YEAR FROM p.evaluation_date)::int, COUNT(*) FROM predictions p WHERE {WHERE} GROUP BY 1 ORDER BY 1", {"z": ZOMBIE})
print("by evaluation year:", cur.fetchall())
cur.execute(f"SELECT UPPER(p.ticker), p.prediction_date::date FROM predictions p WHERE {WHERE} AND p.forecaster_id = 1142 ORDER BY 2", {"z": ZOMBIE})
print("Mark Miller (1142):", cur.fetchall())
if not APPLY:
    print("DRY RUN - nothing written. Re-run with --apply."); conn.rollback(); sys.exit(0)

stamp = time.strftime("%Y%m%d_%H%M%S")
bpath = os.path.join(OUT, f"delisted_restore_backup_{stamp}.csv.gz")
cur.execute(f"""SELECT p.id, p.ticker, p.outcome, p.evaluation_summary, p.evaluated_at, p.retry_count, p.last_retry_at
               FROM predictions p WHERE {WHERE}""", {"z": ZOMBIE})
rows = cur.fetchall()
with gzip.open(bpath, "wt", newline="") as f:
    w = csv.writer(f); w.writerow(["id", "ticker", "outcome", "evaluation_summary", "evaluated_at", "retry_count", "last_retry_at"])
    w.writerows(rows)
print("backup written:", bpath, len(rows), "rows")
ids = [r[0] for r in rows]
conn.rollback()
done = 0
for i in range(0, len(ids), 5000):
    chunk = ids[i:i + 5000]
    cur.execute("""UPDATE predictions SET outcome = 'pending', evaluation_summary = NULL, evaluated_at = NULL,
                   retry_count = 0, last_retry_at = NULL
                   WHERE id = ANY(%s) AND outcome = 'delisted' AND evaluation_summary = %s""", (chunk, ZOMBIE))
    done += cur.rowcount
    conn.commit()
print("re-opened:", done, "of", len(ids))
