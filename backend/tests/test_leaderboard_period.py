"""Leaderboard limited to a calendar period (?date_from= / ?date_to=).

"Who was best in tech in 2025?" The period swaps the default 2-year recency
window for the asked dates: the ranking uses calls whose 13-week window closed
in the period, accuracy uses calls checked in it (services/leaderboard_period).

  - parsing: one or both ends, capped at today, bad input refused
  - the queries: the period reaches the ranking, the accuracy and the
    right / close / wrong counts, on both rankings (mocked Session)
  - the numbers: a real Postgres when TEST_PG_URL is set (throwaway cluster)
"""
import datetime as dt
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import leaderboard as lb
from services.alpha_rank import ALPHA_TABLE, ALPHA_WINDOW_DAYS
from services.leaderboard_period import (
    BadPeriod, EARLIEST, parse_period, period_fields, period_params,
)

TODAY = dt.date(2026, 12, 10)
Y2025 = (dt.date(2025, 1, 1), dt.date(2025, 12, 31))


def _mock_db(rows_for=None):
    captured = []
    db = MagicMock()

    def _execute(stmt, params=None):
        sql = str(stmt)
        captured.append({"sql": sql, "params": params or {}})
        result = MagicMock()
        rows = []
        for needle, value in (rows_for or {}).items():
            if needle in sql:
                rows = value
                break
        result.fetchall.return_value = rows
        return result

    db.execute.side_effect = _execute
    return db, captured


class TestParsePeriod(unittest.TestCase):
    def test_no_dates_means_no_period(self):
        self.assertIsNone(parse_period(None, None, TODAY))
        self.assertIsNone(parse_period("", "", TODAY))

    def test_a_whole_year(self):
        self.assertEqual(parse_period("2025-01-01", "2025-12-31", TODAY), Y2025)

    def test_one_end_is_filled_in(self):
        self.assertEqual(parse_period("2026-06-01", None, TODAY), (dt.date(2026, 6, 1), TODAY))
        self.assertEqual(parse_period(None, "2024-12-31", TODAY), (EARLIEST, dt.date(2024, 12, 31)))

    def test_the_end_is_capped_at_today(self):
        # The current year so far: nothing is checked in the future.
        self.assertEqual(parse_period("2026-01-01", "2026-12-31", TODAY), (dt.date(2026, 1, 1), TODAY))

    def test_bad_input_is_refused(self):
        for bad in (("2025-13-01", None), ("last year", None), (None, "31/12/2025"),
                    ("2025-06-01", "2025-05-01"), ("2027-01-01", "2027-12-31")):
            with self.assertRaises(BadPeriod, msg=bad):
                parse_period(bad[0], bad[1], TODAY)

    def test_params_are_a_half_open_range_and_rows_say_the_period(self):
        self.assertEqual(period_params(Y2025),
                         {"period_from": dt.date(2025, 1, 1), "period_end": dt.date(2026, 1, 1)})
        self.assertEqual(period_fields(Y2025), {"period_from": "2025-01-01", "period_to": "2025-12-31"})
        self.assertEqual(period_fields(None), {})


