"""Analyst ratings feed on the worker (jobs/analyst_feed.py).

Pins the safety rules: off unless ANALYST_FEED_MODE says so, at most one paid
run per day, no second purchase when the laptop already collected today's rows,
budget stops read Apify's real meter before any spend, and the history backfill
only keeps rows inside the hole. Mocked Session and Apify; no database, no network.
"""
import json
import os
import sys
import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import analyst_feed as af

WED = datetime(2026, 12, 9, 22, 0, tzinfo=timezone.utc)   # Wednesday 17:00 New York
SAT = datetime(2026, 12, 12, 22, 0, tzinfo=timezone.utc)


class FakeDb:
    """Answers the handful of SQL statements the job sends."""

    def __init__(self, config=None, todays_rows=0, tickers=()):
        self.config = dict(config or {})
        self.todays_rows = todays_rows
        self.tickers = list(tickers)
        self.commits = 0
        self.rollbacks = 0

    def execute(self, stmt, params=None):
        sql, params, res = str(stmt), params or {}, MagicMock()
        if "SELECT value FROM config" in sql:
            v = self.config.get(params["k"])
            res.first.return_value = (v,) if v is not None else None
        elif "INSERT INTO config" in sql:
            self.config[params["k"]] = params["v"]
        elif "COUNT(*) FROM predictions" in sql:
            res.scalar.return_value = self.todays_rows
        elif "GROUP BY ticker" in sql:
            res.fetchall.return_value = [(t, 100 - i) for i, t in enumerate(self.tickers)][: params["lim"]]
        return res

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _env(**kw):
    base = {"APIFY_API_TOKEN": "t", "ANALYST_FEED_MODE": "daily+backfill"}
    base.update(kw)
    return patch.dict(os.environ, base, clear=False)


def _fake_process(row, db, live, pred_date, seen, stats):
    return "insert", {"ticker": row["ticker"], "date": pred_date.strftime("%Y-%m-%d")}


