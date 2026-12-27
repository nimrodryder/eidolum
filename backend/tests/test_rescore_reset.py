"""rescore_reset_2026_12_27: sends listed calls back to the live scorer
(outcome pending, scorer fields cleared) only when the scorer's bar-day close
is stored; no score of its own is written."""
import gzip
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime

_P = os.path.join(os.path.dirname(__file__), "..", "scripts", "rescore_reset_2026_12_27.py")
_spec = importlib.util.spec_from_file_location("rr", _P)
rr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rr)

BASE = {"outcome": "hit", "evaluation_deferred": False, "event_type": None, "ticker": "XEL", "source_type": "article",
        "evaluation_date": datetime(2026, 12, 12), "direction": "bullish", "entry_price": 60.0,
        "target_price": 62.0, "window_days": 90}
CUT = datetime(2026, 12, 27)


def test_judge_expected_outcome_from_the_bar_day_close():
    p, why = rr.judge(dict(BASE), 58.0, "massive", None, CUT)
    assert why is None
    assert p["expected_outcome"] == "miss" and abs(p["expected_return"] - (-3.33)) < 1e-9
    p, _ = rr.judge(dict(BASE, direction="bearish"), 58.0, "massive", None, CUT)
    assert abs(p["expected_return"] - 3.33) < 1e-9        # stored sign for bearish calls


def test_judge_leaves_out_what_it_cannot_vouch_for():
    cases = [({"outcome": "pending"}, 60.3, "m", None), ({"evaluation_deferred": True}, 60.3, "m", None),
             ({"source_type": "x"}, 60.3, "m", None), ({"ticker": "BTC-USD"}, 60.3, "m", None),
             ({"evaluation_date": datetime(2026, 12, 28)}, 60.3, "m", None), ({}, None, None, None),
             ({}, 60.3, "live", None), ({}, 60.3, "m", "2026-12-20"),
             ({"outcome": "miss", "actual_return": -2.5}, 58.0, "m", None)]       # already right
    for over, close, src, split in cases:
        r = dict(BASE, **over)
        p, why = rr.judge(r, close, src, split, CUT)
        assert p is None and why, over


_DSN = os.environ.get("TEST_PG_DSN")
_URL = "postgresql://postgres:pg@localhost/tdb_rr"


