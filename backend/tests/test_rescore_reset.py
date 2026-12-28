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


CALL = 60.5      # close on the call's bar day (stored entry 60 is within 2%)


def test_judge_expected_outcome_from_the_bar_day_close():
    p, why = rr.judge(dict(BASE), 58.0, "massive", None, CUT, CALL)
    assert why is None
    assert p["expected_outcome"] == "miss" and abs(p["expected_return"] - (-3.33)) < 1e-9
    p, _ = rr.judge(dict(BASE, direction="bearish", target_price=55.0), 58.0, "massive", None, CUT, CALL)
    assert abs(p["expected_return"] - 3.33) < 1e-9        # stored sign for bearish calls


def test_judge_caps_the_return_like_the_scorer():
    r = dict(BASE, entry_price=10.0, target_price=None, window_days=30)
    p, why = rr.judge(r, 30.0, "massive", None, CUT, 10.0)
    assert why is None and p["expected_return"] == 50.0       # +200% capped at the 30-day cap


def test_judge_leaves_out_what_it_cannot_vouch_for():
    cases = [({"outcome": "pending"}, 60.3, "m", None), ({"evaluation_deferred": True}, 60.3, "m", None),
             ({"source_type": "x"}, 60.3, "m", None), ({"ticker": "BTC-USD"}, 60.3, "m", None),
             ({"evaluation_date": datetime(2026, 12, 28)}, 60.3, "m", None), ({}, None, None, None),
             ({}, 60.3, "live", None), ({}, 60.3, "m", "2026-12-20"),
             ({"outcome": "miss", "actual_return": -2.5}, 58.0, "m", None),       # already right
             ({"prediction_type": "sector_call"}, 60.3, "m", None),
             ({"prediction_type": "position_disclosure"}, 60.3, "m", None),
             ({"prediction_category": "pair_call"}, 60.3, "m", None),
             ({"ticker": "BTC"}, 60.3, "m", None),                               # crypto, priced elsewhere
             ({"entry_price": 0}, 60.3, "m", None), ({"direction": "up"}, 60.3, "m", None)]
    for over, close, src, split in cases:
        r = dict(BASE, **over)
        p, why = rr.judge(r, close, src, split, CUT, CALL)
        assert p is None and why, over
    # the scorer would replace the entry (stored 60 vs call-day close 50) or can't check it
    for call in (50.0, None):
        p, why = rr.judge(dict(BASE), 58.0, "m", None, CUT, call)
        assert p is None and "call" in why, call
    # a bar stored on a non-trading exit or call date: the scorer would take it
    p, why = rr.judge(dict(BASE), 58.0, "m", None, CUT, CALL, "exit")
    assert p is None and "non-trading" in why
    # a call with no stored return is kept even when the verdict matches
    p, why = rr.judge(dict(BASE, outcome="miss", actual_return=None), 58.0, "m", None, CUT, CALL)
    assert why is None


