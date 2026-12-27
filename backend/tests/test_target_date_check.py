"""Target and end date of a YouTube / X call against its own words
(services/target_date_check, jobs/replay_check check 6, intake hook; 2026-12-27).

Sentences are short paraphrases of the kinds found in the 27 Dec hand measure
of 200 shown calls (labels and the frozen test run are kept outside the repo).
"""
import json
import os
import sys
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import target_date_check as tdc


def row(**kw):
    r = {"target": None, "entry": 20.0, "direction": "bullish", "quote": "", "is_coin": False,
         "call_date": date(2026, 2, 10), "scored_end": date(2026, 5, 11)}
    r.update(kw)
    return r


class TestTarget(unittest.TestCase):
    def test_said_price_not_stored(self):
        self.assertEqual(tdc.check_row(row(entry=5.2, quote="I think this is a $10 stock by the end of this year",
                                           scored_end=date(2026, 12, 31))), ["target_unstored"])

    def test_percent_or_multiple_is_its_own_group(self):
        self.assertEqual(tdc.check_row(row(quote="I see 33% upside from here", scored_end=date(2026, 5, 11))),
                         ["target_unstored_change"])

    def test_only_a_buy_level_is_its_own_group(self):
        self.assertIn(tdc.check_row(row(entry=250, quote="I'm buying at 240 on any dip"))[0],
                      ("target_is_trigger",))

    def test_conditional_price_is_not_a_stored_target_miss(self):
        # a price only in an "if" sentence is never target_unstored (at most his point A group)
        self.assertNotIn("target_unstored", tdc.check_row(row(entry=250, quote="if it breaks 300 it could run")))

    def test_years_and_counts_are_not_prices(self):
        self.assertEqual(tdc.check_row(row(entry=20, quote="their 2027 revenue should grow with 30 new stores")), [])

    def test_coin_target_without_thousands(self):
        self.assertEqual(tdc.check_row(row(target=70.0, entry=88000, direction="bearish", is_coin=True,
                                           quote="re-test 70k soon")), ["target_scale"])

    def test_stored_target_said_in_spoken_forms(self):
        for q, tg in (("this goes into the 200s", 200), ("it will hit triple digits", 100),
                      ("a breach of three dollars", 3), ("60-70k is next", 60000)):
            self.assertIsNone(tdc.stored_target_said(tg, q, tg * 0.8), q)
        self.assertEqual(tdc.stored_target_said(150, "nice company, I like it", 120), "target_missing")


class TestWindow(unittest.TestCase):
    def test_end_of_year_scored_at_90_days(self):
        self.assertEqual(tdc.check_row(row(target=200, entry=90, quote="a $200 stock by EOY",
                                           call_date=date(2026, 3, 2), scored_end=date(2026, 5, 31))),
                         ["window_mismatch"])

    def test_inside_tolerance_and_edge(self):
        self.assertEqual(tdc.check_row(row(target=25, quote="a $25 stock by the end of this year",
                                           scored_end=date(2026, 12, 20))), [])
        self.assertEqual(tdc.check_row(row(target=25, quote="a $25 stock by the end of this year",
                                           scored_end=date(2026, 12, 16))), ["window_edge"])

    def test_this_year_or_next_means_the_later(self):
        self.assertIsNone(tdc.window_verdict("sometime this year or next", date(2024, 3, 1), date(2025, 12, 31))[0])
        self.assertEqual(tdc.window_verdict("sometime this year or next", date(2024, 3, 1), date(2024, 12, 30))[0],
                         "window_mismatch")

    def test_named_month_and_next_year(self):
        self.assertEqual(tdc.window_verdict("I expect it lower by March", date(2026, 1, 5), date(2026, 5, 31))[0],
                         "window_mismatch")
        self.assertIsNone(tdc.window_verdict("I expect it lower by March", date(2026, 1, 5), date(2026, 3, 31))[0])

    def test_no_time_said_is_not_judged(self):
        self.assertIsNone(tdc.window_verdict("great company, buy it", date(2026, 1, 5), date(2026, 4, 5))[0])

    def test_revenue_year_is_not_a_time(self):
        self.assertIsNone(tdc.window_verdict("2028 earnings will be huge", date(2026, 1, 5), date(2026, 4, 5))[0])


