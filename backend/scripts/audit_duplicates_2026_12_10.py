"""READ-ONLY audit (2026-12-10): duplicate tickers, duplicate analysts, ETF sectors.

Writes nothing to the database (the session is opened read-only). Produces:
  <out>/ticker_groups.csv     tickers that differ only by format (BRK.B / BRK-B / brk.b / $BRK.B)
  <out>/ticker_maybe.csv      weaker matches to review by eye (BRKB vs BRK.B, BTC vs BTC-USD)
  <out>/ticker_tables.csv     for each variant: rows in every table that has a ticker/symbol column
  <out>/analyst_pairs.csv     forecaster pairs whose names look like the same person
  <out>/etf_sectors.csv       ETF tickers: reference sector, how many calls fall back to it
  <out>/fk_tables.csv         every table/column that points at forecasters.id or a forecaster name
  <out>/summary.txt           counts

Usage:  python3 audit_duplicates_2026_12_10.py <out_dir>
Needs DATABASE_PUBLIC_URL in env."""
import csv, os, re, sys, unicodedata
from collections import Counter, defaultdict
import psycopg2

OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
conn.set_session(readonly=True, autocommit=False)
cur = conn.cursor()
cur.execute("SET statement_timeout = '180s'")
summary = []


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    summary.append(s)


def write(name, header, rows):
    with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


# ───────────────────────── 1. tickers ─────────────────────────
cur.execute("""
    SELECT ticker, COUNT(*),
           COUNT(*) FILTER (WHERE outcome IN ('hit','near','miss','correct','incorrect')),
           COUNT(*) FILTER (WHERE outcome = 'pending' OR outcome IS NULL OR outcome = ''),
           MIN(prediction_date)::date, MAX(prediction_date)::date,
           STRING_AGG(DISTINCT COALESCE(verified_by, '?'), '|')
    FROM predictions WHERE ticker IS NOT NULL GROUP BY ticker""")
tick = {r[0]: r[1:] for r in cur.fetchall()}
log(f"distinct prediction tickers: {len(tick)}")


def fmt_key(t):
    """Same instrument written differently: case, $, spaces, and . - / _ as class separator."""
    s = t.strip().upper().lstrip("$").replace(" ", "")
    s = re.sub(r"[\-/_:]", ".", s)
    s = re.sub(r"\.+", ".", s).strip(".")
    return s


groups = defaultdict(list)
for t in tick:
    groups[fmt_key(t)].append(t)
dup = {k: v for k, v in groups.items() if len(v) > 1}
rows = []
for k, vs in sorted(dup.items(), key=lambda kv: -sum(tick[t][0] for t in kv[1])):
    for t in sorted(vs, key=lambda t: -tick[t][0]):
        n, scored, pend, d0, d1, vb = tick[t]
        rows.append([k, t, n, scored, pend, d0, d1, vb])
write("ticker_groups.csv", ["key", "variant", "calls", "scored", "pending", "first", "last", "verified_by"], rows)
log(f"format-duplicate ticker groups: {len(dup)}, calls on non-dominant variants: "
    f"{sum(sum(tick[t][0] for t in vs) - max(tick[t][0] for t in vs) for vs in dup.values())}")

# Weaker matches: no-separator form (BRKB vs BRK.B) and crypto pair suffixes.
keys = set(groups)
maybe = []
for k in keys:
    if "." in k:
        flat = k.replace(".", "")
        if flat in keys and flat != k:
            maybe.append(("no_separator", k, flat))
    m = re.match(r"^([A-Z0-9]{2,10})\.?(USD|USDT|USDC)$", k)
    if m and m.group(1) in keys:
        maybe.append(("crypto_pair", m.group(1), k))
mrows = []
for kind, a, b in sorted(maybe):
    for t in groups[a] + groups[b]:
        n, scored, pend, d0, d1, vb = tick[t]
        mrows.append([kind, a, b, t, n, scored, pend, d0, d1, vb])
write("ticker_maybe.csv", ["kind", "key_a", "key_b", "variant", "calls", "scored", "pending", "first", "last", "verified_by"], mrows)
log(f"weaker ticker matches to review: {len(maybe)}")

# Every table with a ticker-like column: how many rows each variant has.
variants = sorted({t for vs in dup.values() for t in vs} | {t for _, a, b in maybe for t in groups[a] + groups[b]})
cur.execute("""
    SELECT table_name, column_name FROM information_schema.columns
    WHERE table_schema = 'public' AND data_type IN ('character varying', 'text')
      AND column_name IN ('ticker', 'symbol', 'pair_long_ticker', 'pair_short_ticker')
    ORDER BY 1, 2""")
cols = cur.fetchall()
trows = []
for tbl, col in cols:
    try:
        cur.execute(f'SELECT "{col}", COUNT(*) FROM "{tbl}" WHERE "{col}" = ANY(%s) GROUP BY 1', (variants,))
        for t, n in cur.fetchall():
            trows.append([tbl, col, t, n])
        conn.rollback()
    except Exception as e:
        conn.rollback()
        trows.append([tbl, col, "ERROR", str(e)[:200]])
