"""A bar moved aside must not leave a call's entry or exit day empty.

27 Dec 2026: SITM's wrong 'live' bar of 2026-11-20 was moved aside on 26 Dec
and nothing replaced it; call 149729 (ends Sat 11-21) then showed +51.23%
from the 11-19 close instead of +34.86% from 11-20.

    cd backend && python -m unittest tests.test_price_bars_holes -v
"""
import os
import re
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from services import price_bars_holes as ph  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRI, SAT, MON = date(2026, 11, 20), date(2026, 11, 21), date(2026, 11, 23)


class TouchTest(unittest.TestCase):
    def test_saturday_exit_next_to_an_empty_friday(self):
        got = ph.calls_touching([(149729, "SITM", date(2025, 11, 21), SAT)], {"SITM": {FRI}})
        self.assertEqual(got, [(149729, "SITM", "exit", SAT, FRI)])

    def test_exit_on_the_hole_itself(self):
        got = ph.calls_touching([(1, "AAA", date(2026, 1, 5), FRI)], {"AAA": {FRI}})
        self.assertEqual([g[2] for g in got], ["exit"])

    def test_entry_counts_too(self):
        got = ph.calls_touching([(1, "AAA", FRI, date(2027, 1, 5))], {"AAA": {FRI}})
        self.assertEqual([g[2] for g in got], ["entry"])

    def test_a_trading_day_with_a_bar_in_between_shields_the_call(self):
        # hole on Monday 11-16, call exits Wednesday 11-18: Tuesday has a bar
        got = ph.calls_touching([(1, "AAA", date(2026, 1, 5), date(2026, 11, 18))], {"AAA": {date(2026, 11, 16)}})
        self.assertEqual(got, [])

    def test_more_than_three_days_away_is_not_touched(self):
        got = ph.calls_touching([(1, "AAA", date(2026, 1, 5), date(2026, 11, 26) + (date(2026, 11, 28) - date(2026, 11, 26)))],
                                {"AAA": {FRI}})
        self.assertEqual(got, [])

    def test_other_ticker_is_not_touched(self):
        self.assertEqual(ph.calls_touching([(1, "BBB", FRI, SAT)], {"AAA": {FRI}}), [])

    def test_weekend_and_holiday_rows_are_not_holes(self):
        got = ph.holes_from_rows([("AAA", SAT), ("AAA", date(2026, 11, 26)), ("AAA", FRI)])
        self.assertEqual(got, {"AAA": {FRI}})


# Scripts that move bars aside must check for holes in the same transaction.
EXEMPT: dict = {}


class EveryMoverChecksTest(unittest.TestCase):
    def test_every_script_that_moves_bars_aside_calls_refuse_holes(self):
        pat = re.compile(r"INSERT\s+INTO\s+price_bars_excluded", re.I)
        missing = []
        for sub in ("scripts", "jobs", "services", "routers"):
            for dirpath, _, files in os.walk(os.path.join(BACKEND, sub)):
                for f in files:
                    if not f.endswith(".py"):
                        continue
                    path = os.path.join(dirpath, f)
                    rel = os.path.relpath(path, BACKEND).replace(os.sep, "/")
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        src = fh.read()
                    if pat.search(src) and rel not in EXEMPT and "refuse_holes" not in src:
                        missing.append(rel)
        self.assertEqual(missing, [], "these move bars aside without services.price_bars_holes.refuse_holes")


@unittest.skipUnless(os.environ.get("TEST_PG_DSN"), "TEST_PG_DSN not set")
class PostgresTest(unittest.TestCase):
    """find_holes / refuse_holes on real tables (psycopg2 cursor path)."""

    def setUp(self):
        import psycopg2
        self.con = psycopg2.connect(os.environ["TEST_PG_DSN"])
        self.cur = self.con.cursor()
        self.cur.execute("""
            CREATE TEMP TABLE price_bars (ticker text, bar_date date, close numeric, PRIMARY KEY (ticker, bar_date));
            CREATE TEMP TABLE price_bars_excluded (ticker text, bar_date date, close numeric, source text, reason text);
            CREATE TEMP TABLE predictions (id int, ticker text, prediction_date timestamp, evaluation_date timestamp,
                                           window_days int, outcome text);
            INSERT INTO price_bars VALUES ('SITM', '2026-11-19', 405.10), ('SITM', '2026-11-23', 438.82);
            INSERT INTO price_bars_excluded VALUES ('SITM', '2026-11-20', 405.10, 'live', 'bad bar'),
                                                   ('SITM', '2026-11-21', 1, 'massive', 'weekend'),
                                                   ('AAA', '2026-11-20', 9, 'live', 'bad bar');
            INSERT INTO price_bars VALUES ('AAA', '2026-11-20', 10);
            INSERT INTO predictions VALUES (149729, 'SITM', '2025-11-21', '2026-11-21', 365, 'hit'),
                                           (2, 'SITM', '2026-01-05', '2026-06-01', 90, 'miss'),
                                           (3, 'AAA', '2025-11-20', '2026-11-20', 365, 'hit');
        """)
        self._vis = ph._calls_on
        ph._calls_on = lambda conn, t, visible_only=True: self._vis(conn, t, visible_only=False)

    def tearDown(self):
        ph._calls_on = self._vis
        self.con.rollback()
        self.con.close()

    def test_find_holes_skips_weekends_and_replaced_bars(self):
        self.assertEqual(ph.find_holes(self.cur), {"SITM": {FRI}})

    def test_refuse_stops_on_the_sitm_shape(self):
        with self.assertRaises(SystemExit) as cm:
            ph.refuse_holes(self.cur, [("SITM", FRI)])
        self.assertIn("149729", str(cm.exception))

    def test_refuse_passes_when_the_call_is_listed_or_the_bar_is_back(self):
        self.assertEqual(len(ph.refuse_holes(self.cur, [("SITM", FRI)], allowed_ids=[149729])), 1)
        self.cur.execute("INSERT INTO price_bars VALUES ('SITM', '2026-11-20', 361.24)")
        self.assertEqual(ph.refuse_holes(self.cur, [("SITM", FRI)]), [])

    def test_daily_line(self):
        got = ph.check_holes(self.cur)
        self.assertFalse(got["ok"])
        self.assertEqual((got["count"], got["holes"]), (1, 1))
