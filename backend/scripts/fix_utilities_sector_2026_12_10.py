"""Find and fix tickers wrongly labelled Utilities (2026-12-10).

Why: jobs/sector_lookup._normalize_sector mapped any industry containing
"electric" to Utilities, so Finnhub's "Electrical Equipment" and SIC
"MISC ELECTRICAL MACHINERY" were cached into ticker_sectors as 'Utilities'
(APH, KEYS, GEV, HUBB, PLUG, TTMI, NXT, ...). The 2026-12-09 backfill trusted
ticker_sectors, so their calls stayed stamped Utilities. It also mapped
"gas" to Energy, so some gas utilities may sit in Energy.

What it checks: every ticker whose reference row or calls say 'Utilities'
or 'Energy'. For each one it compares three sources:
  1. the hand overrides in jobs/sector_lookup (always win),
  2. the SEC SIC code (free, data.sec.gov): 4900-4949, 4961, 4991 = utility,
  3. company_profiles.sector (the stored FMP profile).
Decision for a ticker now labelled Utilities:
  override -> that | profile says Utilities -> keep | SIC is a utility -> keep
  | profile names another sector -> profile | SIC description maps to a
  sector -> that | otherwise REVIEW (left alone, listed for a human).
For a ticker labelled Energy it only moves to Utilities when BOTH the SIC
code and the profile say utility.
ETFs and crypto are never touched.

Usage (needs DATABASE_PUBLIC_URL; SEC asks for a descriptive User-Agent,
set SEC_USER_AGENT to override the default):
  python3 fix_utilities_sector_2026_12_10.py <out_dir>           # dry run: CSV plan, writes nothing
  python3 fix_utilities_sector_2026_12_10.py <out_dir> --apply   # backup CSV.gz, then update
"""
import csv
import gzip
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from collections import Counter

import psycopg2

OUT = sys.argv[1]
APPLY = "--apply" in sys.argv
BRANCH = os.environ.get("EIDOLUM_BRANCH", "main")
UA = os.environ.get("SEC_USER_AGENT", "EidolumSectorAudit/1.0 (sector data check)")
os.makedirs(OUT, exist_ok=True)

RAW = f"https://raw.githubusercontent.com/nimrodryder/eidolum/{BRANCH}/backend/{{f}}"
_d = tempfile.mkdtemp()
_p = os.path.join(_d, "sector.py")
urllib.request.urlretrieve(RAW.format(f="utils/sector.py"), _p)
_spec = importlib.util.spec_from_file_location("sector_live", _p)
_m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m)
ds = _m.display_sector
_lk = urllib.request.urlopen(RAW.format(f="jobs/sector_lookup.py")).read().decode()
OV = dict(re.findall(
    r'"([A-Z0-9.\-]+)":\s*"([^"]+)"',
    _lk.split("TICKER_SECTOR_OVERRIDES: dict[str, str] = {", 1)[1].split("\n}", 1)[0],
))
assert OV.get("AEIS") == "Technology", "overrides not found"
BUCKETS = set(_m.MORNINGSTAR_SECTORS)


def sec_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def is_utility_sic(sic):
    try:
        s = int(sic)
    except (TypeError, ValueError):
        return False
    return 4900 <= s <= 4949 or s in (4961, 4991)


conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
cur = conn.cursor()
cur.execute("SET statement_timeout = '180s'")
cur.execute("""
WITH p AS (
  SELECT UPPER(ticker) AS ticker,
         COUNT(*) FILTER (WHERE sector = 'Utilities') AS n_util,
         COUNT(*) FILTER (WHERE sector = 'Energy') AS n_energy
  FROM predictions WHERE ticker IS NOT NULL AND sector IN ('Utilities', 'Energy')
  GROUP BY 1
), t AS (
  SELECT UPPER(ticker) AS ticker FROM ticker_sectors WHERE sector IN ('Utilities', 'Energy')
  UNION SELECT ticker FROM p
)
SELECT t.ticker, ts.sector, ts.industry, cp.sector, cp.industry,
       COALESCE(cp.is_etf, FALSE), COALESCE(p.n_util, 0), COALESCE(p.n_energy, 0)
FROM t
LEFT JOIN ticker_sectors ts ON UPPER(ts.ticker) = t.ticker
LEFT JOIN company_profiles cp ON UPPER(cp.ticker) = t.ticker
LEFT JOIN p ON p.ticker = t.ticker
""")
rows = cur.fetchall()
print(f"{len(rows)} tickers labelled Utilities or Energy somewhere")

# SEC ticker -> CIK, then SIC per CIK (10 requests/s max; we stay well under).
cik_map = {}
try:
    for v in sec_get("https://www.sec.gov/files/company_tickers.json").values():
        cik_map[v["ticker"].upper()] = v["cik_str"]
except Exception as e:  # noqa: BLE001
    print("SEC ticker list unavailable:", e)

sic_cache_path = os.path.join(OUT, "sec_sic_cache.json")
sic_cache = json.load(open(sic_cache_path)) if os.path.exists(sic_cache_path) else {}


def sic_for(ticker):
    cik = cik_map.get(ticker) or cik_map.get(ticker.replace(".", "-"))
    if not cik:
        return None, None
    key = str(cik)
    if key not in sic_cache:
        try:
            d = sec_get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")
            sic_cache[key] = [d.get("sic"), d.get("sicDescription")]
        except Exception:  # noqa: BLE001
            sic_cache[key] = [None, None]
        time.sleep(0.15)
    return tuple(sic_cache[key])


