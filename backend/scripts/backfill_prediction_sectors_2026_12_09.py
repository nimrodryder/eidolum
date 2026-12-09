"""Re-stamp predictions.sector (2026-12-09, approved by Nimrod: "Fix both").

Fixes two things, nothing else:
  (a) predictions with an empty/NULL/raw/legacy/'Other' sector -> the ticker's display sector
  (b) predictions stamped 'Utilities' whose ticker resolves to another sector
      (AEIS, IPGP, LASR, JBL, FLEX, FN, ST, VRT, SNX, LITE, BRK.B ...)
and the one wrong reference row ticker_sectors(LASR) = 'Utilities' -> 'Technology'.

Resolution = what jobs/sector_lookup.get_sector does on branch fix-sector-electrical-utilities:
hand override -> (ETF: skip) -> display_sector(ticker_sectors.sector) -> display_sector(company_profiles.sector).
Rows that would become 'Other' or 'Crypto', crypto-stamped rows and ETFs are never touched.

Usage:  python3 fix_prediction_sectors.py <backup_dir>            # dry run: prints the plan, writes nothing
        python3 fix_prediction_sectors.py <backup_dir> --apply    # backup (id, old sector) to CSV.gz, then update
Needs DATABASE_PUBLIC_URL in env."""
import csv, gzip, importlib.util, os, re, sys, tempfile, time, urllib.request
from collections import Counter, defaultdict
import psycopg2

OUT = sys.argv[1]; APPLY = "--apply" in sys.argv
os.makedirs(OUT, exist_ok=True)
RAW = "https://raw.githubusercontent.com/nimrodryder/eidolum/fix-sector-electrical-utilities/backend/{f}"
d = tempfile.mkdtemp(); p = os.path.join(d, "sector.py")
urllib.request.urlretrieve(RAW.format(f="utils/sector.py"), p)
spec = importlib.util.spec_from_file_location("sector_new", p); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ds = m.display_sector
lk = urllib.request.urlopen(RAW.format(f="jobs/sector_lookup.py")).read().decode()
OV = dict(re.findall(r'"([A-Z0-9.\-]+)":\s*"([^"]+)"', lk.split("TICKER_SECTOR_OVERRIDES: dict[str, str] = {", 1)[1].split("\n}", 1)[0]))
assert OV.get("AEIS") == "Technology" and OV.get("LASR") == "Technology", "branch overrides not found"
BUCKETS = {"Technology","Healthcare","Financial Services","Energy","Consumer Cyclical","Consumer Defensive",
           "Industrials","Communication Services","Real Estate","Utilities","Basic Materials"}

conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
cur = conn.cursor()
cur.execute("SET statement_timeout = '120s'")
cur.execute("""
SELECT g.ticker, g.p_sector, g.n, ts.sector, cp.sector, COALESCE(cp.is_etf, FALSE)
FROM (SELECT UPPER(ticker) AS ticker, COALESCE(sector, '') AS p_sector, COUNT(*) AS n
      FROM predictions WHERE ticker IS NOT NULL GROUP BY 1, 2) g
LEFT JOIN ticker_sectors ts ON ts.ticker = g.ticker
LEFT JOIN company_profiles cp ON cp.ticker = g.ticker""")
plan = []  # (ticker, old p_sector, new sector, n)
for t, ps, n, tss, cps, etf in cur.fetchall():
    if ps == "Crypto": continue
    if t in OV: new = OV[t]
    elif etf: continue
    else:
        new = ds(tss) if tss else "Other"
        if new == "Other" and cps: new = ds(cps)
    if new not in BUCKETS or new == ps: continue
    if ps == "Utilities" or ps == "Other" or ps not in BUCKETS:
        plan.append((t, ps, new, n))

kinds = Counter()
for t, ps, new, n in plan: kinds[("Utilities" if ps == "Utilities" else "empty/raw/Other", new)] += n
print(f"plan: {len(plan)} (ticker, old sector) groups, {sum(x[3] for x in plan)} predictions, {len({x[0] for x in plan})} tickers")
for (k, new), n in sorted(kinds.items(), key=lambda kv: -kv[1]): print(f"  {k} -> {new}: {n}")
print("  Utilities fixes:", sorted((t, new, n) for t, ps, new, n in plan if ps == "Utilities"))
cur.execute("SELECT sector FROM ticker_sectors WHERE ticker = 'LASR'"); print("  ticker_sectors LASR now:", cur.fetchone())
if not APPLY:
    print("DRY RUN - nothing written. Re-run with --apply."); conn.rollback(); sys.exit(0)

# Backup: every prediction id that will change, with its current sector.
stamp = time.strftime("%Y%m%d_%H%M%S")
bpath = os.path.join(OUT, f"prediction_sector_backup_{stamp}.csv.gz")
by_old = defaultdict(list)
for t, ps, new, n in plan: by_old[(ps, new)].append(t)
total = 0
with gzip.open(bpath, "wt", newline="") as f:
    w = csv.writer(f); w.writerow(["id", "ticker", "old_sector_raw", "new_sector"])
    for (ps, new), tickers in by_old.items():
        cur.execute("""SELECT id, ticker, sector FROM predictions
                       WHERE UPPER(ticker) = ANY(%s) AND COALESCE(sector, '') = %s""", (tickers, ps))
        rows = cur.fetchall(); total += len(rows)
        for r in rows: w.writerow([r[0], r[1], "\\N" if r[2] is None else r[2], new])
    cur.execute("SELECT ticker, sector FROM ticker_sectors WHERE ticker = 'LASR'")
    for r in cur.fetchall(): w.writerow(["ticker_sectors", r[0], r[1], "Technology"])
print("backup written:", bpath, total, "prediction rows")
conn.rollback()

# Update, one transaction per (old, new) group.
updated = 0
for (ps, new), tickers in by_old.items():
    for i in range(0, len(tickers), 500):
        chunk = tickers[i:i + 500]
        cur.execute("""UPDATE predictions SET sector = %s
                       WHERE UPPER(ticker) = ANY(%s) AND COALESCE(sector, '') = %s""", (new, chunk, ps))
        updated += cur.rowcount
        conn.commit()
cur.execute("UPDATE ticker_sectors SET sector = 'Technology' WHERE ticker = 'LASR' AND sector = 'Utilities'")
lasr = cur.rowcount; conn.commit()
print("updated predictions:", updated, "(backup had", total, ") ticker_sectors LASR rows:", lasr)
cur.execute("SELECT COUNT(*) FROM predictions WHERE COALESCE(sector, '') = ''"); print("predictions still with empty sector:", cur.fetchone()[0])
cur.execute("SELECT UPPER(ticker), COUNT(*) FROM predictions WHERE sector = 'Utilities' AND UPPER(ticker) IN ('AEIS','IPGP','LASR','JBL','FLEX','FN','ST','VRT','SNX','LITE') GROUP BY 1")
print("Utilities left on the 10 named tickers:", cur.fetchall())
