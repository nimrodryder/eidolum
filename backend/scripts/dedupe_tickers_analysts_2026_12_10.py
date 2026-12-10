"""Merge duplicate tickers and analysts, fix ETF reference sectors (2026-12-10).

Three fixes, nothing else:
  A. Tickers: predictions stored under a second spelling of the same stock
     (BRK/B, BRK-B, BRKB -> BRK.B; LGF-B -> LGF.B; RDS-A, RDSA -> RDS.A;
     RDS-B -> RDS.B; MNMD. -> MNMD). Rule = utils/ticker.canonical_ticker.
  B. Analysts: Wall St forecasters that are one person under two spellings
     ("Ken Goldman" / "Kenneth Goldman", "Heiko Ihle" / "Heiko F. Ihle").
     Grouped by services/forecaster_names.person_key, and only joined when
     the two profiles share at least one covered ticker or the surname is
     rare (no other analyst profile has it), plus a short
     hand-checked list of first-initial names (M. Binetti -> Michael
     Binetti). The profile with more calls keeps its id/URL; every
     reference to the other ids moves to it, then the empty duplicates are
     deleted. Firms, insiders, Congress, YouTube and X are never touched.
  C. ETF reference rows: ticker_sectors for ETFs that carry the issuer's
     sector (SPY/QQQ/SH/VXX/GRIN -> 'ETF'; the Grayscale BTC/ETH trusts
     -> 'Crypto'), so their calls stop counting in Financial Services.

Usage:  python3 dedupe_tickers_analysts_2026_12_10.py <backup_dir>          # dry run, writes nothing
        python3 dedupe_tickers_analysts_2026_12_10.py <backup_dir> --apply  # backup CSV.gz, then one transaction
Needs DATABASE_PUBLIC_URL in env."""
import csv, gzip, importlib.util, os, sys, tempfile, time, urllib.request
from collections import defaultdict
import psycopg2

OUT = sys.argv[1]; APPLY = "--apply" in sys.argv
os.makedirs(OUT, exist_ok=True)
BRANCH = os.environ.get("EIDOLUM_BRANCH", "dedupe-tickers-analysts")
RAW = f"https://raw.githubusercontent.com/nimrodryder/eidolum/{BRANCH}/backend/{{f}}"


def _load(rel, name):
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", rel)
    p = here if os.path.exists(here) else None
    if not p:
        d = tempfile.mkdtemp(); p = os.path.join(d, os.path.basename(rel))
        urllib.request.urlretrieve(RAW.format(f=rel), p)
    spec = importlib.util.spec_from_file_location(name, p); m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m); return m


names = _load("services/forecaster_names.py", "forecaster_names_new")
person_key = names.person_key

TICKER_FIX = {"BRK/B": "BRK.B", "BRK-B": "BRK.B", "BRKB": "BRK.B", "LGF-B": "LGF.B",
              "RDS-A": "RDS.A", "RDSA": "RDS.A", "RDS-B": "RDS.B", "MNMD.": "MNMD"}
# First-initial profiles from an old harvest, checked by hand against the
# full-name profile (shared tickers, same feed): (duplicate id, keeper id).
INITIAL_MERGES = [(8166, 681),   # M. Binetti -> Michael Binetti (12 shared tickers)
                  (8409, 847),   # M. Auster -> Martin Auster (5)
                  (8224, 1104),  # A. Kligerman -> Andrew Kligerman (3)
                  (8491, 985),   # M. Gupta -> Manav Gupta (2)
                  (3032, 5268)]  # C Muse -> C J Muse (9)
ETF_SECTOR_FIX = {"SPY": "ETF", "QQQ": "ETF", "SH": "ETF", "VXX": "ETF", "GRIN": "ETF",
                  "BTC": "Crypto", "ETH": "Crypto"}
ANALYST_PLATFORMS = ("institutional", "article")

conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
if not APPLY:
    conn.set_session(readonly=True)  # dry run cannot write, even by mistake
cur = conn.cursor()
cur.execute("SET statement_timeout = '300s'")

# ── A. tickers ──
cur.execute("SELECT ticker, COUNT(*) FROM predictions WHERE ticker = ANY(%s) GROUP BY 1", (list(TICKER_FIX),))
tick_plan = cur.fetchall()
print("A. tickers:", sum(n for _, n in tick_plan), "predictions:",
      ", ".join(f"{t}->{TICKER_FIX[t]} ({n})" for t, n in sorted(tick_plan)))

# ── B. analysts ──
cur.execute("""SELECT f.id, f.name, COUNT(p.id), ARRAY_REMOVE(ARRAY_AGG(DISTINCT p.ticker), NULL),
                      MODE() WITHIN GROUP (ORDER BY p.verified_by)
               FROM forecasters f LEFT JOIN predictions p ON p.forecaster_id = f.id
               WHERE f.platform = ANY(%s) GROUP BY f.id, f.name""", (list(ANALYST_PLATFORMS),))