class TestMode(unittest.TestCase):
    def test_default_is_off(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ANALYST_FEED_MODE", None)
            self.assertEqual(af.feed_mode(), set())
            with patch.object(af, "real_usage") as usage, patch.object(af, "_run_actor") as actor:
                self.assertEqual(af.run_daily(FakeDb(), WED), {"status": "off"})
                self.assertEqual(af.run_backfill(FakeDb(), WED), {"status": "off"})
                usage.assert_not_called()
                actor.assert_not_called()

    def test_mode_parts(self):
        for raw, want in [("daily", {"daily"}), ("backfill", {"backfill"}),
                          ("daily+backfill", {"daily", "backfill"}),
                          ("Daily, Backfill", {"daily", "backfill"}), ("on", set()), ("", set())]:
            with patch.dict(os.environ, {"ANALYST_FEED_MODE": raw}):
                self.assertEqual(af.feed_mode(), want, raw)


class TestDaily(unittest.TestCase):
    def test_weekend_does_not_spend(self):
        with _env(), patch.object(af, "_run_actor") as actor:
            self.assertEqual(af.run_daily(FakeDb(), SAT)["status"], "weekend")
            actor.assert_not_called()

    def test_runs_once_per_trading_day(self):
        db = FakeDb()
        rows = [{"ticker": "AAPL"}, {"ticker": "MSFT"}]
        with _env(), patch.object(af, "real_usage", return_value=1.0), \
                patch.object(af, "_run_actor", return_value=rows) as actor, \
                patch.object(af, "process", side_effect=_fake_process):
            out = af.run_daily(db, WED)
            self.assertEqual((out["status"], out["fetched"], out["inserted"]), ("ok", 2, 2))
            self.assertEqual(db.config[af.KEY_DAILY], "2026-12-09")
            self.assertEqual(db.commits, 1)
            # the 23:45 retry slot on the same New York day must not buy again
            again = af.run_daily(db, WED.replace(hour=23, minute=45))
            self.assertEqual(again["status"], "already_ran")
            self.assertEqual(actor.call_count, 1)
        payload = actor.call_args.args[0]
        self.assertEqual(payload["market"], "us")
        self.assertEqual(payload["maxItems"], 250)

    def test_skips_when_laptop_already_collected_today(self):
        db = FakeDb(todays_rows=37)
        with _env(), patch.object(af, "real_usage") as usage, patch.object(af, "_run_actor") as actor:
            out = af.run_daily(db, WED)
            self.assertEqual((out["status"], out["rows"]), ("collected_elsewhere", 37))
            usage.assert_not_called()
            actor.assert_not_called()
        self.assertEqual(db.config[af.KEY_DAILY], "2026-12-09")

    def test_budget_stop_and_unreadable_meter(self):
        with _env(), patch.object(af, "_run_actor") as actor:
            with patch.object(af, "real_usage", return_value=4.60):
                self.assertEqual(af.run_daily(FakeDb(), WED)["status"], "budget_stop")
            with patch.object(af, "real_usage", return_value=None):
                self.assertEqual(af.run_daily(FakeDb(), WED)["status"], "no_usage_meter")
            actor.assert_not_called()

    def test_failure_rolls_back_and_leaves_the_day_open(self):
        db = FakeDb()
        with _env(), patch.object(af, "real_usage", return_value=1.0), \
                patch.object(af, "_run_actor", return_value=[{"ticker": "AAPL"}]), \
                patch.object(af, "process", side_effect=RuntimeError("db down")):
            with self.assertRaises(RuntimeError):
                af.run_daily(db, WED)
        self.assertEqual(db.rollbacks, 1)
        self.assertNotIn(af.KEY_DAILY, db.config)


class TestBackfill(unittest.TestCase):
    def _run(self, db, items, usage=1.0, **env):
        with _env(**env), patch.object(af, "real_usage", return_value=usage), \
                patch.object(af, "_run_actor", return_value=items) as actor, \
                patch.object(af, "process", side_effect=_fake_process):
            return af.run_backfill(db, WED), actor

    def test_keeps_only_rows_inside_the_hole(self):
        db = FakeDb(tickers=["NVDA", "AAPL", "TSLA"])
        items = [
            {"ticker": "NVDA", "ratingDate": "2026-06-21"},   # before the hole
            {"ticker": "NVDA", "ratingDate": "2026-06-22"},
            {"ticker": "AAPL", "ratingDate": "2026-09-01"},
            {"ticker": "AAPL", "ratingDate": "2026-12-09"},   # the daily feed owns this
            {"ticker": "AAPL", "ratingDate": None},
        ]
        out, actor = self._run(db, items)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["inserted"], 2)
        self.assertEqual(out["skipped"]["outside_window"], 2)
        self.assertEqual(out["skipped"]["no_rating_date"], 1)
        # default budget 0.015 USD -> 37 rows -> 2 tickers, 30-row cap
        payload = actor.call_args.args[0]
        self.assertEqual(payload["tickers"], "NVDA, AAPL")
        self.assertEqual(payload["maxItems"], 30)
        self.assertEqual(payload["daysBack"], (date(2026, 12, 9) - date(2026, 6, 22)).days + 1)
        self.assertEqual(json.loads(db.config[af.KEY_BACKFILL_DONE]), ["AAPL", "NVDA"])

    def test_once_a_day_and_moves_on_to_new_tickers(self):
        db = FakeDb(tickers=["NVDA", "AAPL", "TSLA", "AMD"])
        out, actor = self._run(db, [])
        self.assertEqual(out["tickers"], ["NVDA", "AAPL"])
        again, actor2 = self._run(db, [])
        self.assertEqual(again["status"], "already_ran")
        actor2.assert_not_called()
        db.config.pop(af.KEY_BACKFILL_DAY)                     # next day
        nxt, _ = self._run(db, [])
        self.assertEqual(nxt["tickers"], ["TSLA", "AMD"])

    def test_capped_run_leaves_last_ticker_for_later(self):
        db = FakeDb(tickers=["NVDA", "AAPL"])
        items = [{"ticker": "NVDA", "ratingDate": "2026-08-01"}] * 20 + \
                [{"ticker": "AAPL", "ratingDate": "2026-08-01"}] * 10
        out, _ = self._run(db, items)
        self.assertEqual(out["finished"], 1)
        self.assertEqual(json.loads(db.config[af.KEY_BACKFILL_DONE]), ["NVDA"])

    def test_budget_stop_spends_nothing(self):
        db = FakeDb(tickers=["NVDA"])
        out, actor = self._run(db, [], usage=3.80)
        self.assertEqual(out["status"], "budget_stop")
        actor.assert_not_called()
        out, actor = self._run(FakeDb(tickers=["NVDA"]), [], ANALYST_BACKFILL_DAILY_USD="0.001")
        self.assertEqual(out["status"], "budget_too_small")
        actor.assert_not_called()

    def test_nothing_left(self):
        db = FakeDb(config={af.KEY_BACKFILL_DONE: json.dumps(["NVDA"])}, tickers=["NVDA"])
        out, actor = self._run(db, [])
        self.assertEqual(out["status"], "nothing_left")
        actor.assert_not_called()


