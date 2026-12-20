"""Per-ticker "most accurate" list: three-tier accuracy + shrinkage ranking.

Regression for the NVDA list that showed five forecasters at 100% on 3-4
calls each above records with real sample sizes.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.ticker_ranking import rank_ticker_forecasters, three_tier_accuracy


class TestTickerRanking(unittest.TestCase):
    def test_three_tier(self):
        # 3,974 right, 1,012 close of 9,095 scored = UBS profile figure.
        self.assertEqual(three_tier_accuracy(3974, 1012, 9095), 49.3)
        self.assertEqual(three_tier_accuracy(0, 0, 0), 0.0)

    def test_tiny_perfect_samples_do_not_top_the_list(self):
        stats = [
            # (forecaster_id, scored, right, close)
            (1, 3, 3, 0),     # 100% on 3
            (2, 4, 4, 0),     # 100% on 4
            (3, 60, 42, 6),   # 75% on 60
            (4, 120, 66, 12), # 60% on 120
            (5, 40, 14, 4),   # 40% on 40
        ]
        ranked = rank_ticker_forecasters(stats, min_scored=3, shrink_c=20)
        self.assertEqual(ranked[0]["forecaster_id"], 3)
        # raw accuracy is what is shown, never the adjusted score
        self.assertEqual(ranked[0]["accuracy"], 75.0)
        ids = [r["forecaster_id"] for r in ranked]
        self.assertLess(ids.index(3), ids.index(2))
        self.assertLess(ids.index(3), ids.index(1))

    def test_floor_drops_one_and_two_call_records(self):
        ranked = rank_ticker_forecasters([(1, 2, 2, 0), (2, 5, 3, 0)], min_scored=3)
        self.assertEqual([r["forecaster_id"] for r in ranked], [2])

    def test_min_scored_param(self):
        ranked = rank_ticker_forecasters([(1, 9, 9, 0), (2, 10, 6, 0)], min_scored=10)
        self.assertEqual([r["forecaster_id"] for r in ranked], [2])

    def test_close_counts_half(self):
        ranked = rank_ticker_forecasters([(1, 10, 4, 2)], min_scored=3)
        self.assertEqual(ranked[0]["accuracy"], 50.0)
        self.assertEqual(ranked[0]["close"], 2)

    def test_empty(self):
        self.assertEqual(rank_ticker_forecasters([]), [])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestForecasterSourcesOnPostgres(unittest.TestCase):
    """Which source each forecaster's calls on a ticker came from (real Postgres)."""

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "outcome text, source_type text, verified_by text)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        with self.engine.begin() as c:
            c.execute(self.text("DROP TABLE IF EXISTS predictions"))

    def _add(self, fid, ticker, outcome, source_type, verified_by=None, n=1):
        with self.engine.begin() as c:
            for _ in range(n):
                c.execute(self.text(
                    "INSERT INTO predictions (forecaster_id, ticker, outcome, source_type, verified_by) "
                    "VALUES (:f, :t, :o, :s, :v)"),
                    {"f": fid, "t": ticker, "o": outcome, "s": source_type, "v": verified_by})

    def test_main_source_per_forecaster_on_the_ticker(self):
        from services.ticker_ranking import ticker_forecaster_sources

        self._add(1, "NVDA", "hit", "article", "massive_benzinga", n=3)   # analyst
        self._add(2, "NVDA", "miss", "youtube", n=4)                       # YouTube channel
        self._add(3, "NVDA", "near", "x", "x_scraper", n=2)                # X account
        self._add(4, "NVDA", "hit", "youtube", n=1)                        # mostly analyst calls,
        self._add(4, "NVDA", "hit", None, "fmp_grades", n=3)               # so counts as Wall St
        self._add(5, "NVDA", "pending", "article", n=5)                    # nothing scored
        self._add(6, "AAPL", "hit", "youtube", n=5)                        # another ticker
        self._add(7, "NVDA", "hit", "user", n=2)                           # community

        out = ticker_forecaster_sources(self.db, "NVDA", [1, 2, 3, 4, 5, 6, 7, 99])
        self.assertEqual(out, {1: "wallst", 2: "youtube", 3: "x", 4: "wallst", 7: "other"})
        self.assertEqual(ticker_forecaster_sources(self.db, "NVDA", []), {})

    def test_an_error_returns_nothing_and_leaves_the_session_usable(self):
        from services.ticker_ranking import ticker_forecaster_sources

        with self.engine.begin() as c:
            c.execute(self.text("ALTER TABLE predictions DROP COLUMN verified_by"))
        self.assertEqual(ticker_forecaster_sources(self.db, "NVDA", [1]), {})
        self.assertEqual(self.db.execute(self.text("SELECT 1")).scalar(), 1)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestLatestCallsOnPostgres(unittest.TestCase):
    """Each listed forecaster's newest call on one ticker (real Postgres)."""

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, prediction_date timestamp, evaluation_date timestamp, outcome text, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, source_type text, "
                "source_timestamp_seconds int, conviction_level text, is_reported_speech boolean, "
                "is_holding_disclosure boolean, is_no_claim boolean, is_no_gradeable_claim boolean)"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        with self.engine.begin() as c:
            c.execute(self.text("DROP TABLE IF EXISTS predictions"))

    def _add(self, fid, ticker, day, direction="bullish", outcome="hit", ambiguous=None):
        with self.engine.begin() as c:
            c.execute(self.text(
                "INSERT INTO predictions (forecaster_id, ticker, direction, prediction_date, "
                "evaluation_date, outcome, is_ambiguous_symbol, source_type) "
                "VALUES (:f, :t, :d, :p, CAST(:p AS timestamp) + interval '90 days', :o, :a, 'article')"),
                {"f": fid, "t": ticker, "d": direction, "p": day, "o": outcome, "a": ambiguous})

    def test_newest_call_per_forecaster_open_or_checked(self):
        from services.ticker_ranking import ticker_latest_calls

        self._add(1, "NVDA", "2026-01-05", "bullish", "hit")
        self._add(1, "NVDA", "2026-05-06", "bearish", "pending")      # newest for 1: open
        self._add(1, "AAPL", "2026-11-01", "bullish", "pending")      # another ticker
        self._add(2, "NVDA", "2025-03-01", "bullish", "miss")
        self._add(2, "NVDA", "2026-06-01", "bullish", "pending", ambiguous=True)  # hidden row
        self._add(3, "NVDA", "2026-02-02", "bearish", "near")

        out = ticker_latest_calls(self.db, "NVDA", [1, 2, 3, 99])
        self.assertEqual(set(out), {1, 2, 3})
        self.assertEqual((out[1]["direction"], out[1]["outcome"]), ("bearish", "pending"))
        self.assertTrue(out[1]["prediction_date"].startswith("2026-05-06"))
        self.assertTrue(out[2]["prediction_date"].startswith("2025-03-01"))
        self.assertEqual(out[3]["outcome"], "near")
        self.assertEqual(ticker_latest_calls(self.db, "NVDA", []), {})

    def test_rows_hidden_from_a_record_are_not_its_newest_call(self):
        """The newest call shown next to a ranked forecaster comes from the
        same rows as their record: no YouTube row without a video timestamp,
        no call the judge turned away (2026-12-20, Meet Kevin on PLTR)."""
        from services.ticker_ranking import ticker_latest_calls

        self._add(1, "PLTR", "2026-01-05", "bullish", "hit")
        with self.engine.begin() as c:
            c.execute(self.text(
                "INSERT INTO predictions (forecaster_id, ticker, direction, prediction_date, outcome, "
                "source_type, source_timestamp_seconds) VALUES "
                "(1, 'PLTR', 'bearish', '2026-06-23', 'pending', 'youtube', NULL)"))
            c.execute(self.text(
                "INSERT INTO predictions (forecaster_id, ticker, direction, prediction_date, outcome, "
                "source_type, is_no_gradeable_claim) VALUES (1, 'PLTR', 'bearish', '2026-07-01', 'pending', 'youtube', TRUE)"))
        out = ticker_latest_calls(self.db, "PLTR", [1])
        self.assertTrue(out[1]["prediction_date"].startswith("2026-01-05"))

    def test_an_error_returns_nothing_and_leaves_the_session_usable(self):
        from services.ticker_ranking import ticker_latest_calls

        with self.engine.begin() as c:
            c.execute(self.text("ALTER TABLE predictions DROP COLUMN direction"))
        self.assertEqual(ticker_latest_calls(self.db, "NVDA", [1]), {})
        self.assertEqual(self.db.execute(self.text("SELECT 1")).scalar(), 1)