# Profiles fed by X/YouTube/other non-rating feeds are a different kind of
# account even when platform says institutional (e.g. 'Ray Myers' from X vs
# analyst 'Raymond Myers'): never merged.
F = {r[0]: {"name": r[1], "n": r[2], "tickers": set(r[3] or [])} for r in cur.fetchall()
     if r[4] is None or r[4] in ("massive_benzinga", "fmp_grades", "fmp_pt", "benzinga")}
by_key = defaultdict(list)
for fid, r in F.items():
    k = person_key(r["name"])
    if k:
        by_key[k].append(fid)
parent = {}
def find(x):
    while parent.get(x, x) != x:
        x = parent[x]
    return x
def union(a, b):
    ra, rb = find(a), find(b)
    if ra != rb:
        parent[rb] = ra
# Surname rarity: how many analyst profiles carry each last name. A rare
# surname (every profile with it is in this name group, e.g. Harter, Rezvan)
# is safe to join even without a shared ticker; a common one (Brown, Miller,
# Jones, Wang) needs at least one shared ticker as evidence.
surname_count = defaultdict(int)
for fid, r in F.items():
    ln = names.last_name(r["name"])
    if ln:
        surname_count[ln] += 1
skipped_no_overlap = []
for k, ids in by_key.items():
    rare = surname_count[k.split(" ", 1)[1]] <= len(ids)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = ids[i], ids[j]
            if (F[a]["tickers"] & F[b]["tickers"]) or rare:
                union(a, b)
            else:
                skipped_no_overlap.append((k, a, F[a]["name"], b, F[b]["name"]))
for dup, keep in INITIAL_MERGES:
    if dup in F and keep in F:
        union(keep, dup)
groups = defaultdict(list)
for fid in F:
    groups[find(fid)].append(fid)
merges = []  # (keeper, [dups])
for members in groups.values():
    if len(members) < 2:
        continue
    keeper = max(members, key=lambda x: (F[x]["n"], -x))
    merges.append((keeper, sorted(m for m in members if m != keeper)))
merges.sort(key=lambda m: -sum(F[x]["n"] for x in [m[0]] + m[1]))
dup_ids = [d for _, ds in merges for d in ds]
remap = {d: k for k, ds in merges for d in ds}
print(f"B. analysts: {len(merges)} people had {len(merges) + len(dup_ids)} profiles; "
      f"{sum(F[d]['n'] for d in dup_ids)} calls move to the kept profile")
for k, ds in merges[:400]:
    print(f"   keep {k} {F[k]['name']!r} ({F[k]['n']}) <- " + ", ".join(f"{d} {F[d]['name']!r} ({F[d]['n']})" for d in ds))
print(f"   not merged (same name key, common surname, no shared ticker): {len(skipped_no_overlap)}")
for s in skipped_no_overlap[:60]:
    print("     ", s)

# Same call recorded under both spellings (would count twice after the merge).
twin_ids = []
if dup_ids:
    cur.execute("""
        WITH m(dup, keep) AS (SELECT * FROM UNNEST(%s::int[], %s::int[]))
        SELECT d.id FROM predictions d JOIN m ON m.dup = d.forecaster_id
        WHERE EXISTS (SELECT 1 FROM predictions k WHERE k.forecaster_id = m.keep
                      AND k.ticker = d.ticker AND k.direction = d.direction
                      AND k.prediction_date::date = d.prediction_date::date)
          AND NOT EXISTS (SELECT 1 FROM saved_predictions sp WHERE sp.prediction_id = d.id)""",
                (list(remap), list(remap.values())))
    twin_ids = [r[0] for r in cur.fetchall()]
print(f"   calls on a duplicate that the kept profile already has (same ticker, direction, day), "
      f"removed so they don't count twice: {len(twin_ids)}")

# Tables that reference forecasters (found by the 2026-12-10 audit).
REF_TABLES = ["predictions", "videos", "activity_feed", "user_follows", "disclosed_positions",
              "disclosures", "youtube_channel_meta", "prediction_alpha_13w"]
ref_counts = {}
for t in REF_TABLES:
    try:
        cur.execute(f"SELECT COUNT(*) FROM {t} WHERE forecaster_id = ANY(%s)", (dup_ids,))
        ref_counts[t] = cur.fetchone()[0]
    except Exception as e:
        conn.rollback(); cur.execute("SET statement_timeout = '300s'"); ref_counts[t] = f"skip ({e.__class__.__name__})"
print("   rows pointing at duplicate profiles:", ref_counts)
name_map = {F[d]["name"]: F[k]["name"] for d, k in remap.items()}
for t in ("analyst_subscriptions", "notification_queue"):
    cur.execute(f"SELECT COUNT(*) FROM {t} WHERE forecaster_name = ANY(%s)", (list(name_map),))
    print(f"   {t} rows naming a duplicate: {cur.fetchone()[0]}")

# ── C. ETF reference sectors ──
cur.execute("SELECT ticker, sector FROM ticker_sectors WHERE ticker = ANY(%s)", (list(ETF_SECTOR_FIX),))
etf_plan = [(t, s, ETF_SECTOR_FIX[t]) for t, s in cur.fetchall() if s != ETF_SECTOR_FIX[t]]
print("C. ETF reference rows:", ", ".join(f"{t}: {s} -> {n}" for t, s, n in etf_plan))