class TestPeriodReachesTheQueries(unittest.TestCase):
    def test_alpha_ranking_uses_the_period_instead_of_the_last_two_years(self):
        db, captured = _mock_db()
        lb._build_alpha_leaderboard(db, sector="Technology", period=Y2025)
        q = next(c for c in captured if f"FROM {ALPHA_TABLE} a" in c["sql"])
        self.assertIn("a.window_close >= :period_from AND a.window_close < :period_end", q["sql"])
        self.assertNotIn(f"CURRENT_DATE - {ALPHA_WINDOW_DAYS}", q["sql"])
        self.assertIn("a.window_close <= CURRENT_DATE", q["sql"])
        self.assertEqual(q["params"]["period_from"], dt.date(2025, 1, 1))
        self.assertEqual(q["params"]["period_end"], dt.date(2026, 1, 1))
        # The sector filter still applies.
        self.assertIn("Technology", q["params"]["sf_p"])

    def test_without_a_period_nothing_changes(self):
        db, captured = _mock_db()
        lb._build_alpha_leaderboard(db)
        q = next(c for c in captured if f"FROM {ALPHA_TABLE} a" in c["sql"])
        self.assertIn(f"a.window_close > CURRENT_DATE - {ALPHA_WINDOW_DAYS}", q["sql"])
        self.assertNotIn("period_from", q["sql"])
        self.assertNotIn("period_from", q["params"])

    def test_alpha_board_counts_accuracy_inside_the_period(self):
        ranked = [(7, 40, 12.0)]
        frow = (7, "Analyst", "h7", "institutional", None, 0, None, 0, "Firm", 900, 450, 50.0, 3.2, 0, None)
        db, captured = _mock_db(rows_for={
            f"FROM {ALPHA_TABLE} a": ranked,
            "FROM forecasters f WHERE f.id = ANY": [frow],
        })
        with patch.object(lb, "_enrich_primary_source"), patch.object(lb, "_enrich_sector_strengths"), \
             patch.object(lb, "_enrich_category_stats"), patch.object(lb, "_enrich_ranking_stats"):
            rows = lb._build_alpha_leaderboard(db, period=Y2025)
        checked = "p.evaluation_date >= :period_from AND p.evaluation_date < :period_end"
        acc = next(c for c in captured if "AS accuracy" in c["sql"])
        self.assertIn(checked, acc["sql"])
        self.assertEqual(acc["params"]["period_end"], dt.date(2026, 1, 1))
        counts = next(c for c in captured if "GROUP BY p.forecaster_id, p.outcome, p.direction" in c["sql"])
        self.assertIn(checked, counts["sql"])
        # A period board never shows whole-career cached stats next to a period ranking.
        self.assertEqual(rows[0]["total_predictions"], 0)
        self.assertEqual((rows[0]["period_from"], rows[0]["period_to"]), ("2025-01-01", "2025-12-31"))

    def test_accuracy_ranking_counts_only_calls_checked_in_the_period(self):
        db, captured = _mock_db()
        self.assertEqual(lb._build_filtered_leaderboard(db, sort="accuracy", period=Y2025), [])
        q = next(c for c in captured if "HAVING COUNT(*) >= :min_preds" in c["sql"])
        self.assertIn("p.evaluation_date >= :period_from AND p.evaluation_date < :period_end", q["sql"])
        self.assertEqual(q["params"]["period_from"], dt.date(2025, 1, 1))


