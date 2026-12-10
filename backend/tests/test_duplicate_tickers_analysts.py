"""One spelling per stock, one profile per analyst.

BRK.B and BRK-B were stored as two stocks, and "Ken Goldman" / "Kenneth
Goldman" as two analysts. These tests pin the rules that stop new
duplicates. The forecaster lookup runs against a real Postgres when
TEST_PG_URL is set; otherwise that part is skipped.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.ticker import canonical_ticker
from services.forecaster_names import person_key


class TestCanonicalTicker(unittest.TestCase):
    def test_share_class_separators_become_a_dot(self):
        for raw in ("BRK-B", "brk.b", "$BRK/B", "BRK B", "BRK_B", " brk-b "):
            self.assertEqual(canonical_ticker(raw), "BRK.B", raw)
        self.assertEqual(canonical_ticker("BF-B"), "BF.B")
        self.assertEqual(canonical_ticker("RDS-A"), "RDS.A")
        self.assertEqual(canonical_ticker("LGF-B"), "LGF.B")

    def test_no_separator_aliases(self):
        self.assertEqual(canonical_ticker("BRKB"), "BRK.B")
        self.assertEqual(canonical_ticker("rdsa"), "RDS.A")
        # Real tickers that only look similar stay as they are.
        self.assertEqual(canonical_ticker("BURL"), "BURL")
        self.assertEqual(canonical_ticker("HUBB"), "HUBB")

    def test_trailing_dot_is_dropped(self):
        self.assertEqual(canonical_ticker("MNMD."), "MNMD")

    def test_other_symbols_are_only_upper_cased(self):
        self.assertEqual(canonical_ticker("nvda"), "NVDA")
        self.assertEqual(canonical_ticker("$aapl"), "AAPL")
        # Crypto pairs, exchange suffixes and warrants keep their tails.
        self.assertEqual(canonical_ticker("BTC-USD"), "BTC-USD")
        self.assertEqual(canonical_ticker("SHOP.TO"), "SHOP.TO")
        self.assertEqual(canonical_ticker("ABC-WS"), "ABC-WS")
        self.assertEqual(canonical_ticker("BRK.B"), "BRK.B")

    def test_empty(self):
        self.assertEqual(canonical_ticker(""), "")
        self.assertEqual(canonical_ticker(None), "")

    def test_prediction_model_stores_the_canonical_form(self):
        from models import Prediction
        p = Prediction(ticker="brk-b")
        self.assertEqual(p.ticker, "BRK.B")
        p.ticker = "$nvda"
        self.assertEqual(p.ticker, "NVDA")

    def test_validator_accepts_dash_form(self):
        from jobs.prediction_validator import validate_prediction
        ok, why = validate_prediction(
            ticker="BRK-B", direction="bullish",
            source_url="https://www.benzinga.com/stock/brk.b/ratings",
            archive_url="https://www.benzinga.com/stock/brk.b/ratings",
            context="x", forecaster_id=1,
        )
        self.assertNotEqual(why, "Invalid ticker")


class TestPersonKey(unittest.TestCase):
    def test_same_person_spellings_share_a_key(self):
        same = [
            ("Ken Goldman", "Kenneth Goldman"),
            ("Mike Mayo", "Michael Mayo"),
            ("John A. Smith", "John Smith"),
            ("Tom O'Malley", "Thomas OMalley"),
            ("José Pérez", "Jose Perez"),
            ("Dan Ives, CFA", "Daniel Ives"),
            ("Steve Milunovich", "Stephen Milunovich"),
            ("Bob Smith Jr.", "Robert Smith"),
            ("Ric Prentiss", "Richard Prentiss"),
            ("Betsy Graseck", "Elizabeth Lynn Graseck"),
            ("Cai von Rumohr", "Cai Rumohr"),
            ("Heiko F. Ihle", "Heiko Ihle"),
        ]
        for a, b in same:
            self.assertIsNotNone(person_key(a), a)
            self.assertEqual(person_key(a), person_key(b), (a, b))

    def test_different_people_differ(self):
        diff = [
            ("Ken Goldman", "Scott Goldman"),
            ("John Smith", "Jonathan Smith"),
            ("Chris Evans", "Christine Evans"),
        ]
        for a, b in diff:
            self.assertNotEqual(person_key(a), person_key(b), (a, b))

    def test_firms_and_initials_have_no_key(self):
        for name in ("Goldman Sachs", "Morgan Stanley", "Loop Capital", "B. Riley",
                     "K. Goldman", "Jefferies", "Raymond James & Co", "Wells Fargo",
                     "The Patient Investor", "Summit Research Partners", "C J Muse"):
            self.assertIsNone(person_key(name), name)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestFindForecasterOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS forecasters CASCADE"))
        from models import Forecaster
        Forecaster.__table__.create(self.engine)
        with self.engine.begin() as c:
            c.execute(text(
                "INSERT INTO forecasters (name, handle, platform) VALUES "
                "('Ken Goldman', 'KenGoldman', 'institutional'), "
                "('Goldman Sachs', 'GoldmanSachs', 'institutional'), "
                "('Mike Smith', 'MikeSmith', 'institutional'), "
                "('Michael Smith', 'MichaelSmith', 'institutional'), "
                "('Dave Jones', 'DaveJones', 'youtube')"
            ))
        self.Session = sessionmaker(bind=self.engine)

    def tearDown(self):
        from sqlalchemy import text
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS forecasters CASCADE"))

    def _find(self, name):
        from jobs.news_scraper import find_forecaster
        db = self.Session()
        try:
            f = find_forecaster(name, db)
            return (f.id, f.name) if f else None, db
        finally:
            pass

    def test_name_variant_reuses_existing_analyst(self):
        (fid, name), db = self._find("Kenneth Goldman")
        self.assertEqual(name, "Ken Goldman")
        db.rollback(); db.close()

    def test_ambiguous_match_does_not_guess(self):
        # Two existing profiles share the key: create a new one rather than pick.
        (fid, name), db = self._find("Mikey Smith")
        self.assertEqual(name, "Mikey Smith")
        db.rollback(); db.close()

    def test_other_platforms_are_not_merged(self):
        (fid, name), db = self._find("David Jones")
        self.assertEqual(name, "David Jones")
        db.rollback(); db.close()

    def test_firm_is_unaffected(self):
        (fid, name), db = self._find("Goldman Sachs")
        self.assertEqual(name, "Goldman Sachs")
        db.rollback(); db.close()


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestCanonicalTickerSqlTwin(unittest.TestCase):
    def test_sql_matches_python(self):
        from sqlalchemy import create_engine, text
        from utils.ticker import canonical_ticker_sql
        values = ["BRK/B", "brk-b", "$BRK B", "MNMD.", "BTC-USD", "SHOP.TO",
                  "AAPL", "LGF-B", " nvda ", "ABC-WS", "BRK.B", "BRKB", "rdsa"]
        eng = create_engine(os.environ["TEST_PG_URL"])
        with eng.connect() as c:
            rows = c.execute(text(
                f"SELECT v, {canonical_ticker_sql('v')} FROM unnest(CAST(:vals AS text[])) v"
            ), {"vals": values}).fetchall()
        for raw, sql_out in rows:
            self.assertEqual(sql_out, canonical_ticker(raw), raw)