write("ticker_tables.csv", ["table", "column", "variant", "rows"], trows)
log(f"tables with a ticker column: {len(cols)}")

# ───────────────────────── 2. analysts ─────────────────────────
cur.execute("""
    SELECT f.id, f.name, COALESCE(f.firm, ''), COALESCE(f.platform, ''), f.handle, COALESCE(f.slug, ''),
           f.created_at::date, s.n, s.scored, s.d0, s.d1, s.vb, s.tickers, s.ctx
    FROM forecasters f
    LEFT JOIN LATERAL (
        SELECT COUNT(*) AS n,
               COUNT(*) FILTER (WHERE outcome IN ('hit','near','miss','correct','incorrect')) AS scored,
               MIN(prediction_date)::date AS d0, MAX(prediction_date)::date AS d1,
               MODE() WITHIN GROUP (ORDER BY verified_by) AS vb,
               ARRAY_AGG(DISTINCT ticker) AS tickers,
               (ARRAY_AGG(context ORDER BY prediction_date DESC))[1] AS ctx
        FROM predictions p WHERE p.forecaster_id = f.id) s ON TRUE""")
F = {r[0]: r for r in cur.fetchall()}
log(f"forecasters: {len(F)}; platforms: {dict(Counter(r[3] for r in F.values()).most_common(12))}")

NICK = {}
for canon, alts in {
    "kenneth": "ken kenny", "michael": "mike mick", "william": "bill will billy", "robert": "rob bob bobby robbie",
    "james": "jim jimmy jamie", "thomas": "tom tommy", "david": "dave", "christopher": "chris",
    "matthew": "matt", "joseph": "joe joey", "daniel": "dan danny", "steven": "steve stephen stephan",
    "andrew": "andy drew", "anthony": "tony", "nicholas": "nick nicolas", "alexander": "alex",
    "benjamin": "ben", "samuel": "sam", "joshua": "josh", "jeffrey": "jeff geoffrey geoff jeffery",
    "gregory": "greg", "patrick": "pat", "timothy": "tim", "richard": "rick rich dick ricky",
    "edward": "ed eddie ted", "frederick": "fred", "jonathan": "jon john johnny", "katherine": "kate katie kathy catherine",
    "elizabeth": "liz beth betsy", "jennifer": "jen jenny", "zachary": "zach zack", "nathaniel": "nate nathan",
    "charles": "charlie chuck", "lawrence": "larry", "douglas": "doug", "raymond": "ray", "ronald": "ron",
    "donald": "don", "gerald": "jerry gerry", "philip": "phil phillip", "peter": "pete", "jacob": "jake",
    "frank": "francis", "albert": "al", "alan": "allen allan", "eric": "erik", "kristen": "kristin kirsten",
    "vincent": "vince", "walter": "walt", "kevin": "kev", "victor": "vic", "leonard": "len leo",
    "stuart": "stu stewart", "theodore": "theo", "susan": "sue", "deborah": "deb debbie debra",
    "rebecca": "becky", "margaret": "maggie peggy meg", "patricia": "patty trish", "jessica": "jess",
    "abraham": "abe", "mitchell": "mitch", "maxwell": "max", "terrence": "terry terence", "bradley": "brad",
    "harold": "harry hal", "henry": "hank", "jeremy": "jerry", "louis": "lou", "eugene": "gene",
}.items():
    NICK[canon] = canon
    for a in alts.split():
        NICK.setdefault(a, canon)
SUFFIX = {"jr", "sr", "ii", "iii", "iv", "cfa", "phd", "md", "cpa", "mba"}


