"""Every sector view uses one rule (services/sector_filter).

Regressions fixed 2026-12-10:
  - a sector-filtered leaderboard showed the forecaster's whole-career
    hits / nears / misses next to the sector's scored count;
  - the ?sector= filter matched predictions.sector exactly, while the
    chips and /api/sectors read ticker_sectors only, and the profile used
    predictions.sector with a ticker_sectors fallback. A hand-corrected
    ticker (AEIS: reference row says Industrials, calls stamped
    Technology) counted under different sectors on different pages.

Pure-Python rule tests always run; the SQL tests run on Postgres when
TEST_PG_URL is set.
"""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import sector_filter as sf  # noqa: E402


class TestEffectiveSector(unittest.TestCase):
    def test_prediction_sector_wins(self):
        self.assertEqual(sf.effective_sector("Technology", "ELECTRICAL INDUSTRIAL APPARATUS"), "Technology")

    def test_falls_back_to_reference_row_when_unplaced(self):
        for p in (None, "", "Other", "Unknown", "something nobody maps"):
            with self.subTest(p=p):
                self.assertEqual(sf.effective_sector(p, "AIRCRAFT ENGINES & ENGINE PARTS"), "Industrials")

    def test_crypto_and_other(self):
        self.assertEqual(sf.effective_sector("Crypto", None), "Crypto")
        self.assertEqual(sf.effective_sector("", None), "Other")
        self.assertEqual(sf.effective_sector("Other", "Other"), "Other")

    def test_raw_prediction_sector_is_folded(self):
        self.assertEqual(sf.effective_sector("Professional Services", "Technology"), "Industrials")


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSectorViewsOnPostgres(unittest.TestCase):
    """Forecaster 1 (analyst):
         AEIS x4  p.sector='Technology', ts='ELECTRICAL INDUSTRIAL APPARATUS'  hit,hit,miss,pending
         NVDA x2  p.sector='',           ts='Technology'                        hit,near
         DUK  x3  p.sector='Utilities',  ts='Utilities'                         miss,miss,miss
         GE   x2  p.sector='Other',      ts='AIRCRAFT ENGINES & ENGINE PARTS'   hit,miss
       Effective sectors: Technology = AEIS + NVDA (5 scored: 3 hit, 1 near,
       1 miss; 1 pending), Utilities = DUK (3 scored), Industrials = GE (2).
    """

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        sf._cache.update(p=None, ts=None, at=0.0)
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors"))
            c.execute(text(
                "CREATE TABLE forecasters (id int PRIMARY KEY, name text, handle text, "
                "platform text, channel_url text, profile_image_url text, streak int, firm text)"
            ))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, sector text)"))
            c.execute(text("""
                CREATE TABLE predictions (
                    id serial PRIMARY KEY, forecaster_id int, ticker text, sector text,
                    outcome text, direction text DEFAULT 'bullish', alpha float,
                    actual_return float, window_days int DEFAULT 365, call_type text,
                    verified_by text DEFAULT 'massive_benzinga', source_type text DEFAULT 'article',
                    source_timestamp_seconds int, conviction_level text,
                    is_reported_speech boolean, is_ambiguous_symbol boolean,
                    is_weak_basket_call boolean, is_holding_disclosure boolean,
                    is_no_claim boolean, is_no_gradeable_claim boolean,
                    evaluated_at timestamp DEFAULT NOW(), evaluation_date timestamp,
                    prediction_date timestamp DEFAULT NOW())
            """))
            c.execute(text("INSERT INTO forecasters (id, name, platform) VALUES (1, 'Analyst One', 'institutional')"))
            c.execute(text("""INSERT INTO ticker_sectors VALUES
                ('AEIS', 'ELECTRICAL INDUSTRIAL APPARATUS'), ('NVDA', 'Technology'),
                ('DUK', 'Utilities'), ('GE', 'AIRCRAFT ENGINES & ENGINE PARTS')"""))
            rows = [("AEIS", "Technology", o) for o in ("hit", "hit", "miss", "pending")]
            rows += [("NVDA", "", o) for o in ("hit", "near")]
            rows += [("DUK", "Utilities", "miss")] * 3
            rows += [("GE", "Other", "hit"), ("GE", "Other", "miss")]
            for t, s, o in rows:
                c.execute(text(
                    "INSERT INTO predictions (forecaster_id, ticker, sector, outcome) VALUES (1, :t, :s, :o)"
                ), {"t": t, "s": s, "o": o})
        self.Session = sessionmaker(bind=self.engine)

    def _board(self, **kw):
        from routers import leaderboard as lb

        db = self.Session()
        try:
            with patch.object(lb, "_fetch_dormancy", return_value={}), \
                 patch.object(lb, "_enrich_primary_source"), \
                 patch.object(lb, "_enrich_category_stats"), \
                 patch.object(lb, "_enrich_ranking_stats"):
                return lb._build_filtered_leaderboard(db, min_predictions=1, **kw)
        finally:
            db.close()

    def test_filtered_counts_add_up_to_scored(self):
        rows = self._board(sector="Technology")
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["scored_count"], 5)  # AEIS 3 scored + NVDA 2 (empty p.sector -> ts)
        self.assertEqual((r["hits"], r["nears"], r["misses"]), (3, 1, 1))
        self.assertEqual(r["hits"] + r["nears"] + r["misses"], r["scored_count"])
        self.assertEqual(r["pending_count"], 1)

    def test_filter_uses_prediction_sector_not_reference_row(self):
        # AEIS reference row maps to Industrials; its calls are stamped Technology.
        ind = self._board(sector="Industrials")
        self.assertEqual(ind[0]["scored_count"], 2)  # GE only ('Other' -> ts fallback)
        util = self._board(sector="Utilities")
        self.assertEqual((util[0]["scored_count"], util[0]["misses"]), (3, 3))

    def test_unfiltered_board_counts_everything(self):
        r = self._board()[0]
        self.assertEqual(r["scored_count"], 10)
        self.assertEqual((r["hits"], r["nears"], r["misses"], r["pending_count"]), (4, 1, 5, 1))

    def test_chips_match_filter(self):
        r = self._board()[0]
        chips = {c["sector"]: c["count"] for c in r["sector_strengths"]}
        self.assertEqual(chips, {"Technology": 5, "Utilities": 3})  # Industrials has 2 < 3 floor

    def test_sectors_tab(self):
        from routers.leaderboard import get_sectors

        fn = getattr(get_sectors, "__wrapped__", get_sectors)
        db = self.Session()
        try:
            with patch("feature_flags.get_theme_sector_min_scored", return_value=1), \
                 patch("feature_flags.get_theme_sector_shrinkage_c", return_value=20):
                out = {s["sector"]: s for s in fn(request=None, db=db)}
        finally:
            db.close()
        self.assertEqual(out["Technology"]["evaluated"], 5)
        # Utilities (3) and Industrials (2) are under the 5-call gate.
        self.assertNotIn("Utilities", out)
        self.assertNotIn("Industrials", out)
        self.assertEqual(out["Technology"]["top_forecasters"][0]["count"], 5)

    def test_profile_sectors_match(self):
        from routers.forecasters import get_forecaster_sectors

        fn = getattr(get_forecaster_sectors, "__wrapped__", get_forecaster_sectors)
        db = self.Session()
        try:
            out = fn(request=None, forecaster_id=1, db=db)
        finally:
            db.close()
        by = {s["sector"]: s for s in out["sector_strengths"]}
        self.assertEqual(by["Technology"]["scored"], 5)
        self.assertEqual(by["Technology"]["count"], 6)  # incl. the pending AEIS call
        self.assertEqual(by["Utilities"]["scored"], 3)
        self.assertEqual(by["Industrials"]["scored"], 2)


if __name__ == "__main__":
    unittest.main()
