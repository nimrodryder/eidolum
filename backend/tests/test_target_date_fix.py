"""scripts/target_date_fix_2026_12_27.py: input checks, plan, drift refusal, apply, after-check, undo."""
import csv
import gzip
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts import target_date_fix_2026_12_27 as fx

COLS = ["action"] + list(fx.INPUT_COLS)


def _write_input(d, rows):
    p = os.path.join(d, "in.csv")
    with open(p, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLS})
    return p


def _write_excl(d, ids):
    p = os.path.join(d, "excl.txt")
    with open(p, "w") as fh:
        fh.write("# quote thread ids\n" + ",".join(str(i) for i in ids) + "\n# 999 in a comment is not an id\n")
    return p


BASE = [
    # 1: coin target lost thousands (bullish), scored hit
    {"id": 1, "source": "x", "ticker": "BTC", "direction": "bullish", "entry": "61685.8", "call_date": "2026-06-09",
     "old_target": "65.0", "new_target": "65000", "old_end": "2026-09-07", "new_end": "", "old_window_days": "90",
     "old_outcome": "hit", "codes": "target_scale"},
    # 2: YouTube end date, said "end of next year"
    {"id": 2, "source": "youtube", "ticker": "GOOGL", "direction": "bullish", "entry": "180", "call_date": "2025-07-16",
     "old_target": "", "new_target": "", "old_end": "2026-07-15", "new_end": "2026-12-31", "old_window_days": "364",
     "old_outcome": "miss", "codes": "window_youtube"},
    # 3: both; target unstored + end
    {"id": 3, "source": "x", "ticker": "RBLX", "direction": "bullish", "entry": "113.72", "call_date": "2025-10-31",
     "old_target": "", "new_target": "125", "old_end": "2026-10-31", "new_end": "2025-11-07", "old_window_days": "365",
     "old_outcome": "miss", "codes": "target_unstored|window_second_pass"},
    # 4: will drift (outcome changed in the db after the read)
    {"id": 4, "source": "youtube", "ticker": "NKE", "direction": "bullish", "entry": "76.66", "call_date": "2024-11-12",
     "old_target": "", "new_target": "100", "old_end": "2025-11-11", "new_end": "", "old_window_days": "364",
     "old_outcome": "miss", "codes": "target_unstored"},
    # 5: deferred now
    {"id": 5, "source": "youtube", "ticker": "AAA", "direction": "bullish", "entry": "10", "call_date": "2025-01-01",
     "old_target": "", "new_target": "12", "old_end": "2025-04-01", "new_end": "", "old_window_days": "90",
     "old_outcome": "hit", "codes": "target_unstored"},
]
RECHECK = [
    # 9: coin target lost thousands, right number not settled -> labelled being re-checked, 13-week row out
    {"action": "recheck", "id": 9, "source": "x", "ticker": "GEV", "direction": "bullish", "entry": "1040",
     "call_date": "2026-05-09", "old_target": "1.423", "old_end": "2026-08-07", "old_outcome": "miss",
     "codes": "target_scale"},
]
BAD = [
    {"id": 6, "source": "x", "ticker": "BTC", "direction": "bullish", "entry": "66276.8", "call_date": "2026-06-01",
     "old_target": "62.0", "new_target": "62000", "old_end": "2026-08-30", "old_outcome": "hit"},   # wrong side
    {"id": 7, "source": "youtube", "ticker": "SPY", "direction": "bullish", "entry": "600", "call_date": "2025-01-01",
     "old_target": "", "new_target": "700", "old_end": "2025-04-01", "old_outcome": "hit"},         # excluded id
    {"id": 8, "source": "youtube", "ticker": "Q", "direction": "bullish", "entry": "5", "call_date": "2025-05-01",
     "old_target": "", "new_end": "2025-04-01", "old_end": "2025-08-01", "old_outcome": "hit"},     # end before call
]