class TestXWindowV2(unittest.TestCase):
    C = date(2026, 6, 15)

    def v(self, text, end, target=None):
        return tdc.window_verdict(text, self.C, end, "x", target)[0]

    def test_option_expiry_is_the_time(self):
        self.assertEqual(self.v("$INTC Swing 7/2 150C if we re-test 119-121", date(2026, 9, 13)), "window_mismatch")
        self.assertIsNone(self.v("$INTC Swing 7/2 150C if we re-test 119-121", date(2026, 7, 2)))
        self.assertEqual(self.v("Monthly idea 110C for 7/10 is the best above 94", date(2026, 9, 13)), "window_mismatch")

    def test_event_day_and_past_remark_are_not_deadlines(self):
        self.assertIsNone(self.v("Earnings on Wednesday set the next leg. SOXX closed down this week.", date(2026, 9, 13)))
        self.assertIsNone(self.v("I believe it is priced for bad news. Apr 29 just needs to show no cracks.",
                                 date(2026, 9, 13)))
        self.assertIsNone(self.v("No changes to the chart first posted in March", date(2026, 9, 13)))

    def test_only_the_targets_own_sentence_when_the_target_is_said(self):
        text = "This could 10x within the next three years.  My next upside target sits at $17.41 if it holds."
        self.assertIsNone(self.v(text, date(2026, 9, 13), target=17.41))
        self.assertEqual(self.v("Target: $260-$300  Timeline: 2027-2028", date(2026, 9, 13), target=260),
                         "window_mismatch")

    def test_spans(self):
        self.assertEqual(self.v("I expect a drop to 78k, could take 1 week or 3", date(2026, 9, 13)), "window_mismatch")
        self.assertIsNone(self.v("I expect a drop to 78k, could take 1-3 weeks", date(2026, 7, 1)))

    def test_youtube_reading_unchanged(self):
        self.assertIsNone(tdc.window_verdict("7/2 150C", self.C, date(2026, 9, 13))[0])


class TestIntake(unittest.TestCase):
    def pred(self, **kw):
        p = SimpleNamespace(target_price=None, ticker="HNST", entry_price=None, direction="bullish",
                            prediction_date=datetime(2026, 2, 10), evaluation_date=datetime(2026, 12, 31),
                            evaluation_deferred=False, evaluation_deferred_reason=None)
        p.__dict__.update(kw)
        return p

    def test_shadow_counts_and_changes_nothing(self):
        p, stats = self.pred(), {}
        with patch.dict(os.environ, {"TARGET_DATE_CHECK": "shadow"}):
            code = tdc.apply_at_intake(p, "a $10 stock by the end of this year", "youtube", stats)
        self.assertEqual(code, "target_unstored")
        self.assertEqual(stats, {"target_date_target_unstored": 1})
        self.assertFalse(p.evaluation_deferred)

    def test_hold_marks_row_for_recheck(self):
        p = self.pred()
        with patch.dict(os.environ, {"TARGET_DATE_CHECK": "hold"}):
            tdc.apply_at_intake(p, "a $10 stock by the end of this year", "youtube")
        self.assertTrue(p.evaluation_deferred)
        self.assertEqual(p.evaluation_deferred_reason, "rechecking:target_date:target_unstored")

    def test_hold_keeps_an_existing_reason(self):
        p = self.pred(evaluation_deferred=True, evaluation_deferred_reason="no_date")
        with patch.dict(os.environ, {"TARGET_DATE_CHECK": "hold"}):
            tdc.apply_at_intake(p, "a $10 stock by the end of this year", "youtube")
        self.assertEqual(p.evaluation_deferred_reason, "no_date")

    def test_x_never_held_for_window_and_unruled_never_held(self):
        p = self.pred(target_price=200.0, ticker="ASTS", prediction_date=datetime(2026, 3, 2),
                      evaluation_date=datetime(2026, 5, 31))
        with patch.dict(os.environ, {"TARGET_DATE_CHECK": "hold"}):
            self.assertIsNone(tdc.apply_at_intake(p, "$ASTS a $200 stock by EOY", "x"))
            self.assertFalse(p.evaluation_deferred)
            q = self.pred(entry_price=250.0)
            self.assertIsNone(tdc.apply_at_intake(q, "I see 33% upside from here", "youtube"))
            self.assertFalse(q.evaluation_deferred)

    def test_off_does_nothing_and_errors_never_raise(self):
        with patch.dict(os.environ, {"TARGET_DATE_CHECK": "off"}):
            self.assertIsNone(tdc.apply_at_intake(self.pred(), "a $10 stock", "youtube"))
        with patch.dict(os.environ, {"TARGET_DATE_CHECK": "hold"}):
            self.assertIsNone(tdc.apply_at_intake(object(), "a $10 stock", "youtube"))


class FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def fetchall(self):
        return self._rows

    def fetchmany(self, n):
        out, self._rows = self._rows[:n], self._rows[n:]
        return out

    def first(self):
        return self._rows[0] if self._rows else None


class TestNightlyCheck6(unittest.TestCase):
    def _db(self, rows):
        db = MagicMock()

        def execute(stmt, *a, **k):
            return FakeResult(rows if "FROM predictions" in str(stmt) else [])
        db.execute.side_effect = execute
        return db

    @staticmethod
    def r(pid, st, tg, entry, quote, c, x, out="pending", deferred=False, reason="", sector="", ticker="ABC"):
        return (pid, ticker, "bullish", tg, entry, st, quote, datetime.combine(c, datetime.min.time()),
                datetime.combine(x, datetime.min.time()), (x - c).days, out, deferred, reason, sector)

    def test_groups_csv_and_no_date_rows(self):
        from jobs import replay_check as rc
        rows = [
            self.r(1, "youtube", None, 5.2, "a $10 stock by the end of this year", date(2026, 2, 10),
                   date(2026, 12, 31), out="hit"),
            self.r(2, "youtube", 200, 90, "a $200 stock by EOY", date(2026, 3, 2), date(2026, 5, 31)),
            self.r(3, "x", 200, 90, "$ABC a $200 stock by EOY", date(2026, 3, 2), date(2026, 5, 31)),
            self.r(4, "youtube", 200, 90, "a $200 stock by EOY", date(2026, 3, 2), date(2026, 5, 31),
                   deferred=True, reason="no_date"),
            self.r(5, "youtube", None, 250, "I see 33% upside from here", date(2026, 3, 2), date(2026, 5, 31)),
        ]
        flagged = []
        res = rc.check_target_date(self._db(rows), collect=flagged)
        self.assertEqual(res["rows_checked"], {"youtube": 4, "x": 1})
        self.assertEqual(res["groups"], {"td_target_unstored": 1, "td_coin_scale": 0, "td_window_youtube": 1,
                                         "td_window_x": 1, "td_unruled": 1})
        self.assertEqual(res["by_code_scored"], {"target_unstored": 1})
        self.assertEqual(sorted(f["id"] for f in flagged), [1, 2, 3, 5])

    def test_sql_is_read_only_and_shown_rows_only(self):
        from jobs import replay_check as rc
        db = self._db([])
        rc.check_target_date(db)
        sqls = [str(c[0][0]) for c in db.execute.call_args_list]
        main = next(s for s in sqls if "FROM predictions" in s)
        self.assertIn("is_ambiguous_symbol", main)
        self.assertIn("'youtube', 'x'", main)
        self.assertFalse(any(w in s.upper() for s in sqls for w in ("UPDATE ", "INSERT ", "DELETE ")))

    def test_run_alerts_and_health_line(self):
        from jobs import replay_check as rc
        db = MagicMock()
        db.execute.return_value.first.return_value = (json.dumps({"td_window_youtube": 3}),)
        groups = {"td_target_unstored": 0, "td_coin_scale": 0, "td_window_youtube": 4, "td_window_x": 0,
                  "td_unruled": 0}
        with patch.object(rc, "check_verdicts", return_value={"mismatches": 0}), \
             patch.object(rc, "check_copies", return_value={"copies_found": 0}), \
             patch.object(rc, "check_x_instrument", return_value={}), \
             patch.object(rc, "check_headlines", return_value={"other_stock": 0, "not_named": 0}), \
             patch.object(rc, "check_row_text", return_value={"groups": {}}), \
             patch.object(rc, "check_target_date", return_value={"groups": groups,
                                                                 "samples": {"window_mismatch@youtube": [7]}}):
            res = rc.run(db)
        self.assertEqual(len(res["alerts"]), 1)
        self.assertIn("YouTube end date", res["alerts"][0])

    def test_run_keeps_going_when_check_6_fails(self):
        from jobs import replay_check as rc
        db = MagicMock()
        db.execute.return_value.first.return_value = None
        with patch.object(rc, "check_verdicts", return_value={"mismatches": 0}), \
             patch.object(rc, "check_copies", return_value={"copies_found": 0}), \
             patch.object(rc, "check_x_instrument", return_value={}), \
             patch.object(rc, "check_headlines", return_value={"other_stock": 0, "not_named": 0}), \
             patch.object(rc, "check_row_text", return_value={"groups": {}}), \
             patch.object(rc, "check_target_date", side_effect=RuntimeError("boom")):
            res = rc.run(db)
        self.assertIn("error", res["target_date"])
        self.assertEqual(res["alerts"], [])