plan, review, kept_check = [], [], []
for t, ts_sec, ts_ind, cp_sec, cp_ind, etf, n_util, n_energy in rows:
    if etf or (ts_sec or "") == "Crypto":
        continue
    sic, sic_desc = sic_for(t)
    cp_b = ds(cp_sec) if cp_sec else "Other"
    sic_b = ds(sic_desc) if sic_desc else "Other"
    cur_label = ts_sec if ts_sec in ("Utilities", "Energy") else ("Utilities" if n_util >= n_energy else "Energy")
    new, why = None, ""
    if t in OV:
        new, why = OV[t], "hand override"
    elif cur_label == "Utilities" and "solar" in (cp_ind or "").lower():
        new, why = "Technology", "solar = Technology (as FSLR/ENPH/SEDG)"
    elif cur_label == "Utilities":
        if cp_b == "Utilities":
            new, why = "Utilities", "profile says Utilities"
        elif is_utility_sic(sic):
            new, why = "Utilities", f"SIC {sic} is a utility"
        elif cp_b in BUCKETS:
            new, why = cp_b, f"profile sector '{cp_sec}'"
        elif sic_b in BUCKETS and sic_b != "Utilities":
            new, why = sic_b, f"SIC {sic} '{sic_desc}'"
    else:  # Energy
        if is_utility_sic(sic) and cp_b == "Utilities":
            new, why = "Utilities", f"SIC {sic} + profile say utility"
        else:
            continue  # Energy labels are only ever moved to Utilities
    row = dict(ticker=t, ts_sector=ts_sec, ts_industry=ts_ind, profile_sector=cp_sec,
               profile_industry=cp_ind, sic=sic, sic_desc=sic_desc, n_util=n_util,
               n_energy=n_energy, new=new or "", why=why or "no source agrees")
    if new is None:
        review.append(row)
    elif new == "Utilities" and cur_label == "Utilities" and sic and not is_utility_sic(sic):
        kept_check.append(row)
    elif ((ts_sec in ("Utilities", "Energy") and ts_sec != new)
          or (new != "Utilities" and n_util) or (new != "Energy" and n_energy)):
        plan.append(row)

json.dump(sic_cache, open(sic_cache_path, "w"))
# Railway closes connections left idle during the SEC lookups: reconnect.
try:
    conn.close()
except Exception:  # noqa: BLE001
    pass
conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
cur = conn.cursor()
cur.execute("SET statement_timeout = '180s'")
stamp = time.strftime("%Y%m%d_%H%M%S")
plan_path = os.path.join(OUT, f"utilities_fix_plan_{stamp}.csv")
with open(plan_path, "w", newline="") as f:
    cols = list((plan or review or [{}])[0].keys()) or ["ticker"]
    w = csv.DictWriter(f, fieldnames=cols)
    w.writeheader()
    for r in plan:
        w.writerow(r)
    for r in review:
        w.writerow({**r, "new": "REVIEW"})
    for r in kept_check:
        w.writerow({**r, "new": "KEEP_UTILITIES_CHECK"})

moves = Counter()
n_pred = 0
for r in plan:
    old = r["ts_sector"] if r["ts_sector"] in ("Utilities", "Energy") else (
        "Utilities" if r["n_util"] >= r["n_energy"] else "Energy")
    moves[(old, r["new"])] += 1
    n_pred += (r["n_util"] if r["new"] != "Utilities" else 0) + (r["n_energy"] if r["new"] != "Energy" else 0)
print(f"plan: {len(plan)} tickers change, {n_pred} predictions re-stamped; {len(review)} left for review")
for (o, n), k in moves.most_common():
    print(f"  {o} -> {n}: {k} tickers")
print("  biggest:", sorted(((r['n_util'] + r['n_energy'], r['ticker'], r['new']) for r in plan), reverse=True)[:25])
print("  review:", [(r["ticker"], r["sic_desc"], r["profile_sector"]) for r in review][:40])
print(f"  kept as Utilities only because the profile says so ({len(kept_check)}):",
      [(r["ticker"], r["sic_desc"], r["profile_industry"], r["n_util"]) for r in kept_check])
print("plan CSV:", plan_path)
if not APPLY:
    print("DRY RUN - nothing written. Re-run with --apply.")
    conn.rollback()
    sys.exit(0)

# Backup every row that will change, then update in one transaction.
bpath = os.path.join(OUT, f"utilities_fix_backup_{stamp}.csv.gz")
total = 0
with gzip.open(bpath, "wt", newline="") as f:
    w = csv.writer(f)
    w.writerow(["table", "id_or_ticker", "ticker", "old_sector", "new_sector"])
    for r in plan:
        t, new = r["ticker"], r["new"]
        cur.execute("SELECT ticker, sector FROM ticker_sectors WHERE UPPER(ticker) = %s", (t,))
        for tk, s in cur.fetchall():
            w.writerow(["ticker_sectors", tk, tk, s, new])
        cur.execute("""SELECT id, ticker, sector FROM predictions
                       WHERE UPPER(ticker) = %s AND sector IN ('Utilities', 'Energy') AND sector != %s""",
                    (t, new))
        rows_p = cur.fetchall()
        total += len(rows_p)
        for pid, tk, s in rows_p:
            w.writerow(["predictions", pid, tk, s, new])
print("backup written:", bpath, total, "prediction rows")

for r in plan:
    t, new = r["ticker"], r["new"]
    cur.execute("UPDATE ticker_sectors SET sector = %s WHERE UPPER(ticker) = %s AND sector IN ('Utilities', 'Energy')",
                (new, t))
    cur.execute("""UPDATE predictions SET sector = %s
                   WHERE UPPER(ticker) = %s AND sector IN ('Utilities', 'Energy') AND sector != %s""",
                (new, t, new))
conn.commit()
print(f"APPLIED: {len(plan)} tickers, {total} predictions re-stamped.")