class TestProcessRow(unittest.TestCase):
    ROW = {"ticker": "NVDA", "brokerage": "The Goldman Sachs Group", "analyst": "A B",
           "action": "target_raised", "newRating": "Buy", "exchange": "NASDAQ",
           "targetCurrency": "USD", "ratingId": 123, "newTarget": "$200.00", "priorTarget": "180"}

    def _process(self, row, dates):
        db = MagicMock()
        db.execute.return_value.first.return_value = None      # not ingested yet
        seen, stats = set(), {"firm_matched": set(), "firm_new": set()}
        with patch("jobs.prediction_validator.prediction_exists_cross_scraper", return_value=False):
            return [af.process(dict(row), db, False, d, seen, stats) for d in dates]

    def test_maps_firm_direction_target_and_window(self):
        (status, d), = self._process(self.ROW, [datetime(2026, 7, 1)])
        self.assertEqual(status, "insert")
        self.assertEqual((d["firm"], d["direction"], d["target"], d["window"], d["sid"], d["date"]),
                         ("Goldman Sachs", "bullish", 200.0, 365, "mbap_123", "2026-07-01"))

    def test_same_firm_same_direction_on_a_later_day_is_a_new_call(self):
        out = self._process(self.ROW, [datetime(2026, 7, 1), datetime(2026, 7, 1), datetime(2026, 9, 1)])
        self.assertEqual([s for s, _ in out], ["insert", "dup_in_batch", "insert"])

    def test_share_class_is_stored_under_the_one_house_spelling(self):
        """BRK-B and BRK.B are one stock: the row, and the duplicate check
        inside one batch, use the dotted spelling the rest of the site uses."""
        rows = [{**self.ROW, "ticker": "brk-b", "exchange": "NYSE"},
                {**self.ROW, "ticker": "BRK.B", "exchange": "NYSE", "ratingId": 124}]
        db = MagicMock()
        db.execute.return_value.first.return_value = None
        seen, stats = set(), {"firm_matched": set(), "firm_new": set()}
        with patch("jobs.prediction_validator.prediction_exists_cross_scraper", return_value=False):
            out = [af.process(r, db, False, datetime(2026, 7, 1), seen, stats) for r in rows]
        self.assertEqual(out[0][0], "insert")
        self.assertEqual(out[0][1]["ticker"], "BRK.B")
        self.assertEqual(out[1][0], "dup_in_batch")

    def test_skips_quant_services_foreign_listings_and_untracked_actions(self):
        cases = [({"brokerage": "Weiss Ratings"}, "quant_rating_service"),
                 ({"exchange": "LON"}, "non_us_exchange"),
                 ({"targetCurrency": "GBP"}, "non_usd_target"),
                 ({"action": "reiterate"}, "action_not_tracked"),
                 ({"ratingId": None}, "no_rating_id")]
        for change, want in cases:
            (status, _), = self._process({**self.ROW, **change}, [datetime(2026, 7, 1)])
            self.assertEqual(status, want, change)


class TestDates(unittest.TestCase):
    def test_new_york_day(self):
        # 02:00 UTC Thursday is still Wednesday evening in New York
        self.assertEqual(af.us_eastern_today(datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)),
                         date(2026, 12, 9))

    def test_parse_rating_date(self):
        self.assertEqual(af.parse_rating_date("2026-08-14"), datetime(2026, 8, 14))
        self.assertEqual(af.parse_rating_date("2026-08-14T13:00:00Z"), datetime(2026, 8, 14))
        self.assertIsNone(af.parse_rating_date("Aug 14"))
        self.assertIsNone(af.parse_rating_date(None))


if __name__ == "__main__":
    unittest.main()
