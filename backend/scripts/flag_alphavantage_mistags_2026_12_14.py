"""Hide calls the Alpha Vantage news job filed under the wrong stock (2026-12-14).

The job asked the feed for one ticker (e.g. NVDA) and filed every returned
article under it, so the NVDA page carried calls whose headline is about
Hormel, Ecolab, Intel, Equinix... (fixed at ingest in jobs/rss_scrapers.py).

This script finds every verified_by='alphavantage' call whose headline does
not name its stock (services/article_ticker.title_is_about) and sets
is_ambiguous_symbol = TRUE on it. That flag already means "can't be reliably
attributed to this stock": the row stays in the database, is hidden from
every page, list and score, and the fix can be undone by setting the flag
back. No locked field (ticker, direction, target, date, source) changes, so
the locked record is untouched.

Usage:  python3 flag_alphavantage_mistags_2026_12_14.py <out_dir>           # dry run, read-only
        python3 flag_alphavantage_mistags_2026_12_14.py <out_dir> --apply   # backup CSV, then one UPDATE
Needs DATABASE_PUBLIC_URL in env. Undo: UPDATE predictions SET is_ambiguous_symbol = FALSE
WHERE id = ANY(<ids in the backup file>)."""
import csv, gzip, importlib.util, os, sys, tempfile, time, urllib.request
from collections import Counter, defaultdict
import psycopg2

OUT = sys.argv[1]; APPLY = "--apply" in sys.argv
os.makedirs(OUT, exist_ok=True)
BRANCH = os.environ.get("EIDOLUM_BRANCH", "alphavantage-mistags")
RAW = f"https://raw.githubusercontent.com/nimrodryder/eidolum/{BRANCH}/backend/{{f}}"


def _load(rel, name):
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", rel)
    p = here if os.path.exists(here) else None
    if not p:
        d = tempfile.mkdtemp(); p = os.path.join(d, os.path.basename(rel))
        urllib.request.urlretrieve(RAW.format(f=rel), p)
    spec = importlib.util.spec_from_file_location(name, p); m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m); return m


title_is_about = _load("services/article_ticker.py", "article_ticker_new").title_is_about

conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
if not APPLY:
    conn.set_session(readonly=True)  # dry run cannot write, even by mistake
cur = conn.cursor()
cur.execute("SET statement_timeout = '300s'")

cur.execute("""SELECT p.id, p.ticker, p.prediction_date::date, p.direction, p.outcome,
                      COALESCE(p.exact_quote, p.context, ''), p.source_url, f.name,
                      COALESCE(p.is_ambiguous_symbol, FALSE)
               FROM predictions p LEFT JOIN forecasters f ON f.id = p.forecaster_id
               WHERE p.verified_by = 'alphavantage'
               ORDER BY p.ticker, p.prediction_date""")
rows = cur.fetchall()

wrong, right = [], []
for r in rows:
    (wrong if not title_is_about(r[5], r[1]) else right).append(r)
to_flag = [r for r in wrong if not r[8]]

per = defaultdict(Counter)
for r in rows:
    per[r[1]]["all"] += 1
for r in wrong:
    per[r[1]]["wrong"] += 1
print(f"Alpha Vantage calls: {len(rows)}; headline not about the stock: {len(wrong)} "
      f"(already hidden: {len(wrong) - len(to_flag)}); to hide now: {len(to_flag)}")
print("Outcomes of the calls to hide:", dict(Counter(r[4] for r in to_flag)))
print("Per stock (wrong / all):")
for t in sorted(per, key=lambda t: -per[t]["wrong"]):
    print(f"  {t}: {per[t]['wrong']} / {per[t]['all']}")

cols = ["id", "ticker", "date", "direction", "outcome", "headline", "source_url", "forecaster", "already_hidden"]
for name, data in (("to_hide.csv", wrong), ("kept.csv", right)):
    with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(cols); w.writerows(data)
print("lists written:", os.path.join(OUT, "to_hide.csv"), "and kept.csv")

if not APPLY:
    print("DRY RUN - nothing written. Re-run with --apply."); conn.rollback(); sys.exit(0)

ids = [r[0] for r in to_flag]
stamp = time.strftime("%Y%m%d_%H%M%S")
bpath = os.path.join(OUT, f"alphavantage_mistags_backup_{stamp}.csv.gz")
with gzip.open(bpath, "wt", newline="") as f:
    w = csv.writer(f); w.writerow(["id", "is_ambiguous_symbol_before", "row_json"])
    if ids:
        cur.execute("SELECT id, COALESCE(is_ambiguous_symbol, FALSE), row_to_json(p)::text "
                    "FROM predictions p WHERE id = ANY(%s)", (ids,))
        w.writerows(cur.fetchall())
print("backup written:", bpath)
if ids:
    cur.execute("UPDATE predictions SET is_ambiguous_symbol = TRUE "
                "WHERE id = ANY(%s) AND verified_by = 'alphavantage' "
                "AND COALESCE(is_ambiguous_symbol, FALSE) = FALSE", (ids,))
    print("calls hidden:", cur.rowcount)
conn.commit()
print("APPLIED. Pages update within minutes; cached expert stats refresh on the worker's 2-hour run.")