if not APPLY:
    print("DRY RUN - nothing written. Re-run with --apply."); conn.rollback(); sys.exit(0)

# ── backup ──
stamp = time.strftime("%Y%m%d_%H%M%S")
bpath = os.path.join(OUT, f"dedupe_backup_{stamp}.csv.gz")
with gzip.open(bpath, "wt", newline="") as f:
    w = csv.writer(f)
    w.writerow(["table", "key", "column", "old_value", "new_value", "row_json"])
    cur.execute("SELECT id, ticker FROM predictions WHERE ticker = ANY(%s)", (list(TICKER_FIX),))
    for i, t in cur.fetchall():
        w.writerow(["predictions", i, "ticker", t, TICKER_FIX[t]])
    for t in REF_TABLES:
        if not isinstance(ref_counts.get(t), int) or not ref_counts[t]:
            continue
        cur.execute(f"SELECT forecaster_id, row_to_json(x)::text FROM {t} x WHERE forecaster_id = ANY(%s)", (dup_ids,))
        for fid, js in cur.fetchall():
            w.writerow([t, "row", "forecaster_id", fid, remap[fid], js])
    for t in ("analyst_subscriptions", "notification_queue"):
        cur.execute(f"SELECT row_to_json(x)::text FROM {t} x WHERE forecaster_name = ANY(%s)", (list(name_map),))
        for (js,) in cur.fetchall():
            w.writerow([t, "row", "forecaster_name", "", "", js])
    cur.execute("SELECT id, row_to_json(p)::text FROM predictions p WHERE id = ANY(%s)", (twin_ids,))
    for i, js in cur.fetchall():
        w.writerow(["predictions", i, "deleted_twin", "", "", js])
    cur.execute("SELECT row_to_json(f)::text FROM forecasters f WHERE id = ANY(%s)", (dup_ids,))
    for (js,) in cur.fetchall():
        w.writerow(["forecasters", "deleted_row", "json", js, ""])
    for t, s, n in etf_plan:
        w.writerow(["ticker_sectors", t, "sector", s, n])
print("backup written:", bpath)

# ── apply, one transaction ──
for old, new in TICKER_FIX.items():
    cur.execute("UPDATE predictions SET ticker = %s WHERE ticker = %s", (new, old))
if twin_ids:
    cur.execute("""SELECT column_name FROM information_schema.columns
                   WHERE table_name = 'prediction_alpha_13w' AND column_name = 'prediction_id'""")
    if cur.fetchone():
        cur.execute("DELETE FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)", (twin_ids,))
    cur.execute("DELETE FROM predictions WHERE id = ANY(%s)", (twin_ids,))
    print(f"  twin calls deleted: {cur.rowcount}")
if dup_ids:
    keys, vals = list(remap), list(remap.values())
    # user_follows may already follow the kept profile: drop the duplicate follow first.
    try:
        cur.execute("SAVEPOINT uf")
        cur.execute("""DELETE FROM user_follows d USING UNNEST(%s::int[], %s::int[]) m(dup, keep)
                       WHERE d.forecaster_id = m.dup AND EXISTS (SELECT 1 FROM user_follows k
                       WHERE k.forecaster_id = m.keep AND k.user_email = d.user_email)""", (keys, vals))
        cur.execute("RELEASE SAVEPOINT uf")
    except Exception as e:
        cur.execute("ROLLBACK TO SAVEPOINT uf"); print("user_follows dedupe skipped:", e)
    for t in REF_TABLES:
        if not isinstance(ref_counts.get(t), int) or not ref_counts[t]:
            continue
        cur.execute(f"""UPDATE {t} x SET forecaster_id = m.keep
                        FROM UNNEST(%s::int[], %s::int[]) m(dup, keep) WHERE x.forecaster_id = m.dup""", (keys, vals))
        print(f"  {t}: {cur.rowcount} rows moved")
    for old, new in name_map.items():
        # Unique (user_id, name) / (email, name): someone already following the
        # kept name keeps that row and the duplicate row goes.
        cur.execute("""UPDATE analyst_subscriptions s SET forecaster_name = %s
                       WHERE s.forecaster_name = %s AND NOT EXISTS (
                         SELECT 1 FROM analyst_subscriptions k WHERE k.forecaster_name = %s
                         AND (k.user_id = s.user_id OR k.email = s.email))""", (new, old, new))
        cur.execute("DELETE FROM analyst_subscriptions WHERE forecaster_name = %s", (old,))
        cur.execute("UPDATE notification_queue SET forecaster_name = %s WHERE forecaster_name = %s", (new, old))
    cur.execute("DELETE FROM forecasters WHERE id = ANY(%s)", (dup_ids,))
    print(f"  forecasters deleted: {cur.rowcount}")
for t, s, n in etf_plan:
    cur.execute("UPDATE ticker_sectors SET sector = %s WHERE ticker = %s", (n, t))
conn.commit()
print("APPLIED. Cached stats for the kept profiles refresh on the worker's 2-hour stats run.")