class TestReadCommand(unittest.TestCase):
    def _fixture(self, tmp):
        import tempfile
        path = os.path.join(tmp, "sample.jsonl")
        with open(path, "w") as f:
            f.write(json.dumps({"id": 1, "s": "y", "t": "HNST", "d": "bullish", "tg": None, "en": 5.2, "w": 324,
                                "c": "2026-02-10", "x": "2026-12-31", "o": "pending",
                                "q": "a $10 stock by the end of this year"}) + "\n")
            f.write(json.dumps({"id": 2, "s": "x", "t": "ABC", "d": "bullish", "tg": 25, "en": 20, "w": 90,
                                "c": "2026-02-10", "x": "2026-05-11", "o": "pending", "q": "nice chart"}) + "\n")
        return path

    def test_fixture_run_writes_csv_and_counts(self):
        import tempfile
        from jobs import replay_check as rc
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "flagged.csv")
            res = rc.target_date_only(out, 5, self._fixture(tmp), repeat=3)
            self.assertEqual(res["rows_checked"], {"youtube": 3, "x": 3})
            self.assertEqual(res["groups"]["td_target_unstored"], 3)
            self.assertEqual(res["csv"]["rows"], 3)
            self.assertFalse(res["partial"])
            self.assertEqual(open(out).readline().strip().split(",")[:3], ["id", "source", "ticker"])

    def test_time_cap_marks_partial_and_still_writes_csv(self):
        import tempfile
        from jobs import replay_check as rc
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "flagged.csv")
            res = rc.target_date_only(out, -1, self._fixture(tmp))
            self.assertTrue(res["partial"])
            self.assertTrue(os.path.exists(out))

    def test_address_guards(self):
        from jobs import replay_check as rc
        for url in ("", "sqlite:///x.db", "postgresql://u:p@postgres.railway.internal:5432/db"):
            with patch.dict(os.environ, {"DATABASE_URL": url}):
                with self.assertRaises(SystemExit):
                    rc._read_only_session()


if __name__ == "__main__":
    unittest.main()