class TestInput(unittest.TestCase):
    def test_check_input_refuses_bad_rows(self):
        d = tempfile.mkdtemp()
        rows, problems, n = fx.read_input(_write_input(d, BASE + BAD), _write_excl(d, [7, 12345]))
        self.assertEqual(n, 2)                       # the id in a comment is not read
        self.assertEqual(sorted(r["id"] for r in rows), [1, 2, 3, 4, 5])
        self.assertEqual(sorted(i for i, _ in problems), [6, 7, 8])
        why = dict(problems)
        self.assertIn("wrong side", why[6])
        self.assertIn("exclusion", why[7])
        self.assertIn("before the call day", why[8])

    def test_unscored_rows_use_ref_price_for_the_side_check(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "in_ref.csv")
        cols = list(COLS) + ["ref_price"]
        base = dict(BASE[0], entry="", old_outcome="pending", new_end="")
        rows = [dict(base, id=21, new_target="79000", ref_price="66722"),   # ok
                dict(base, id=22, new_target="60000", ref_price="66722"),   # wrong side
                dict(base, id=23, new_target="79000", ref_price="")]        # no entry, no ref
        with open(p, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in cols})
        ok, problems, _ = fx.read_input(p, _write_excl(d, []))
        self.assertEqual([r["id"] for r in ok], [21])
        why = dict(problems)
        self.assertIn("wrong side", why[22])
        self.assertIn("no ref_price", why[23])

    def test_hard_max(self):
        d = tempfile.mkdtemp()
        many = [dict(BASE[0], id=1000 + k) for k in range(fx.HARD_MAX + 1)]
        with self.assertRaises(SystemExit):
            fx.read_input(_write_input(d, many), _write_excl(d, []))


def _local_pg_url():
    """These tests DROP the predictions table: run only against a local database."""
    from urllib.parse import urlparse
    url = os.environ.get("TEST_PG_URL") or ""
    return url if url and urlparse(url).hostname in ("localhost", "127.0.0.1", "::1") else ""


