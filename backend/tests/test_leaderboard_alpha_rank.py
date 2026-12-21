"""Alpha-ranked leaderboard (2026-12).

The default leaderboard ranking moved from accuracy to alpha: the average
13-week return above the S&P 500 of a forecaster's bullish calls from the last
2 years, shrunk toward zero for small samples (services/alpha_rank.py).

These tests pin the contract without a real database (same mocked-Session
approach as test_leaderboard_sector_filter):

  - the shrinkage math, and that the SQL sort key is the same formula
  - the ranking query: side table, bullish-only, 2-year window, call floor,
    visibility filters, and that slice filters are applied
  - a bearish filter ranks on bearish calls; a neutral filter has no alpha
  - the endpoint falls back to accuracy when the alpha table is missing or the
    slice is too thin, and backs off instead of failing on every request
  - the fill job only ever INSERTs into the side table (never touches
    predictions) and is a no-op until the migration has run
"""
import os
import sys
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import leaderboard as lb
from services.alpha_rank import (
    ALPHA_MIN_CALLS, ALPHA_SHRINK_K, ALPHA_TABLE, ALPHA_WINDOW_DAYS,
    shrunk_alpha_score, shrunk_alpha_score_sql,
)


def _mock_db(rows_for=None, raise_on=None):
    """Session mock that records every statement. ``rows_for`` maps a SQL
    substring to the rows that statement returns; ``raise_on`` is a SQL
    substring whose statement raises."""
    captured = []
    db = MagicMock()

    def _execute(stmt, params=None):
        sql = str(stmt)
        captured.append({"sql": sql, "params": params or {}})
        if raise_on and raise_on in sql:
            raise RuntimeError('relation "prediction_alpha_13w" does not exist')
        result = MagicMock()
        rows = []
        for needle, value in (rows_for or {}).items():
            if needle in sql:
                rows = value
                break
        result.fetchall.return_value = rows
        result.scalar.return_value = None
        return result

    db.execute.side_effect = _execute
    return db, captured


def _forecaster_row(fid, name, total=80, hits=40, acc=55.0):
    # id, name, handle, platform, channel_url, subscriber_count, profile_image_url,
    # streak, firm, total, correct, accuracy, avg_return, disclosure_count, follow_through
    return (fid, name, f"h{fid}", "institutional", None, 0, None, 0, "Firm", total, hits, acc, 3.2, 0, None)


class TestShrinkage(unittest.TestCase):
    def test_small_sample_is_pulled_toward_zero(self):
        # 10 calls at +30% must rank BELOW 80 calls at +20%.
        lucky = shrunk_alpha_score(30.0, 10)
        solid = shrunk_alpha_score(20.0, 80)
        self.assertAlmostEqual(lucky, 30.0 * 10 / (10 + ALPHA_SHRINK_K))
        self.assertAlmostEqual(solid, 20.0 * 80 / (80 + ALPHA_SHRINK_K))
        self.assertLess(lucky, solid)

    def test_negative_alpha_stays_negative_and_zero_calls_is_zero(self):
        self.assertLess(shrunk_alpha_score(-5.0, 40), 0)
        self.assertEqual(shrunk_alpha_score(12.0, 0), 0.0)

    def test_sql_sort_key_matches_python_formula(self):
        expr = shrunk_alpha_score_sql("AVG(a.alpha_13w)", "COUNT(*)")
        self.assertIn("AVG(a.alpha_13w)", expr)
        self.assertIn(f"+ {ALPHA_SHRINK_K}.0", expr)
        # Same arithmetic, evaluated with plain numbers.
        value = eval(expr.replace("AVG(a.alpha_13w)", "20.0").replace("COUNT(*)", "80"))
        self.assertAlmostEqual(value, shrunk_alpha_score(20.0, 80))


