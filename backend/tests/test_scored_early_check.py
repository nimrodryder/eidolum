"""Daily check: calls scored before their exit-day close was in price_bars."""
from datetime import date, datetime

from services.price_bars_check import find_scored_early


def test_flags_score_taken_before_close_only():
    rows = [
        (1, "AAPL", datetime(2026, 12, 16), datetime(2026, 12, 16, 20, 15)),   # the old early score
        (2, "AAPL", datetime(2026, 12, 16), datetime(2026, 12, 17, 4, 30)),    # after the bar landed
        (3, "MSFT", date(2026, 12, 19), datetime(2026, 12, 19, 0, 18)),        # Sat -> Fri close not stored yet
        (4, "MSFT", date(2026, 12, 19), datetime(2026, 12, 21, 23, 0)),        # Sat -> Fri close stored: fine
        (5, "X", None, datetime(2026, 12, 22, 5, 0)),
        # 27 Dec false alarm: holiday / Saturday exit, the 24 Dec close was in
        (6, "LEXX", date(2026, 12, 26), datetime(2026, 12, 26, 0, 21)),
        (7, "AAA", date(2026, 12, 25), datetime(2026, 12, 26, 0, 21)),
        # the real early weekend case of read2 (XEL 151548)
        (8, "XEL", date(2026, 12, 12), datetime(2026, 12, 12, 0, 28)),
    ]
    assert [r[0] for r in find_scored_early(rows)] == [1, 3, 8]


def test_bar_day_matches_the_scorer():
    from services.price_bars_check import scored_bar_day
    assert scored_bar_day(date(2026, 12, 12)) == date(2026, 12, 11)    # Sat -> Fri
    assert scored_bar_day(date(2026, 12, 13)) == date(2026, 12, 14)    # Sun -> Mon
    assert scored_bar_day(date(2026, 12, 25)) == date(2026, 12, 24)    # holiday Fri -> Thu
    assert scored_bar_day(date(2026, 12, 26)) == date(2026, 12, 24)    # Sat, tie Thu/Mon -> Thu
    assert scored_bar_day(date(2026, 12, 23)) == date(2026, 12, 23)


def test_bar_day_agrees_with_closest_price():
    from datetime import timedelta
    from jobs.historical_evaluator import _closest_price
    from services.price_bars_check import is_trading_day, scored_bar_day
    d0 = date(2026, 11, 1)
    prices = {}
    for k in range(70):
        d = d0 + timedelta(days=k)
        if is_trading_day(d):
            prices[str(d)] = float(k)          # value = day number, oldest first
    for k in range(5, 60):
        d = d0 + timedelta(days=k)
        assert _closest_price(prices, d) == float((scored_bar_day(d) - d0).days), d


import os
import unittest

_DSN = os.environ.get("TEST_PG_DSN")


@unittest.skipUnless(_DSN, "needs TEST_PG_DSN")
class TestStillEarlyLine(unittest.TestCase):
    """27 Dec 2026: 18 calls scored early on 26 Dec 00:21Z showed on the 27 Dec
    02:40 line; the 48 h line would read 0 on 28 Dec while they stay wrong.
    The 30-day line keeps them until they are scored again after the close."""

    def setUp(self):
        import psycopg2
        c = psycopg2.connect(_DSN)
        c.autocommit = True
        cur = c.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname='tdb_se'")
        if not cur.fetchone():
            cur.execute("CREATE DATABASE tdb_se")
        c.close()
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        self.engine = create_engine("postgresql+psycopg2://postgres:pg@localhost/tdb_se")
        with self.engine.begin() as cx:
            cx.exec_driver_sql("DROP TABLE IF EXISTS predictions")
            cx.exec_driver_sql("""CREATE TABLE predictions (id BIGINT PRIMARY KEY, ticker TEXT, outcome TEXT,
                evaluation_date TIMESTAMP, evaluated_at TIMESTAMP, prediction_category TEXT)""")
            cx.exec_driver_sql("""INSERT INTO predictions VALUES
                (1, 'LEXX', 'miss', '2026-12-24', '2026-12-25 03:00', NULL),   -- early, never re-scored
                (7, 'LEXX', 'miss', '2026-12-26', '2026-12-26 00:21', NULL),   -- Sat exit, 24 Dec close in: fine
                (8, 'XEL', 'hit', '2026-12-12', '2026-12-12 00:28', NULL),     -- Sat exit, Fri close not stored
                (2, 'AAA', 'hit', '2026-12-24', '2026-12-26 05:00', NULL),     -- after the close: fine
                (3, 'BBB', 'hit', '2026-12-25', '2026-12-29 05:00', NULL),     -- re-scored after the close
                (4, 'CCC', 'hit', '2026-12-01', '2026-12-01 20:00', NULL),     -- early, 27 days before
                (5, 'DDD', 'pending', '2026-12-25', '2026-12-26 00:21', NULL), -- not scored
                (6, 'EEE', 'miss', '2026-10-01', '2026-10-01 20:00', NULL)     -- early, outside 30 days""")
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_48h_line_forgets_and_30_day_line_keeps(self):
        from services.price_bars_check import STILL_EARLY_HOURS, check_scored_early
        night_27 = datetime(2026, 12, 27, 2, 40)
        night_28 = datetime(2026, 12, 28, 2, 40)
        self.assertEqual(check_scored_early(self.db, night_27)["count"], 1)
        self.assertEqual(check_scored_early(self.db, night_28)["count"], 0)   # the blind spot
        still = check_scored_early(self.db, night_28, hours=STILL_EARLY_HOURS)
        self.assertEqual(still["count"], 3)
        self.assertFalse(still["ok"])
        self.assertEqual(sorted(r.split()[0] for r in still["rows"]), ["1", "4", "8"])


def test_holiday_rules_match_the_hand_list_and_know_past_years():
    from services.price_bars_check import NYSE_HOLIDAYS, is_trading_day, nyse_holidays
    for y in (2026, 2027):
        assert nyse_holidays(y) == {d for d in NYSE_HOLIDAYS if d.year == y}, y
    for d in (date(2024, 1, 15), date(2023, 12, 25), date(2021, 12, 24), date(2018, 12, 5),
              date(2012, 10, 29), date(2022, 6, 20), date(2025, 1, 9), date(2019, 4, 19)):
        assert not is_trading_day(d), d
    assert is_trading_day(date(2021, 12, 31))        # Saturday New Year 2022 is not moved
    assert is_trading_day(date(2021, 6, 18))         # no Juneteenth before 2022


def test_bar_day_on_an_old_holiday():
    from services.price_bars_check import scored_bar_day
    assert scored_bar_day(date(2024, 1, 15)) == date(2024, 1, 16)    # MLK Mon -> Tue (CPB 785496)
    assert scored_bar_day(date(2023, 12, 30)) == date(2023, 12, 29)  # Sat -> Fri (TSLA 785514)


def test_every_year_with_calls_has_a_holiday_list():
    # Fails when the year turns past the hand-kept list: add next year's dates.
    from services.price_bars_check import NYSE_HOLIDAYS, nyse_holidays
    covered = {d.year for d in NYSE_HOLIDAYS} | {y for y in range(1990, 2026) if len(nyse_holidays(y)) >= 7}
    assert set(range(1990, date.today().year + 1)) <= covered