@unittest.skipUnless(_local_pg_url(), "TEST_PG_URL not set or not a local database")
class TestOnPostgres(unittest.TestCase):
    def setUp(self):
        import psycopg2
        os.environ["DATABASE_URL"] = os.environ["TEST_PG_URL"]
        self.conn = psycopg2.connect(os.environ["TEST_PG_URL"])
        c = self.conn.cursor()
        c.execute("DROP TABLE IF EXISTS predictions, prediction_alpha_13w")
        c.execute("""CREATE TABLE prediction_alpha_13w (prediction_id bigint PRIMARY KEY, forecaster_id bigint,
            alpha_13w real, entry_date date)""")
        c.execute("INSERT INTO prediction_alpha_13w VALUES (9, 16, -4.5, '2026-05-11'), (1, 11, 2.0, '2026-06-10')")
        c.execute("""CREATE TABLE predictions (id int PRIMARY KEY, ticker text, direction text, target_price float,
            entry_price float, prediction_date timestamp, evaluation_date timestamp, window_days int, outcome text,
            actual_return float, sp500_return float, alpha float, evaluated_at timestamp, evaluation_summary text,
            evaluation_deferred boolean, evaluation_deferred_reason text, source_type text,
            source_verbatim_quote text, exact_quote text, forecaster_id int)""")
        c.execute("""INSERT INTO predictions VALUES
          (1,'BTC','bullish',65.0,61685.8,'2026-06-09 14:03:11.250000','2026-09-07 14:03:11.25',90,'hit',
           5.1,1.0,4.1,'2026-09-08 01:00:00','up 5%',FALSE,NULL,'x','looking for 65-66k',NULL,11),
          (2,'GOOGL','bullish',NULL,180,'2025-07-16 10:00:00','2026-07-15 10:00:00',364,'miss',
           -2.0,3.0,-5.0,'2026-07-16 01:00:00','down 2%',FALSE,NULL,'youtube','by the end of next year',NULL,12),
          (3,'RBLX','bullish',NULL,113.72,'2025-10-31 20:00:00','2026-10-31 20:00:00',365,'miss',
           -9.0,10.0,-19.0,'2026-11-01 01:00:00','down',NULL,NULL,'x','next week ... at least 125',NULL,13),
          (4,'NKE','bullish',NULL,76.66,'2024-11-12 09:00:00','2025-11-11 09:00:00',364,'hit',
           1.0,1.0,0.0,'2025-11-12 01:00:00','re-scored since the read',FALSE,NULL,'youtube','100 plus',NULL,14),
          (5,'AAA','bullish',NULL,10,'2025-01-01 09:00:00','2025-04-01 09:00:00',90,'hit',
           1.0,1.0,0.0,'2025-04-02 01:00:00','x',TRUE,'rechecking:other','youtube','12',NULL,15),
          (9,'GEV','bullish',1.423,1040,'2026-05-09 12:00:00','2026-08-07 12:00:00',90,'miss',
           -4.8,1.0,-5.8,'2026-08-08 01:00:00','down 4.8%',NULL,NULL,'x','short term $1.423',NULL,16)""")
        self.conn.commit()
        self.d = tempfile.mkdtemp()
        self.inp = _write_input(self.d, BASE + RECHECK + BAD)
        self.excl = _write_excl(self.d, [7])
        self.out = os.path.join(self.d, "run")
        self.p_vis = patch.object(fx, "visible_ids", lambda cur, ids: set(ids))
        self.p_vis.start()

    def tearDown(self):
        self.p_vis.stop()
        self.conn.close()

    def _row(self, i):
        c = self.conn.cursor()
        c.execute("SELECT target_price, evaluation_date, window_days, outcome, actual_return, evaluated_at, "
                  "evaluation_summary FROM predictions WHERE id=%s", (i,))
        r = c.fetchone()
        self.conn.rollback()
        return r

    def _plan(self):
        fx.main(["plan", "--input", self.inp, "--exclude", self.excl, "--out", self.out])
        with open(os.path.join(self.out, "summary.json")) as fh:
            return json.load(fh)

    def test_plan_apply_check_undo(self):
        s = self._plan()
        self.assertEqual(s["rows_to_change"], 4)                         # 1, 2, 3 fix; 9 recheck
        self.assertEqual((s["fix_rows"], s["recheck_rows"], s["recheck_13w_rows_to_take_out"]), (3, 1, 1))
        with open(os.path.join(self.out, "refused.csv")) as fh:
            ref = {int(r["id"]): r["why"] for r in csv.DictReader(fh)}
        self.assertEqual(sorted(ref), [4, 5, 6, 7, 8])
        self.assertIn("outcome", ref[4])
        self.assertIn("deferred", ref[5])
        # the plan file is the same when made twice from the same data
        sha = s["plan_sha256"]
        self.assertEqual(self._plan()["plan_sha256"], sha)
        # nothing written by the plan
        self.assertEqual(self._row(1)[0], 65.0)

        with self.assertRaises(SystemExit):                              # wrong count
            fx.main(["apply", self.out, "--confirm", sha, "--max", "5", "--approved-by", "m1"])
        with self.assertRaises(SystemExit):                              # wrong sha
            fx.main(["apply", self.out, "--confirm", "0" * 64, "--max", "4", "--approved-by", "m1"])
        with self.assertRaises(SystemExit):                              # no approval id
            fx.main(["apply", self.out, "--confirm", sha, "--max", "4"])
        fx.main(["apply", self.out, "--confirm", sha, "--max", "4", "--approved-by", "m1"])

        r1 = self._row(1)
        self.assertEqual(r1[0], 65000.0)
        self.assertEqual(r1[2], 90)                                      # end unchanged
        self.assertEqual(r1[3], "pending")
        self.assertIsNone(r1[4]); self.assertIsNone(r1[5]); self.assertIsNone(r1[6])
        r2 = self._row(2)
        self.assertIsNone(r2[0])
        self.assertEqual(str(r2[1]), "2026-12-31 10:00:00")              # call's time of day kept
        self.assertEqual(r2[2], 533)
        r3 = self._row(3)
        self.assertEqual((r3[0], str(r3[1]), r3[2]), (125.0, "2025-11-07 20:00:00", 7))
        self.assertEqual(self._row(4)[3], "hit")                         # refused row untouched
        r9 = self._row(9)
        self.assertEqual((r9[0], r9[3], r9[6]), (1.423, "unresolved", fx.RECHECK_TEXT))   # no value set
        c = self.conn.cursor()
        c.execute("SELECT evaluation_deferred, evaluation_deferred_reason FROM predictions WHERE id=9")
        self.assertEqual(c.fetchone(), (True, "rechecking:target_date:target_scale"))
        c.execute("SELECT prediction_id FROM prediction_alpha_13w ORDER BY 1")
        self.assertEqual([r[0] for r in c.fetchall()], [1])                # 13-week row of 9 out, 1 kept
        self.conn.rollback()
        self.assertEqual(fx.main(["after-check", self.out]), 0)

        # evaluator scores row 1 again: after-check still passes, undo still restores it
        c = self.conn.cursor()
        c.execute("UPDATE predictions SET outcome='hit', actual_return=7, evaluated_at=now() WHERE id=1")
        self.conn.commit()
        self.assertEqual(fx.main(["after-check", self.out]), 0)

        backup = [f for f in os.listdir(self.out) if f.startswith("backup_")][0]
        bp = os.path.join(self.out, backup)
        with gzip.open(bp, "rt") as fh:
            self.assertEqual(len(json.load(fh)["changes"]), 4)
        fx.main(["undo", bp])                                            # dry run: nothing changes
        self.assertEqual(self._row(1)[0], 65000.0)
        with self.assertRaises(SystemExit):
            fx.main(["undo", bp, "--confirm-undo"])                      # needs an approval id
        fx.main(["undo", bp, "--confirm-undo", "--approved-by", "m2"])
        r1 = self._row(1)
        self.assertEqual((r1[0], r1[2], r1[3], r1[4], r1[6]), (65.0, 90, "hit", 5.1, "up 5%"))
        self.assertEqual(str(r1[1]), "2026-09-07 14:03:11.250000")       # exact, microseconds kept
        self.assertEqual(str(self._row(2)[1]), "2026-07-15 10:00:00")
        c = self.conn.cursor()
        c.execute("SELECT outcome, evaluation_summary, evaluation_deferred, evaluation_deferred_reason "
                  "FROM predictions WHERE id=9")
        self.assertEqual(c.fetchone(), ("miss", "down 4.8%", None, None))   # NULLs back exactly
        c.execute("SELECT prediction_id, alpha_13w, entry_date FROM prediction_alpha_13w ORDER BY 1")
        self.assertEqual([(r[0], r[1], str(r[2])) for r in c.fetchall()], [(1, 2.0, "2026-06-10"), (9, -4.5, "2026-05-11")])
        self.conn.rollback()

    def test_apply_refuses_after_drift(self):
        s = self._plan()
        c = self.conn.cursor()
        c.execute("UPDATE predictions SET outcome='near' WHERE id=2")
        self.conn.commit()
        with self.assertRaises(SystemExit) as e:
            fx.main(["apply", self.out, "--confirm", s["plan_sha256"], "--max", "4", "--approved-by", "m1"])
        self.assertIn("changed since the plan", str(e.exception))
        self.assertEqual(self._row(1)[0], 65.0)                          # nothing written

    def test_refuses_internal_address(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:p@postgres.railway.internal:5432/r"}):
            with self.assertRaises(SystemExit) as e:
                fx.connect(readonly=True)
        self.assertIn("internal", str(e.exception))
        self.assertNotIn("u:p", str(e.exception))


if __name__ == "__main__":
    unittest.main()
