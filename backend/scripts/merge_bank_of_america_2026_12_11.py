"""Merge the two Wall St records of Bank of America into one (2026-12-11).

  id 854 "B of A Securities"  (Benzinga's name for the firm, ~15.8k calls)
  id 4   "Bank of America"    (other feeds incl. MarketBeat, ~3.8k calls)

Keeper: id 854 (more calls, older links keep working), renamed to
"Bank of America" so search, the name-based feed lookup
(jobs/prediction_validator.FORECASTER_ALIASES) and links by name find it.
Every row pointing at id 4 moves to 854; a call stored under both records
(same ticker, direction and day) is kept once; then id 4 is deleted.

Usage:  python3 merge_bank_of_america_2026_12_11.py <backup_dir>          # dry run, read-only
        python3 merge_bank_of_america_2026_12_11.py <backup_dir> --apply  # backup CSV.gz, then one transaction
Needs DATABASE_PUBLIC_URL in env."""
import csv, gzip, os, sys, time
import psycopg2

OUT = sys.argv[1]; APPLY = "--apply" in sys.argv
os.makedirs(OUT, exist_ok=True)
KEEP, DUP, NEW_NAME = 854, 4, "Bank of America"
REF_TABLES = ["predictions", "videos", "activity_feed", "user_follows", "disclosed_positions",
              "disclosures", "youtube_channel_meta", "prediction_alpha_13w"]

conn = psycopg2.connect(os.environ["DATABASE_PUBLIC_URL"])
if not APPLY:
    conn.set_session(readonly=True)  # dry run cannot write, even by mistake
cur = conn.cursor()
cur.execute("SET statement_timeout = '300s'")

cur.execute("SELECT id, name, platform, total_predictions FROM forecasters WHERE id IN (%s, %s) ORDER BY id",
            (DUP, KEEP))
rows = cur.fetchall()
print("records:", rows)
names = {r[0]: r[1] for r in rows}
if names.get(KEEP) != "B of A Securities" or names.get(DUP) != "Bank of America" \
        or any(r[2] != "institutional" for r in rows):
    sys.exit("STOP: ids/names are not what this script expects.")

cur.execute("""SELECT forecaster_id, COUNT(*), MIN(prediction_date)::date, MAX(prediction_date)::date
               FROM predictions WHERE forecaster_id IN (%s, %s) GROUP BY 1 ORDER BY 1""", (DUP, KEEP))
print("calls per record (count, first, last):", cur.fetchall())

# The same call filed under both records: keep the keeper's row.
cur.execute("""SELECT d.id FROM predictions d
               WHERE d.forecaster_id = %s AND EXISTS (
                 SELECT 1 FROM predictions k WHERE k.forecaster_id = %s AND k.ticker = d.ticker
                   AND k.direction IS NOT DISTINCT FROM d.direction
                   AND k.prediction_date::date = d.prediction_date::date)""", (DUP, KEEP))
twin_ids = [r[0] for r in cur.fetchall()]
print("calls stored under both records (removed from the duplicate):", len(twin_ids))

ref_counts = {}
for t in REF_TABLES:
    try:
        cur.execute("SAVEPOINT r") if APPLY else None
        cur.execute(f"SELECT COUNT(*) FROM {t} WHERE forecaster_id = %s", (DUP,))
        ref_counts[t] = cur.fetchone()[0]
        cur.execute("RELEASE SAVEPOINT r") if APPLY else None
    except Exception as e:
        if APPLY:
            cur.execute("ROLLBACK TO SAVEPOINT r")
        else:
            conn.rollback(); cur.execute("SET statement_timeout = '300s'")
        ref_counts[t] = f"skip ({e.__class__.__name__})"
print("rows pointing at id 4:", ref_counts)
for t in ("analyst_subscriptions", "notification_queue"):
    cur.execute(f"SELECT COUNT(*) FROM {t} WHERE forecaster_name IN (%s, %s)", ("Bank of America", "B of A Securities"))
    print(f"{t} rows naming either record:", cur.fetchone()[0])

if not APPLY:
    print("DRY RUN - nothing written. Re-run with --apply."); conn.rollback(); sys.exit(0)

stamp = time.strftime("%Y%m%d_%H%M%S")
bpath = os.path.join(OUT, f"bofa_merge_backup_{stamp}.csv.gz")
with gzip.open(bpath, "wt", newline="") as f:
    w = csv.writer(f)
    w.writerow(["table", "key", "column", "old_value", "new_value", "row_json"])
    for t in REF_TABLES:
        if isinstance(ref_counts.get(t), int) and ref_counts[t]:
            cur.execute(f"SELECT row_to_json(x)::text FROM {t} x WHERE forecaster_id = %s", (DUP,))
            for (js,) in cur.fetchall():
                w.writerow([t, "row", "forecaster_id", DUP, KEEP, js])
    cur.execute("SELECT row_to_json(f)::text FROM forecasters f WHERE id IN (%s, %s)", (DUP, KEEP))
    for (js,) in cur.fetchall():
        w.writerow(["forecasters", "row_before", "json", js, ""])
print("backup written:", bpath)

if twin_ids:
    cur.execute("DELETE FROM prediction_alpha_13w WHERE prediction_id = ANY(%s)", (twin_ids,))
    cur.execute("DELETE FROM predictions WHERE id = ANY(%s)", (twin_ids,))
    print("twin calls deleted:", cur.rowcount)
cur.execute("""DELETE FROM user_follows d WHERE d.forecaster_id = %s AND EXISTS (
                 SELECT 1 FROM user_follows k WHERE k.forecaster_id = %s AND k.user_email = d.user_email)""",
            (DUP, KEEP))
for t in REF_TABLES:
    if isinstance(ref_counts.get(t), int) and ref_counts[t]:
        cur.execute(f"UPDATE {t} SET forecaster_id = %s WHERE forecaster_id = %s", (KEEP, DUP))
        print(f"{t}: {cur.rowcount} rows moved")
cur.execute("DELETE FROM forecasters WHERE id = %s", (DUP,))
cur.execute("UPDATE forecasters SET name = %s WHERE id = %s", (NEW_NAME, KEEP))
for old in ("B of A Securities",):
    cur.execute("""UPDATE analyst_subscriptions s SET forecaster_name = %s WHERE s.forecaster_name = %s
                   AND NOT EXISTS (SELECT 1 FROM analyst_subscriptions k WHERE k.forecaster_name = %s
                   AND (k.user_id = s.user_id OR k.email = s.email))""", (NEW_NAME, old, NEW_NAME))
    cur.execute("DELETE FROM analyst_subscriptions WHERE forecaster_name = %s", (old,))
    cur.execute("UPDATE notification_queue SET forecaster_name = %s WHERE forecaster_name = %s", (NEW_NAME, old))
conn.commit()
print("APPLIED. id 854 is now 'Bank of America'; its cached stats refresh on the worker's 2-hour stats run.")