def norm_tokens(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[^a-z\s\-']", " ", s).replace("'", "")
    toks = [t for t in re.split(r"[\s\-]+", s) if t and t not in SUFFIX]
    return toks


def first_canon(t):
    return NICK.get(t, t)


# Index by last name (only names with 2+ tokens; skip insiders' "LAST FIRST M" style by platform tag later).
by_last = defaultdict(list)
for fid, r in F.items():
    toks = norm_tokens(r[1])
    if len(toks) >= 2:
        by_last[toks[-1]].append((fid, toks))

pairs = []
for last, lst in by_last.items():
    if len(lst) < 2 or len(lst) > 400:
        continue
    for i in range(len(lst)):
        for j in range(i + 1, len(lst)):
            (a, ta), (b, tb) = lst[i], lst[j]
            ra, rb = F[a], F[b]
            fa, fb = ta[0], tb[0]
            if ta == tb:
                why = "same_name_after_cleanup"
            elif fa == fb and ta[-1] == tb[-1]:
                why = "middle_name_differs"
            elif first_canon(fa) == first_canon(fb):
                why = "nickname"
            elif (len(fa) == 1 and fb.startswith(fa)) or (len(fb) == 1 and fa.startswith(fb)):
                why = "initial"
            elif len(fa) >= 3 and len(fb) >= 3 and (fa.startswith(fb) or fb.startswith(fa)):
                why = "first_name_prefix"
            else:
                continue
            sa, sb = set(ra[12] or []), set(rb[12] or [])
            inter = len(sa & sb)
            jac = round(inter / len(sa | sb), 3) if (sa | sb) else 0
            overlap_dates = bool(ra[9] and rb[9] and ra[9] <= rb[10] and rb[9] <= ra[10])
            pairs.append([why, a, ra[1], ra[3], ra[2], ra[7] or 0, ra[8] or 0, ra[9], ra[10], ra[11],
                          b, rb[1], rb[3], rb[2], rb[7] or 0, rb[8] or 0, rb[9], rb[10], rb[11],
                          inter, jac, overlap_dates, ra[3] == rb[3],
                          ",".join(sorted(sa & sb)[:15]), (ra[13] or "")[:120], (rb[13] or "")[:120]])
pairs.sort(key=lambda p: (p[22] is False, -p[20], -(p[5] + p[14])))
write("analyst_pairs.csv",
      ["why", "id_a", "name_a", "platform_a", "firm_a", "calls_a", "scored_a", "first_a", "last_a", "source_a",
       "id_b", "name_b", "platform_b", "firm_b", "calls_b", "scored_b", "first_b", "last_b", "source_b",
       "shared_tickers", "ticker_jaccard", "dates_overlap", "same_platform", "shared_sample",
       "latest_context_a", "latest_context_b"], pairs)
log(f"analyst name-variant pairs: {len(pairs)}; by reason: {dict(Counter(p[0] for p in pairs))}; "
    f"same platform & shared tickers>=3: {sum(1 for p in pairs if p[22] and p[19] >= 3)}")

# Exact same display name on different ids (case-insensitive) — could be two people.
cur.execute("""SELECT LOWER(TRIM(name)), COUNT(*), ARRAY_AGG(id ORDER BY id), ARRAY_AGG(COALESCE(platform,'') ORDER BY id)
               FROM forecasters GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 2 DESC""")
same = cur.fetchall()
write("analyst_same_name.csv", ["name", "count", "ids", "platforms"], same)
log(f"identical names on different forecaster ids: {len(same)}")

# Where forecaster ids / names are referenced (needed for a safe merge).
cur.execute("""
    SELECT tc.table_name, kcu.column_name, rc.delete_rule
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema
    JOIN information_schema.constraint_column_usage ccu ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
    JOIN information_schema.referential_constraints rc ON rc.constraint_name = tc.constraint_name AND rc.constraint_schema = tc.table_schema
    WHERE tc.constraint_type = 'FOREIGN KEY' AND ccu.table_name = 'forecasters' AND tc.table_schema = 'public'""")
fks = [("fk",) + r for r in cur.fetchall()]
cur.execute("""SELECT table_name, column_name, data_type FROM information_schema.columns
               WHERE table_schema = 'public' AND (column_name LIKE '%%forecaster%%' OR column_name LIKE '%%analyst%%')""")
fks += [("column",) + r for r in cur.fetchall()]
write("fk_tables.csv", ["kind", "table", "column", "rule_or_type"], fks)

# ───────────────────────── 3. ETF sectors ─────────────────────────
cur.execute("""
    SELECT g.ticker, COALESCE(ts.sector, ''), COALESCE(cp.sector, ''), cp.is_etf, COALESCE(cp.company_name, ''),
           g.n, g.n_empty
    FROM (SELECT ticker, COUNT(*) AS n,
                 COUNT(*) FILTER (WHERE COALESCE(sector, '') IN ('', 'Other')) AS n_empty
          FROM predictions GROUP BY ticker) g
    LEFT JOIN ticker_sectors ts ON ts.ticker = g.ticker
    LEFT JOIN company_profiles cp ON cp.ticker = g.ticker
    WHERE cp.is_etf IS TRUE OR g.ticker IN ('SPY','QQQ','DIA','IWM','VOO','VTI','IVV','GLD','SLV','TLT','ARKK',
          'XLK','XLF','XLE','XLV','XLI','XLY','XLP','XLU','XLB','XLRE','XLC','SMH','SOXX','KRE','XBI','HYG','EEM','EFA')
    ORDER BY g.n DESC""")
etf = cur.fetchall()
write("etf_sectors.csv", ["ticker", "ticker_sectors.sector", "company_profiles.sector", "is_etf", "name", "calls", "calls_without_own_sector"], etf)
log(f"ETF tickers with calls: {len(etf)}; calls on them: {sum(r[5] for r in etf)}")
fb = Counter()
for r in etf:
    if r[1]:
        fb[r[1]] += r[6]
log(f"  fallback calls by reference sector: {dict(fb.most_common())}")
try:
    cur.execute("SELECT * FROM sector_etf_aliases ORDER BY 1 LIMIT 200")
    write("sector_etf_aliases.csv", [d[0] for d in cur.description], cur.fetchall())
except Exception as e:
    conn.rollback()
    log("sector_etf_aliases read failed:", e)

conn.rollback()
conn.close()
with open(os.path.join(OUT, "summary.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(summary) + "\n")
print("done ->", OUT)