@unittest.skipUnless(_DSN, "needs TEST_PG_DSN")
class TestPlanApplyAfterUndo(unittest.TestCase):
    def setUp(self):
        import psycopg2
        c = psycopg2.connect(_DSN)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_rr'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_rr")
        c.close()
        c = psycopg2.connect("host=localhost dbname=tdb_rr user=postgres password=pg")
        cur = c.cursor()
        cur.execute("DROP TABLE IF EXISTS predictions; DROP TABLE IF EXISTS price_bars; DROP TABLE IF EXISTS fmp_splits")
        cur.execute("""CREATE TABLE predictions (id BIGINT PRIMARY KEY, ticker TEXT, direction TEXT, target_price NUMERIC,
            entry_price NUMERIC, prediction_date TIMESTAMP, evaluation_date TIMESTAMP, window_days INT,
            evaluation_deferred BOOLEAN, event_type TEXT, source_type TEXT, outcome TEXT, actual_return NUMERIC,
            sp500_return NUMERIC, alpha NUMERIC, evaluated_at TIMESTAMP, evaluation_summary TEXT)""")
        cur.execute("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC, source TEXT)")
        cur.execute("CREATE TABLE fmp_splits (symbol TEXT, date DATE, numerator NUMERIC, denominator NUMERIC)")
        cur.execute("""INSERT INTO predictions VALUES
            (151548, 'XEL', 'bullish', 70, 60, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 3.05,
             1, 2.05, '2026-12-12 00:28', 'old summary'),
            (2, 'AAA', 'bullish', NULL, 10, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 5,
             1, 4, '2026-12-12 00:28', 's'),
            (3, 'BBB', 'bullish', NULL, 10, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 5,
             1, 4, '2026-12-12 00:28', 's')""")
        # Friday 11 Dec close for XEL; AAA has only Thursday's; BBB split after its call
        cur.execute("""INSERT INTO price_bars VALUES ('XEL', '2026-12-11', 60.29, 'massive'),
            ('AAA', '2026-12-10', 10.5, 'massive'), ('BBB', '2026-12-11', 11, 'massive')""")
        cur.execute("INSERT INTO fmp_splits VALUES ('BBB', '2026-11-01', 2, 1)")
        c.commit()
        c.close()
        self.out = tempfile.mkdtemp()
        self.ids = os.path.join(self.out, "ids.txt")
        open(self.ids, "w").write("151548\n2\n3\n")
        self.env = dict(os.environ, DATABASE_URL=_URL)

    def run_(self, *args, ok=True):
        p = subprocess.run([sys.executable, _P, *args], env=self.env, capture_output=True, text=True, timeout=60)
        if ok:
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout[p.stdout.index("\n{") + 1:] if not p.stdout.startswith("{") else p.stdout)
        return p

    def test_round_trip(self):
        import psycopg2
        out = os.path.join(self.out, "plan")
        r = self.run_("plan", "--ids", self.ids, "--out", out)
        self.assertEqual(r["planned"], 1)
        self.assertEqual({x["id"]: x["why"].split()[0] for x in r["left"]}, {2: "no", 3: "split"})
        plan = json.load(open(os.path.join(out, "plan.json")))["planned"][0]
        self.assertEqual((plan["bar_day"], plan["expected_outcome"]), ("2026-12-11", "miss"))
        import csv as _csv
        rows = {int(x["id"]): x for x in _csv.DictReader(open(os.path.join(out, "rows.csv")))}
        self.assertEqual(set(rows), {151548, 2, 3})
        self.assertEqual((rows[151548]["kept"], rows[151548]["stored_outcome"], rows[151548]["bar_day_outcome"]),
                         ("True", "hit", "miss"))
        self.assertTrue(rows[3]["reason"].startswith("split"))
        # too many rows for the cap: refused
        p = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "0",
                      "--approved-by", "t", ok=False)
        self.assertNotEqual(p.returncode, 0)
        a = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "12", "--approved-by", "t")
        self.assertEqual(a["written"], 1)
        c = psycopg2.connect("host=localhost dbname=tdb_rr user=postgres password=pg")
        cur = c.cursor()
        cur.execute("SELECT outcome, actual_return, evaluated_at, evaluation_summary, target_price, entry_price "
                    "FROM predictions WHERE id = 151548")
        self.assertEqual(cur.fetchone(), ("pending", None, None, None, 70, 60))
        cur.execute("SELECT outcome FROM predictions WHERE id IN (2, 3) ORDER BY id")
        self.assertEqual([x[0] for x in cur.fetchall()], ["hit", "hit"])
        self.assertEqual(self.run_("after", "--out", out)["counts"]["pending"], 1)
        u = self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "t")
        self.assertEqual(u["restored"], 1)
        cur.execute("SELECT outcome, actual_return::float, evaluation_summary, evaluated_at FROM predictions "
                    "WHERE id = 151548")
        self.assertEqual(cur.fetchone(), ("hit", 3.05, "old summary", datetime(2026, 12, 12, 0, 28)))
        c.close()
        self.assertEqual(json.load(gzip.open(a["backup"], "rt"))["rows"][0]["before"]["outcome"], "hit")

    def test_undo_of_a_row_the_scorer_already_scored(self):
        import psycopg2
        out = os.path.join(self.out, "plan3")
        r = self.run_("plan", "--ids", self.ids, "--out", out)
        a = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "12", "--approved-by", "t")
        c = psycopg2.connect("host=localhost dbname=tdb_rr user=postgres password=pg")
        c.cursor().execute("UPDATE predictions SET outcome='near', actual_return=0.5, evaluated_at=now() WHERE id=151548")
        c.commit()
        self.assertEqual(self.run_("after", "--out", out)["counts"]["other"], 1)     # not as expected: reported
        self.assertEqual(self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "t")["restored"], 0)
        u = self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "t", "--include-rescored")
        self.assertEqual(u["restored"], 1)
        cur = c.cursor()
        cur.execute("SELECT outcome FROM predictions WHERE id=151548")
        self.assertEqual(cur.fetchone()[0], "hit")
        c.close()

    def test_apply_refuses_after_a_change(self):
        import psycopg2
        out = os.path.join(self.out, "plan2")
        r = self.run_("plan", "--ids", self.ids, "--out", out)
        c = psycopg2.connect("host=localhost dbname=tdb_rr user=postgres password=pg")
        c.cursor().execute("UPDATE predictions SET actual_return = 9 WHERE id = 151548")
        c.commit()
        c.close()
        p = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "12",
                      "--approved-by", "t", ok=False)
        self.assertIn("nothing written", p.stderr)