class TestEndpoint(unittest.TestCase):
    def setUp(self):
        lb._filtered_cache.clear()
        lb._alpha_unavailable_until = 0

    tearDown = setUp

    def _call(self, **kw):
        args = dict(request=MagicMock(), db=MagicMock(), sector=None, period_days=None, direction=None,
                    tab=None, filter=None, call_type=None, sort=None, limit=10, min_predictions=None,
                    timeframe=None, source=None, include_dormant=False, date_from=None, date_to=None)
        args.update(kw)
        fn = getattr(lb.get_leaderboard, "__wrapped__", lb.get_leaderboard)
        return fn(**args)

    def test_period_is_passed_on_and_cached_apart_from_the_default_board(self):
        board = [{"id": i, "ranked_by": "alpha"} for i in range(lb.ALPHA_MIN_BOARD)]
        with patch.object(lb, "_build_alpha_leaderboard", return_value=board) as build, \
             patch.object(lb, "_apply_dormancy", side_effect=lambda db, rows, inc: rows):
            self._call(date_from="2025-01-01", date_to="2025-12-31")
            self.assertEqual(build.call_args.kwargs["period"], Y2025)
            self._call()
            self.assertIsNone(build.call_args.kwargs["period"])
            self.assertEqual(build.call_count, 2)
            self._call(date_from="2025-01-01", date_to="2025-12-31")
            self.assertEqual(build.call_count, 2)  # served from the cache

    def test_thin_period_falls_back_to_accuracy_inside_the_same_period(self):
        with patch.object(lb, "_build_alpha_leaderboard", return_value=[]), \
             patch.object(lb, "_build_filtered_leaderboard", return_value=[]) as acc, \
             patch.object(lb, "_apply_dormancy", side_effect=lambda db, rows, inc: rows):
            self._call(date_from="2025-01-01", date_to="2025-03-31")
            self.assertEqual(acc.call_args.kwargs["period"], (dt.date(2025, 1, 1), dt.date(2025, 3, 31)))
            self.assertEqual(acc.call_args.kwargs["min_predictions"], 10)

    def test_bad_dates_are_a_400(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            self._call(date_from="2025-06-01", date_to="2025-01-01")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_cache_drops_its_oldest_entries(self):
        for i in range(lb.FILTERED_CACHE_MAX + 25):
            lb._filtered_cache_put(f"k{i}", [])
        self.assertEqual(len(lb._filtered_cache), lb.FILTERED_CACHE_MAX)
        self.assertIn(f"k{lb.FILTERED_CACHE_MAX + 24}", lb._filtered_cache)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestPeriodOnPostgres(unittest.TestCase):
    """Forecaster 7 was strong in 2025 and poor in 2026; forecaster 8 the
    other way round. A 2025 board must show only what happened in 2025."""

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        from services import sector_filter

        sector_filter._cache.update({"p": None, "ts": None, "at": 0.0})
        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors, "
                           "prediction_alpha_13w"))
            c.execute(text(
                "CREATE TABLE forecasters (id int PRIMARY KEY, name text, handle text, platform text, "
                "channel_url text, subscriber_count int, profile_image_url text, streak int, firm text, "
                "total_predictions int, correct_predictions int, accuracy_score float, avg_return float, "
                "disclosure_count int, avg_follow_through_3m float)"))
            c.execute(text("INSERT INTO forecasters (id, name, platform, total_predictions, "
                           "correct_predictions, accuracy_score) VALUES "
                           "(7, 'Strong In 2025', 'institutional', 999, 500, 50.1), "
                           "(8, 'Strong In 2026', 'institutional', 999, 500, 50.1)"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, company_name text, sector text)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, prediction_date timestamp, evaluation_date timestamp, "
                "window_days int, sector text, source_type text, verified_by text, call_type text, "
                "actual_return float, alpha float, evaluated_at timestamp, "
                "source_timestamp_seconds int, conviction_level text, is_reported_speech boolean, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, "
                "is_holding_disclosure boolean, is_no_claim boolean, is_no_gradeable_claim boolean)"))
            c.execute(text(
                "CREATE TABLE prediction_alpha_13w (prediction_id int PRIMARY KEY, window_close date, "
                "alpha_13w float, stock_return float, spy_return float)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def _add(self, fid, outcome, checked, alpha, n=1, direction="bullish", sector="Technology"):
        with self.engine.begin() as c:
            for _ in range(n):
                pid = c.execute(self.text(
                    "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, prediction_date, "
                    "evaluation_date, window_days, sector, source_type) "
                    "VALUES (:f, 'NVDA', :d, :o, :pd, :ed, 90, :s, 'article') RETURNING id"),
                    {"f": fid, "d": direction, "o": outcome, "pd": checked - dt.timedelta(days=91),
                     "ed": checked, "s": sector}).scalar()
                c.execute(self.text("INSERT INTO prediction_alpha_13w VALUES (:p, :w, :a, :a + 1, 1)"),
                          {"p": pid, "w": checked.date(), "a": alpha})

    def _board(self, **kw):
        with patch.object(lb, "_enrich_primary_source"), patch.object(lb, "_enrich_sector_strengths"), \
             patch.object(lb, "_enrich_category_stats"), patch.object(lb, "_enrich_ranking_stats"):
            return lb._build_alpha_leaderboard(self.db, **kw)

    def test_a_year_board_shows_only_that_year(self):
        in_2025, in_2026 = dt.datetime(2025, 6, 15), dt.datetime(2026, 3, 15)
        # Forecaster 7: 2025 = 9 right + 2 close + 1 wrong, +10 above the market.
        self._add(7, "hit", in_2025, 10.0, n=9)
        self._add(7, "near", in_2025, 10.0, n=2)
        self._add(7, "miss", in_2025, 10.0, n=1)
        self._add(7, "miss", in_2026, -20.0, n=12)
        # Forecaster 8: 2025 = 4 right + 8 wrong, +2; 2026 much better.
        self._add(8, "correct", in_2025, 2.0, n=4)
        self._add(8, "incorrect", in_2025, 2.0, n=8)
        self._add(8, "hit", in_2026, 30.0, n=12)
        # Edges: the first and the last day of the year are inside, the next day is not.
        self._add(8, "hit", dt.datetime(2025, 1, 1), 2.0)
        self._add(8, "hit", dt.datetime(2025, 12, 31, 18, 0), 2.0)
        self._add(8, "hit", dt.datetime(2026, 1, 1), 30.0)

        rows = self._board(period=Y2025)
        self.assertEqual([r["name"] for r in rows], ["Strong In 2025", "Strong In 2026"])
        top, second = rows
        self.assertEqual((top["alpha"], top["alpha_calls"]), (10.0, 12))
        self.assertEqual((top["hits"], top["nears"], top["misses"]), (9, 2, 1))
        self.assertEqual(top["scored_count"], 12)
        self.assertEqual(top["accuracy_rate"], round((9 + 1) / 12 * 100, 1))
        self.assertEqual((second["alpha"], second["alpha_calls"]), (2.0, 14))
        self.assertEqual((second["hits"], second["nears"], second["misses"]), (6, 0, 8))
        self.assertEqual(second["scored_count"], 14)
        for r in rows:
            self.assertEqual(r["hits"] + r["nears"] + r["misses"], r["scored_count"])
            self.assertEqual((r["period_from"], r["period_to"]), ("2025-01-01", "2025-12-31"))

        # The other year turns the order round.
        rows = self._board(period=(dt.date(2026, 1, 1), dt.date(2026, 12, 31)))
        self.assertEqual([r["name"] for r in rows], ["Strong In 2026", "Strong In 2025"])
        self.assertEqual((rows[0]["alpha"], rows[0]["alpha_calls"]), (30.0, 13))

    def test_period_and_sector_together(self):
        self._add(7, "hit", dt.datetime(2025, 6, 15), 10.0, n=12)
        self._add(8, "hit", dt.datetime(2025, 6, 15), 40.0, n=12, sector="Energy")
        rows = self._board(period=Y2025, sector="Technology")
        self.assertEqual([r["id"] for r in rows], [7])

    def test_accuracy_ranking_in_a_period(self):
        self._add(7, "hit", dt.datetime(2025, 6, 15), 1.0, n=9)
        self._add(7, "miss", dt.datetime(2025, 6, 15), 1.0, n=3)
        self._add(7, "miss", dt.datetime(2026, 3, 15), 1.0, n=30)
        self._add(8, "hit", dt.datetime(2025, 6, 15), 1.0, n=6)
        self._add(8, "miss", dt.datetime(2025, 6, 15), 1.0, n=6)
        with patch.object(lb, "_enrich_primary_source"), patch.object(lb, "_enrich_sector_strengths"), \
             patch.object(lb, "_enrich_category_stats"), patch.object(lb, "_enrich_ranking_stats"), \
             patch.object(lb, "_fetch_dormancy", return_value={}):
            rows = lb._build_filtered_leaderboard(self.db, sort="accuracy", min_predictions=10, period=Y2025)
        self.assertEqual([(r["id"], r["accuracy_rate"], r["scored_count"]) for r in rows],
                         [(7, 75.0, 12), (8, 50.0, 12)])
        self.assertEqual((rows[0]["hits"], rows[0]["misses"]), (9, 3))
        self.assertEqual(rows[0]["period_from"], "2025-01-01")


if __name__ == "__main__":
    unittest.main()
