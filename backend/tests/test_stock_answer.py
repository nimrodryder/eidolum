"""Stock page "who was right about this stock" helpers (2026-12-14)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.ticker_ranking import few_calls_forecasters, up_call_baseline


class TestFewCalls(unittest.TestCase):
    def test_most_checked_first_then_most_right(self):
        stats = [(1, 2, 1, 0), (2, 4, 1, 1), (3, 4, 3, 0), (4, 1, 1, 0)]
        out = few_calls_forecasters(stats)
        self.assertEqual([r["forecaster_id"] for r in out], [3, 2, 1])
        self.assertEqual(out[0], {"forecaster_id": 3, "scored": 4, "right": 3, "close": 0})

    def test_skips_empty_rows_and_respects_limit(self):
        stats = [(1, 0, 0, 0), (2, 3, 1, None), (3, 2, 2, 0)]
        out = few_calls_forecasters(stats, limit=1)
        self.assertEqual(out, [{"forecaster_id": 2, "scored": 3, "right": 1, "close": 0}])
        self.assertEqual(few_calls_forecasters([]), [])


class _Row:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _Nested:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeDb:
    def __init__(self, row=None, fail=False):
        self.row, self.fail, self.sql = row, fail, None

    def begin_nested(self):
        return _Nested()

    def execute(self, stmt, params):
        if self.fail:
            raise RuntimeError("boom")
        self.sql, self.params = str(stmt), params
        return _Row(self.row)


class TestUpBaseline(unittest.TestCase):
    def test_three_tier_share_of_up_calls(self):
        db = _FakeDb(row=(10, 6, 2))
        self.assertEqual(up_call_baseline(db, "NVDA"), {"checked": 10, "right_pct": 70.0})
        self.assertIn("direction = 'bullish'", db.sql)
        self.assertEqual(db.params, {"t": "NVDA"})

    def test_none_without_checked_up_calls_or_on_error(self):
        self.assertIsNone(up_call_baseline(_FakeDb(row=(0, 0, 0)), "XYZ"))
        self.assertIsNone(up_call_baseline(_FakeDb(fail=True), "XYZ"))


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestUpBaselineOnPostgres(unittest.TestCase):
    """The "up" yardstick on real Postgres: hidden rows and other stocks left out."""

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, ticker text, direction text, "
                "outcome text, is_ambiguous_symbol boolean, is_weak_basket_call boolean)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        with self.engine.begin() as c:
            c.execute(self.text("DROP TABLE IF EXISTS predictions"))

    def _add(self, ticker, direction, outcome, n=1, ambiguous=None, weak=None):
        with self.engine.begin() as c:
            for _ in range(n):
                c.execute(self.text(
                    "INSERT INTO predictions (ticker, direction, outcome, is_ambiguous_symbol, "
                    "is_weak_basket_call) VALUES (:t, :d, :o, :a, :w)"),
                    {"t": ticker, "d": direction, "o": outcome, "a": ambiguous, "w": weak})

    def test_counts_checked_up_calls_only(self):
        self._add("NVDA", "bullish", "hit", n=3)
        self._add("NVDA", "bullish", "correct")
        self._add("NVDA", "bullish", "near", n=2)
        self._add("NVDA", "bullish", "miss", n=2)
        self._add("NVDA", "bullish", "pending", n=5)            # not checked yet
        self._add("NVDA", "bearish", "hit", n=4)                # a "down" call
        self._add("NVDA", "bullish", "miss", n=3, ambiguous=True)  # hidden rows
        self._add("NVDA", "bullish", "miss", n=3, weak=True)
        self._add("AAPL", "bullish", "miss", n=6)               # another stock
        out = up_call_baseline(self.db, "NVDA")
        self.assertEqual(out, {"checked": 8, "right_pct": 62.5})
        self.assertIsNone(up_call_baseline(self.db, "MSFT"))

    def test_an_error_returns_none_and_leaves_the_session_usable(self):
        with self.engine.begin() as c:
            c.execute(self.text("ALTER TABLE predictions DROP COLUMN direction"))
        self.assertIsNone(up_call_baseline(self.db, "NVDA"))
        self.assertEqual(self.db.execute(self.text("SELECT 1")).scalar(), 1)


if __name__ == "__main__":
    unittest.main()