class TestAlphaRankingQuery(unittest.TestCase):
    def _ranking_sql(self, captured):
        return next(c for c in captured if f"FROM {ALPHA_TABLE} a" in c["sql"])

    def test_default_board_query_shape(self):
        db, captured = _mock_db()
        self.assertEqual(lb._build_alpha_leaderboard(db), [])
        q = self._ranking_sql(captured)
        sql = q["sql"]
        self.assertIn("JOIN predictions p ON p.id = a.prediction_id", sql)
        self.assertIn("p.direction = 'bullish'", sql)
        self.assertIn(f"a.window_close > CURRENT_DATE - {ALPHA_WINDOW_DAYS}", sql)
        self.assertIn("a.window_close <= CURRENT_DATE", sql)
        self.assertIn("HAVING COUNT(*) >= :alpha_min_calls", sql)
        self.assertEqual(q["params"]["alpha_min_calls"], ALPHA_MIN_CALLS)
        # Ordered by the shrunk score, not the raw average.
        self.assertIn(f"ORDER BY {shrunk_alpha_score_sql('AVG(a.alpha_13w)', 'COUNT(*)')} DESC", sql)
        # Same visibility rules as every other leaderboard surface.
        from services.prediction_visibility import yt_visible_filter
        self.assertIn(yt_visible_filter("p"), sql)
        self.assertIn("NOT IN ('insider', 'congress')", sql)
        # The 13-week alpha prices every call; it must not depend on the scorer's outcome.
        self.assertNotIn("p.outcome IN", sql)

    def test_slice_filters_reach_the_ranking_query(self):
        db, captured = _mock_db()
        lb._build_alpha_leaderboard(db, sector="Technology", source="wallst", timeframe="long", min_calls=50)
        q = self._ranking_sql(captured)
        self.assertIn("p.sector = ANY(:sf_p)", q["sql"])
        self.assertIn("Technology", q["params"]["sf_p"])
        self.assertIn("p.source_type = 'article'", q["sql"])
        self.assertIn("p.window_days >= 365", q["sql"])
        self.assertEqual(q["params"]["alpha_min_calls"], 50)

    def test_min_calls_can_not_go_below_the_floor(self):
        db, captured = _mock_db()
        lb._build_alpha_leaderboard(db, min_calls=1)
        self.assertEqual(self._ranking_sql(captured)["params"]["alpha_min_calls"], ALPHA_MIN_CALLS)

    def test_bearish_filter_ranks_on_bearish_calls(self):
        db, captured = _mock_db()
        lb._build_alpha_leaderboard(db, direction="bearish")
        sql = self._ranking_sql(captured)["sql"]
        self.assertIn("p.direction = 'bearish'", sql)
        self.assertNotIn("p.direction = 'bullish'", sql)

    def test_neutral_filter_has_no_alpha_ranking(self):
        db, captured = _mock_db()
        self.assertIsNone(lb._build_alpha_leaderboard(db, direction="neutral"))
        self.assertEqual(captured, [])

    def test_rows_show_raw_average_and_call_count_never_the_score(self):
        ranked = [(7, 80, 20.0), (9, 10, 30.0)]  # already ordered by the DB
        db, _ = _mock_db(rows_for={
            f"FROM {ALPHA_TABLE} a": ranked,
            "FROM forecasters f WHERE f.id = ANY": [_forecaster_row(7, "Solid Analyst"), _forecaster_row(9, "Lucky Analyst")],
        })
        with patch.object(lb, "_enrich_primary_source"), patch.object(lb, "_enrich_sector_strengths"), \
             patch.object(lb, "_enrich_category_stats"), patch.object(lb, "_enrich_ranking_stats"):
            rows = lb._build_alpha_leaderboard(db)
        self.assertEqual([r["name"] for r in rows], ["Solid Analyst", "Lucky Analyst"])
        self.assertEqual([r["rank"] for r in rows], [1, 2])
        top = rows[0]
        self.assertEqual(top["alpha"], 20.0)            # raw average, as shown
        self.assertEqual(top["alpha_calls"], 80)
        self.assertEqual(top["ranked_by"], "alpha")
        self.assertEqual(top["accuracy_rate"], 55.0)    # accuracy still on the row
        self.assertEqual(top["total_predictions"], 80)
        for r in rows:
            self.assertNotIn("score", r)
            self.assertNotIn("alpha_score", r)

    def test_rows_carry_the_plain_stock_and_sp500_averages(self):
        # alpha = stock - S&P over the same calls; the site and plug-in show
        # the two plain numbers, alpha only orders the rows.
        ranked = [(7, 80, 20.0, 31.04, 11.04)]
        db, captured = _mock_db(rows_for={
            f"FROM {ALPHA_TABLE} a": ranked,
            "FROM forecasters f WHERE f.id = ANY": [_forecaster_row(7, "Solid Analyst")],
        })
        with patch.object(lb, "_enrich_primary_source"), patch.object(lb, "_enrich_sector_strengths"), \
             patch.object(lb, "_enrich_category_stats"), patch.object(lb, "_enrich_ranking_stats"):
            rows = lb._build_alpha_leaderboard(db)
        self.assertIn("AVG(a.stock_return)", self._ranking_sql(captured)["sql"])
        self.assertIn("AVG(a.spy_return)", self._ranking_sql(captured)["sql"])
        self.assertEqual(rows[0]["avg_stock_return_13w"], 31.04)
        self.assertEqual(rows[0]["avg_sp500_return_13w"], 11.04)
        self.assertEqual(rows[0]["alpha"], 20.0)