def test_after_compares_outcome_return_entry_and_direction():
    x = {"expected_outcome": "miss", "expected_return": -3.33,
         "before": {"outcome": "hit", "entry_price": 60.0, "direction": "bullish"}}
    assert rr.compare_after(x, ("pending", None, 60.0, "bullish")) == ("pending", [])
    assert rr.compare_after(x, ("miss", -3.3, 60.0, "bullish")) == ("as_expected", [])
    for now, word in [(("near", -3.33, 60.0, "bullish"), "outcome"), (("miss", 1.0, 60.0, "bullish"), "return"),
                      (("miss", -3.33, 55.0, "bullish"), "entry"), (("miss", -3.33, 60.0, "bearish"), "direction"),
                      (("no_data", None, 60.0, "bullish"), "outcome"), (None, "missing")]:
        k, d = rr.compare_after(x, now)
        assert k == "other" and any(word in t for t in d), now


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
            sp500_return NUMERIC, alpha NUMERIC, evaluated_at TIMESTAMP, evaluation_summary TEXT,
            prediction_type TEXT, prediction_category TEXT)""")
        cur.execute("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC, source TEXT)")
        cur.execute("CREATE TABLE fmp_splits (symbol TEXT, date DATE, numerator NUMERIC, denominator NUMERIC)")
        cur.execute("""INSERT INTO predictions VALUES
            (151548, 'XEL', 'bullish', 70, 60, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 3.05,
             1, 2.05, '2026-12-12 00:28', 'old summary', 'price_target', NULL),
            (2, 'AAA', 'bullish', NULL, 10, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 5,
             1, 4, '2026-12-12 00:28', 's', NULL, NULL),
            (3, 'BBB', 'bullish', NULL, 10, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 5,
             1, 4, '2026-12-12 00:28', 's', NULL, NULL),
            (4, 'CCC', 'bullish', NULL, 20, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 9,
             1, 8, '2026-12-12 00:28', 'c', NULL, NULL),
            (5, 'DDD', 'bullish', NULL, 20, '2026-09-13', '2026-12-12', 90, FALSE, NULL, 'article', 'hit', 9,
             1, 8, '2026-12-12 00:28', 'd', NULL, NULL)""")
        # Friday 11 Dec close for XEL; AAA has only Thursday's; BBB split after its call
        cur.execute("""INSERT INTO price_bars VALUES ('XEL', '2026-12-11', 60.29, 'massive'),
            ('XEL', '2026-09-14', 60.4, 'massive'),
            ('CCC', '2026-09-14', 20, 'massive'), ('CCC', '2026-12-11', 19, 'massive'),
            ('DDD', '2026-09-14', 20, 'massive'), ('DDD', '2026-12-11', 19, 'massive'),
            ('DDD', '2026-12-12', 25, 'massive'),
            ('AAA', '2026-12-10', 10.5, 'massive'), ('BBB', '2026-12-11', 11, 'massive')""")
        cur.execute("INSERT INTO fmp_splits VALUES ('BBB', '2026-11-01', 2, 1)")
        c.commit()
        c.close()
        self.out = tempfile.mkdtemp()
        self.ids = os.path.join(self.out, "ids.txt")
        open(self.ids, "w").write("151548\n2\n3\n4\n5\n")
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
        self.assertEqual(r["planned"], 2)
        self.assertEqual({x["id"]: x["why"].split()[0] for x in r["left"]}, {2: "no", 3: "split", 5: "a"})
        self.assertIn("non-trading", [x["why"] for x in r["left"] if x["id"] == 5][0])
        plan = json.load(open(os.path.join(out, "plan.json")))["planned"][0]
        self.assertEqual((plan["bar_day"], plan["expected_outcome"]), ("2026-12-11", "miss"))
        import csv as _csv
        rows = {int(x["id"]): x for x in _csv.DictReader(open(os.path.join(out, "rows.csv")))}
        self.assertEqual(set(rows), {151548, 2, 3, 4, 5})
        self.assertEqual((rows[151548]["kept"], rows[151548]["stored_outcome"], rows[151548]["bar_day_outcome"]),
                         ("True", "hit", "miss"))
        self.assertTrue(rows[3]["reason"].startswith("split"))
        # too many rows for the cap: refused
        p = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "0",
                      "--approved-by", "t", ok=False)
        self.assertNotEqual(p.returncode, 0)
        a = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "12", "--approved-by", "t")
        self.assertEqual(a["written"], 2)
        c = psycopg2.connect("host=localhost dbname=tdb_rr user=postgres password=pg")
        cur = c.cursor()
        cur.execute("SELECT outcome, actual_return, evaluated_at, evaluation_summary, target_price, entry_price "
                    "FROM predictions WHERE id = 151548")
        self.assertEqual(cur.fetchone(), ("pending", None, None, None, 70, 60))
        cur.execute("SELECT outcome FROM predictions WHERE id IN (2, 3) ORDER BY id")
        self.assertEqual([x[0] for x in cur.fetchall()], ["hit", "hit"])
        self.assertEqual(self.run_("after", "--out", out)["counts"]["pending"], 2)
        u = self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "t")
        self.assertEqual(u["restored"], 2)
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
        c.cursor().execute("UPDATE predictions SET outcome='near', actual_return=5, entry_price=55, "
                           "direction='bearish', evaluated_at=now() WHERE id=151548")
        c.commit()
        af = self.run_("after", "--out", out)
        c.cursor().execute("UPDATE predictions SET outcome='miss', actual_return=-5, evaluated_at=now() WHERE id=4")
        c.commit()
        af = self.run_("after", "--out", out)
        self.assertEqual((af["counts"]["other"], af["counts"]["as_expected"]), (1, 1))
        self.assertEqual(len([x for x in af["rows"] if x["id"] == 151548][0]["differs"]), 4)
        self.assertEqual(self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "t")["restored"], 0)
        p = self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "t", "--include-rescored", ok=False)
        self.assertIn("needs --ids", p.stderr)          # never every row at once
        u = self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "t", "--include-rescored",
                      "--ids", "151548")
        self.assertEqual(u["restored"], 1)
        cur = c.cursor()
        cur.execute("SELECT outcome, entry_price::float, direction FROM predictions WHERE id=151548")
        self.assertEqual(cur.fetchone(), ("hit", 60.0, "bullish"))      # entry and direction put back too
        cur.execute("SELECT outcome, actual_return::float FROM predictions WHERE id=4")
        self.assertEqual(cur.fetchone(), ("miss", -5.0))                  # the other row is left alone
        c.close()

    def test_apply_refuses_after_a_change(self):
        import psycopg2
        out = os.path.join(self.out, "plan2")
        r = self.run_("plan", "--ids", self.ids, "--out", out)
        c = psycopg2.connect("host=localhost dbname=tdb_rr user=postgres password=pg")
        for change in ("actual_return = 9", "entry_price = 61"):
            c.cursor().execute(f"UPDATE predictions SET {change} WHERE id = 151548")
            c.commit()
            p = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "12",
                          "--approved-by", "t", ok=False)
            self.assertIn("nothing written", p.stderr)
            c.cursor().execute("UPDATE predictions SET actual_return = 3.05, entry_price = 60 WHERE id = 151548")
            c.commit()
        c.close()


def test_backup_covers_every_field_the_scorers_write():
    """Prevention (27 Dec PC review): if a scorer starts writing a new column,
    this fails until rescore_reset records, backs up and restores it too."""
    import re
    root = os.path.join(os.path.dirname(__file__), "..", "jobs")
    hist = open(os.path.join(root, "historical_evaluator.py")).read()
    m = re.search(r"UPDATE predictions SET (outcome=:o.*?) WHERE id=:id", hist, re.S)
    assert m, "the scorer's write statement moved; update this test"
    cols = {c.split("=")[0].strip() for c in m.group(1).split(",")}
    ev = open(os.path.join(root, "evaluator.py")).read()
    body = ev[ev.index("def _evaluate_prediction"):ev.index("def run_evaluator")]
    body += ev[ev.index("def _relock_entry_price"):ev.index("def _sweep_exit_from_bars_on")]
    cols |= set(re.findall(r"\bp\.([a-z_0-9]+)\s*=(?!=)", body))
    assert cols <= set(rr.WATCHED), cols - set(rr.WATCHED)


@unittest.skipUnless(_DSN, "needs TEST_PG_DSN")
class TestPartialPlan(TestPlanApplyAfterUndo):
    def test_round_trip(self):
        pass

    def test_undo_of_a_row_the_scorer_already_scored(self):
        pass

    def test_apply_refuses_after_a_change(self):
        pass

    def test_a_plan_stopped_by_its_time_limit_is_partial_and_apply_refuses_it(self):
        out = os.path.join(self.out, "planp")
        r = self.run_("plan", "--ids", self.ids, "--out", out, "--max-minutes", "0")
        self.assertTrue(r["partial"])
        self.assertEqual(r["ids_read"], 0)
        p = self.run_("apply", "--out", out, "--confirm", r["plan_sha256"], "--max-rows", "12",
                      "--approved-by", "t", ok=False)
        self.assertIn("partial", p.stderr)
