"""Coin calls never enter prediction_alpha_13w (the board's 13-week measure).

price_bars has no coin prices: under BTC it holds Grayscale's Bitcoin Mini
Trust (from 2024-07-31), under SOL the stock Emeren, and so on. Until 2026-12
only rows with sector 'Crypto' were skipped, so a coin call stored without
that sector was measured on the stock-exchange instrument.

The SQL test runs against a real PostgreSQL when TEST_PG_URL is set (an empty
scratch database; tables are created and dropped here) and is skipped
otherwise.
"""
import os
from datetime import date, timedelta

import pytest

from jobs import refresh_alpha_13w as ra


def test_coin_rule_lists_come_from_the_evaluator_lists():
    from crypto_prices import COLLISION_SYMBOLS, CRYPTO_TICKERS, EQUITY_ANALYST_SOURCES
    p = ra.coin_params()
    assert set(p["coins"]) == set(CRYPTO_TICKERS) and "BTC" in p["coins"]
    assert set(p["collisions"]) == set(COLLISION_SYMBOLS)
    assert set(p["equity_sources"]) == set(EQUITY_ANALYST_SOURCES)
    assert ":coins" in ra._FILL_SQL and ":collisions" in ra._FILL_SQL and ":equity_sources" in ra._FILL_SQL


PG = os.environ.get("TEST_PG_URL")


@pytest.mark.skipif(not PG, reason="needs TEST_PG_URL (scratch PostgreSQL)")
def test_fill_skips_coin_calls_without_crypto_sector():
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    eng = create_engine(PG)
    with eng.begin() as c:
        for t in ("prediction_alpha_13w", "predictions", "price_bars"):
            c.execute(text(f"DROP TABLE IF EXISTS {t}"))
        c.execute(text("""CREATE TABLE predictions (id INT PRIMARY KEY, forecaster_id INT, ticker TEXT,
            direction TEXT, prediction_date TIMESTAMP, sector TEXT, verified_by TEXT)"""))
        c.execute(text("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC, PRIMARY KEY (ticker, bar_date))"))
        c.execute(text(f"""CREATE TABLE {ra.ALPHA_TABLE} (prediction_id INT PRIMARY KEY, forecaster_id INT,
            alpha_13w NUMERIC, stock_return NUMERIC, spy_return NUMERIC, entry_date DATE, window_close DATE)"""))
        d0 = date(2025, 1, 2)
        for i in range(140):
            d = d0 + timedelta(days=i)
            for tk, px in (("SPY", 500 + i), ("BTC", 40 + i * 0.1), ("LTC", 60), ("AAPL", 200 + i), ("SOL", 2)):
                c.execute(text("INSERT INTO price_bars VALUES (:t, :d, :p)"), {"t": tk, "d": d, "p": px})
        rows = [
            (1, "AAPL", None, "benzinga_web"),     # a stock: in
            (2, "BTC", None, "youtube_haiku"),     # coin, sector missing: OUT (was in)
            (3, "BTC", "Crypto", "x_scraper"),     # coin with sector: out (as before)
            (4, "LTC", "Real Estate", "fmp_grades"),  # LTC Properties from an analyst feed: in
            (5, "SOL", None, "x_scraper"),         # Solana call priced as Emeren: OUT
        ]
        for pid, tk, sec, vb in rows:
            c.execute(text("INSERT INTO predictions VALUES (:i, 9, :t, 'bullish', :d, :s, :v)"),
                      {"i": pid, "t": tk, "d": d0, "s": sec, "v": vb})
    db = sessionmaker(bind=eng)()
    try:
        ra.refresh_alpha_13w(db, full=True, today=date(2025, 6, 1))
        got = {r[0] for r in db.execute(text(f"SELECT prediction_id FROM {ra.ALPHA_TABLE}"))}
    finally:
        db.close()
    assert got == {1, 4}