class TestFallbackToAccuracy(unittest.TestCase):
    def setUp(self):
        lb._filtered_cache.clear()
        lb._alpha_unavailable_until = 0

    def tearDown(self):
        lb._filtered_cache.clear()
        lb._alpha_unavailable_until = 0

    def test_missing_table_falls_back_and_backs_off(self):
        db, captured = _mock_db(raise_on=f"FROM {ALPHA_TABLE} a")
        self.assertIsNone(lb._alpha_leaderboard_cached(db))
        db.rollback.assert_called()
        n = len(captured)
        # Second call inside the back-off window must not hit the DB again.
        self.assertIsNone(lb._alpha_leaderboard_cached(db))
        self.assertEqual(len(captured), n)

    def test_thin_slice_falls_back(self):
        thin = [{"id": i, "ranked_by": "alpha"} for i in range(lb.ALPHA_MIN_BOARD - 1)]
        with patch.object(lb, "_build_alpha_leaderboard", return_value=thin):
            self.assertIsNone(lb._alpha_leaderboard_cached(MagicMock(), source="x"))

    def test_full_board_is_returned_and_cached(self):
        board = [{"id": i, "ranked_by": "alpha"} for i in range(lb.ALPHA_MIN_BOARD)]
        with patch.object(lb, "_build_alpha_leaderboard", return_value=board) as build:
            self.assertEqual(lb._alpha_leaderboard_cached(MagicMock()), board)
            self.assertEqual(lb._alpha_leaderboard_cached(MagicMock()), board)
            self.assertEqual(build.call_count, 1)

    def test_small_limit_still_ranks_by_alpha(self):
        # ?limit=5 used to build only 5 rows, fail the ALPHA_MIN_BOARD check
        # and fall back to accuracy. The board is now built with at least
        # ALPHA_MIN_BOARD rows; the endpoint slices it to the caller's limit.
        board = [{"id": i, "ranked_by": "alpha"} for i in range(lb.ALPHA_MIN_BOARD)]
        with patch.object(lb, "_build_alpha_leaderboard", return_value=board) as build:
            self.assertEqual(lb._alpha_leaderboard_cached(MagicMock(), limit=5), board)
            self.assertEqual(build.call_args.kwargs["limit"], lb.ALPHA_MIN_BOARD)

    def test_limit_is_capped_at_100(self):
        board = [{"id": i, "ranked_by": "alpha"} for i in range(lb.ALPHA_MIN_BOARD)]
        with patch.object(lb, "_build_alpha_leaderboard", return_value=board) as build:
            lb._alpha_leaderboard_cached(MagicMock(), limit=500)
            self.assertEqual(build.call_args.kwargs["limit"], 100)


class TestFillJob(unittest.TestCase):
    def test_sql_only_inserts_into_the_side_table(self):
        from jobs import refresh_alpha_13w as job
        sql = job._FILL_SQL
        self.assertIn(f"INSERT INTO {ALPHA_TABLE}", sql)
        self.assertIn("ON CONFLICT (prediction_id) DO NOTHING", sql)
        self.assertIn("FROM price_bars b", sql)
        self.assertIn("b.ticker = 'SPY'", sql)
        upper = sql.upper()
        for forbidden in ("DELETE", "UPDATE PREDICTIONS", "INSERT INTO PREDICTIONS", "TRUNCATE", "DROP "):
            self.assertNotIn(forbidden, upper)
        # Entry is the first close AFTER the call date (tradeable by a follower).
        self.assertIn("b.bar_date > c.d", sql)

    def test_noop_until_the_migration_has_run(self):
        from jobs import refresh_alpha_13w as job
        db, captured = _mock_db()   # to_regclass -> None => table missing
        out = job.refresh_alpha_13w(db, today=date(2026, 12, 8))
        self.assertEqual(out["inserted"], 0)
        self.assertEqual(out.get("skipped"), "no_table")
        self.assertFalse(any("INSERT" in c["sql"] for c in captured))


if __name__ == "__main__":
    unittest.main()