class TestOneRecordFilter(unittest.TestCase):
    """The stock page's ranking, the ranked forecasters' newest calls and
    /forecaster/{id}/on-ticker/{ticker} count the same rows (2026-12-20:
    the PLTR ranking said Meet Kevin had 8 checked calls there while his
    on-ticker record, which hides YouTube rows with no video timestamp,
    said 0)."""

    def test_one_filter_for_every_per_stock_record(self):
        import inspect

        import routers.assets as assets
        import services.call_check as cc
        import services.ticker_ranking as tr
        from services.prediction_visibility import stock_record_filter_sql

        frag = stock_record_filter_sql("p")
        self.assertIn("source_timestamp_seconds IS NULL", frag)
        self.assertIn("is_no_gradeable_claim", frag)
        self.assertIn("is_reported_speech", frag)
        self.assertIn("is_ambiguous_symbol", frag)
        self.assertEqual(assets._RECORD_NA, stock_record_filter_sql("predictions"))
        consensus = inspect.getsource(assets.get_asset_consensus)
        self.assertIn("{_RECORD_NA}", consensus[consensus.index("fc_stat_rows"):])
        self.assertIn("stock_record_filter_sql('p')", inspect.getsource(cc.forecaster_on_ticker))
        self.assertIn('stock_record_filter_sql("p")', inspect.getsource(tr.ticker_latest_calls))

