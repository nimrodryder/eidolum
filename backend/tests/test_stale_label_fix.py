"""stale_label_fix_2026_12_27: only the direction word of a generated label
changes; spoken words are never touched."""
import importlib.util
import os

_P = os.path.join(os.path.dirname(__file__), "..", "scripts", "stale_label_fix_2026_12_27.py")
_spec = importlib.util.spec_from_file_location("slf", _P)
slf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(slf)


def test_606878_context_label_follows_stored_direction():
    ctx = "The Patient Investor: Bullish on SPY. we could retest the October lows"
    assert slf.fixed_text("context", ctx, "bearish") == \
        "The Patient Investor: Bearish on SPY. we could retest the October lows"


def test_label_with_converted_target_keeps_its_tail():
    q = "Some Channel: Bullish on SPY. target $753.23 (S&P 500 at 7,550)"
    assert slf.fixed_text("exact_quote", q, "bearish") == \
        "Some Channel: Bearish on SPY. target $753.23 (S&P 500 at 7,550)"


def test_spoken_words_and_agreeing_labels_are_left():
    assert slf.fixed_text("exact_quote", "I'm bullish on NVDA because of the data center", "bearish") is None
    assert slf.fixed_text("context", "I'm bullish on NVDA because of the data center", "bearish") is None
    assert slf.fixed_text("context", "Chan: Bearish on TSM. quote", "bearish") is None
    assert slf.fixed_text("context", None, "bearish") is None
    # html entities: offsets would not fit, left for a hand fix
    assert slf.fixed_text("context", "Chan: Bullish on TSM. a &amp; b", "bearish") is None


def test_build_changes_reports_rows_with_nothing_to_fix():
    rows = [{"id": 1, "ticker": "SPY", "direction": "bearish", "context": "Chan: Bullish on SPY. words",
             "exact_quote": "words", "source_verbatim_quote": None},
            {"id": 2, "ticker": "TSM", "direction": "bullish", "context": "Chan: Bullish on TSM. words",
             "exact_quote": "words", "source_verbatim_quote": None},
            {"id": 3, "ticker": "X", "direction": None, "context": "Chan: Bullish on X.",
             "exact_quote": None, "source_verbatim_quote": None}]
    changes, left = slf.build_changes(rows)
    assert [c["id"] for c in changes] == [1]
    assert changes[0]["after"] == {"context": "Chan: Bearish on SPY. words"}
    assert {x["id"] for x in left} == {2, 3}


import gzip  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

_DSN = os.environ.get("TEST_PG_DSN")
_URL = "postgresql://postgres:pg@localhost/tdb_slf"


@unittest.skipUnless(_DSN, "needs TEST_PG_DSN")
class TestPlanApplyUndo(unittest.TestCase):
    def setUp(self):
        import psycopg2
        c = psycopg2.connect(_DSN)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_slf'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_slf")
        c.close()
        c = psycopg2.connect("host=localhost dbname=tdb_slf user=postgres password=pg")
        cur = c.cursor()
        cur.execute("DROP TABLE IF EXISTS predictions")
        cur.execute("""CREATE TABLE predictions (id BIGINT PRIMARY KEY, ticker TEXT, direction TEXT, context TEXT,
            exact_quote TEXT, source_verbatim_quote TEXT, outcome TEXT, source_url TEXT, target_price NUMERIC)""")
        cur.execute("""INSERT INTO predictions VALUES
            (606878, 'SPY', 'bearish', 'The Patient Investor: Bullish on SPY. retest the October lows',
             'retest the October lows', 'retest the October lows', 'miss', 'https://y/1', 600),
            (613816, 'TSM', 'bullish', 'Chan: Bullish on TSM. fine', 'Chan: Bullish on TSM', NULL, 'hit', NULL, NULL)""")
        c.commit()
        c.close()
        self.out = tempfile.mkdtemp()
        self.env = dict(os.environ, DATABASE_URL=_URL)

    def run_(self, *args):
        p = subprocess.run([sys.executable, _P, *args], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_plan_apply_undo(self):
        import psycopg2
        r = self.run_("plan", "--out", self.out, "--ids", "606878,613816")
        self.assertEqual(r["planned"], 1)
        self.assertEqual([x["id"] for x in r["left"]], [613816])
        self.assertIn("retest the October lows", open(os.path.join(self.out, "read_me.txt")).read())
        a = self.run_("apply", "--out", self.out, "--confirm", r["plan_sha256"], "--max-rows", "9",
                      "--approved-by", "cmsg_test")
        self.assertEqual(a["written"], 1)
        c = psycopg2.connect("host=localhost dbname=tdb_slf user=postgres password=pg")
        cur = c.cursor()
        cur.execute("SELECT context, exact_quote, direction, outcome, target_price FROM predictions WHERE id = 606878")
        self.assertEqual(cur.fetchone()[:4], ("The Patient Investor: Bearish on SPY. retest the October lows",
                                              "retest the October lows", "bearish", "miss"))
        c.close()
        rows = json.load(gzip.open(a["backup"], "rt"))["rows"]
        self.assertEqual(list(rows[0]["before"]), ["context"])
        u = self.run_("undo", a["backup"], "--confirm-undo", "--approved-by", "cmsg_test")
        self.assertEqual(u["restored"], 1)

    def test_apply_refuses_after_a_change(self):
        import psycopg2
        r = self.run_("plan", "--out", self.out, "--ids", "606878")
        c = psycopg2.connect("host=localhost dbname=tdb_slf user=postgres password=pg")
        c.cursor().execute("UPDATE predictions SET direction = 'bullish' WHERE id = 606878")
        c.commit()
        c.close()
        p = subprocess.run([sys.executable, _P, "apply", "--out", self.out, "--confirm", r["plan_sha256"],
                            "--max-rows", "9", "--approved-by", "x"], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("nothing written", p.stderr)
