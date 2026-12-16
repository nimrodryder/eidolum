"""Plug-in calls that went wrong, kept as replay cases: public arguments
only, 90-day expiry, fixed / regressed after a replay."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from services import plugin_failures as f  # noqa: E402

NOW = datetime(2026, 12, 16, 6, 0, 0)


class TestPluginFailures(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as c:
            c.execute(text("CREATE TABLE config (key VARCHAR PRIMARY KEY, value VARCHAR)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_only_public_closed_shape_arguments_are_kept(self):
        args = {
            "ticker": "NVDA", "tickers": ["AAPL", "Apple Inc", "אפל"], "forecaster": "Goldman Sachs",
            "first": 1106, "forecasters": [12, "Meet Kevin"], "sector": "Technology",
            "year": 2025, "date_from": "2025-01-01", "date_to": "last week", "source": "youtube",
            "query": "what should I buy", "url": "https://youtu.be/x", "days": 7,
            "include_open": True, "limit": True, "sort": "Best Ones!",
        }
        self.assertEqual(f.clean_args(args), {
            "ticker": "NVDA", "tickers": ["AAPL"], "first": 1106, "forecasters": [12],
            "sector": "Technology", "year": 2025, "date_from": "2025-01-01",
            "source": "youtube", "days": 7, "include_open": True,
        })
        self.assertEqual(f.clean_args("not a dict"), {})
        self.assertEqual(f.clean_args({"sector": "my secret sector"}), {})

    def test_record_counts_days_and_asks(self):
        self.assertTrue(f.record(self.db, "eidolum_ticker_calls", "not_found", {"ticker": "VOO"}, now=NOW))
        f.record(self.db, "eidolum_ticker_calls", "not_found", {"ticker": "VOO"}, now=NOW)
        f.record(self.db, "eidolum_ticker_calls", "not_found", {"ticker": "VOO"},
                 now=NOW + timedelta(days=1))
        (c,) = f.cases(self.db, now=NOW + timedelta(days=1))
        self.assertEqual((c["tool"], c["args"], c["asks"], c["days"]),
                         ("eidolum_ticker_calls", {"ticker": "VOO"}, 3, 2))

    def test_ok_slow_unknown_tool_and_bad_outcomes_are_not_kept(self):
        for outcome in ("ok", "slow", "exploded"):
            self.assertFalse(f.record(self.db, "eidolum_overview", outcome, {}, now=NOW))
        self.assertFalse(f.record(self.db, "unknown_tool", "failed", {}, now=NOW))
        self.assertEqual(f.cases(self.db, now=NOW), [])

    def test_expiry_after_90_days(self):
        f.record(self.db, "eidolum_overview", "failed", {}, now=NOW - timedelta(days=91))
        f.record(self.db, "eidolum_leaderboard", "empty", {"sector": "Energy"}, now=NOW)
        self.assertEqual([c["tool"] for c in f.cases(self.db, now=NOW)], ["eidolum_leaderboard"])
        self.assertEqual(f.purge(self.db, now=NOW), 1)

    def test_replay_marks_fixed_then_regressed(self):
        f.record(self.db, "eidolum_leaderboard", "failed", {"year": 2025}, now=NOW)
        cid = f.cases(self.db, now=NOW)[0]["id"]
        r1 = f.save_replay(self.db, [{"id": cid, "outcome": "ok"}, {"id": "zz", "outcome": "ok"}],
                           now=NOW)
        self.assertEqual((r1["saved"], r1["newly_fixed"]), (1, 1))
        r2 = f.save_replay(self.db, [{"id": cid, "outcome": "failed"}], now=NOW)
        self.assertEqual(r2["regressed"], 1)
        (c,) = f.cases(self.db, now=NOW)
        self.assertTrue(c["regressed"] and c["fixed_at"])
        self.assertIn("נשברו שוב", f.summary_line(self.db, now=NOW))

    def test_stored_value_has_no_free_text(self):
        f.record(self.db, "eidolum_get_forecaster", "not_found",
                 {"forecaster": "Someone Private", "recent_calls": 5}, now=NOW)
        raw = self.db.execute(text("SELECT value FROM config")).scalar()
        self.assertNotIn("Someone", raw)
        self.assertEqual(json.loads(raw)["args"], {"recent_calls": 5})


if __name__ == "__main__":
    unittest.main()
