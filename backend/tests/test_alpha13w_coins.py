"""Coin calls never enter prediction_alpha_13w (the board's 13-week measure).

price_bars has no coin prices: under BTC it holds Grayscale's Bitcoin Mini
Trust (from 2024-07-31), under SOL the stock Emeren, and so on. Until 2026-12
only rows with sector 'Crypto' were skipped, so a coin call stored without
that sector was measured on the stock-exchange instrument.

The SQL test runs against a real PostgreSQL when TEST_PG_URL is set (an empty
scratch database; tables are created and dropped here) and is skipped
otherwise.
"""
import json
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


@pytest.mark.skipif(not PG, reason="needs TEST_PG_URL (scratch PostgreSQL)")
def test_investor_picks_skip_coin_calls_without_crypto_sector():
    """The picks job reads calls and then prices tickers from price_bars, so a
    BTC call without the Crypto sector would make 'BTC' a candidate priced as
    the Grayscale fund. Same rule as the 13-week fill."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from jobs import investor_picks_job as ip
    eng = create_engine(PG)
    with eng.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS predictions"))
        c.execute(text("""CREATE TABLE predictions (id INT PRIMARY KEY, forecaster_id INT, ticker TEXT,
            direction TEXT, prediction_date TIMESTAMP, sector TEXT, verified_by TEXT, window_days INT,
            target_price NUMERIC, prediction_category TEXT, source_type TEXT, source_timestamp_seconds INT,
            conviction_level TEXT, is_reported_speech BOOL, is_ambiguous_symbol BOOL, is_weak_basket_call BOOL,
            is_holding_disclosure BOOL, is_no_claim BOOL, is_no_gradeable_claim BOOL)"""))
        d0 = date(2025, 1, 2)
        for pid, tk, sec, vb in ((1, "AAPL", None, "benzinga_web"), (2, "BTC", None, "x_scraper"),
                                 (3, "BTC", "Crypto", "x_scraper"), (4, "LTC", "Real Estate", "fmp_grades"),
                                 (5, "SOL", None, "x_scraper")):
            c.execute(text("""INSERT INTO predictions (id, forecaster_id, ticker, direction, prediction_date,
                sector, verified_by, source_type) VALUES (:i, 9, :t, 'bullish', :d, :s, :v, 'x')"""),
                      {"i": pid, "t": tk, "d": d0, "s": sec, "v": vb})
    db = sessionmaker(bind=eng)()
    try:
        calls, _ = ip.load_calls(db, date(2025, 1, 10))
    finally:
        db.close()
    assert {c["prediction_id"] for c in calls} == {1, 4}


@pytest.mark.skipif(not PG, reason="needs TEST_PG_URL (scratch PostgreSQL)")
def test_coin_readonly_checks_run_and_write_nothing():
    """The PC runner: every query runs on a read-only session and is rolled back."""
    import importlib.util
    import psycopg2
    from sqlalchemy import create_engine, text
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "scripts", "coin_series_readonly_checks.py")
    spec = importlib.util.spec_from_file_location("coin_ro", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    eng = create_engine(PG)
    with eng.begin() as c:
        for t in ("prediction_alpha_13w", "predictions", "price_bars"):
            c.execute(text(f"DROP TABLE IF EXISTS {t}"))
        c.execute(text("""CREATE TABLE predictions (id INT PRIMARY KEY, forecaster_id INT, ticker TEXT,
            direction TEXT, prediction_date TIMESTAMP, sector TEXT, verified_by TEXT, source_type TEXT,
            outcome TEXT, entry_price NUMERIC, target_price NUMERIC, actual_return NUMERIC)"""))
        c.execute(text("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC, PRIMARY KEY (ticker, bar_date))"))
        c.execute(text("""CREATE TABLE prediction_alpha_13w (prediction_id INT PRIMARY KEY, forecaster_id INT,
            alpha_13w NUMERIC, stock_return NUMERIC, spy_return NUMERIC, entry_date DATE, window_close DATE)"""))
        c.execute(text("INSERT INTO price_bars VALUES ('BTC', '2025-01-02', 40)"))
        c.execute(text("""INSERT INTO predictions VALUES
            (630005, 9, 'BTC', 'bullish', '2025-01-02', NULL, 'youtube_haiku', 'youtube', 'hit', 95000, 120000, 10),
            (2, 9, 'BTC', 'bullish', '2025-01-02', NULL, 'x_scraper', 'x', 'miss', 41, 50, -3)"""))
        c.execute(text("INSERT INTO prediction_alpha_13w VALUES (2, 9, -5, -3, 2, '2025-01-02', '2025-04-03')"))
    url = eng.url.render_as_string(hide_password=False).replace("postgresql+psycopg2", "postgresql")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True, autocommit=False)
    try:
        res = mod.run(conn)
        with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
            conn.cursor().execute("DELETE FROM predictions")
    finally:
        conn.close()
    q1 = {(r["tk"], r["src"]): r for r in res["q1_coin_calls_by_symbol_sector_source"]["rows"]}
    assert q1[("BTC", "x")]["entry_on_stock_scale"] == 1 and q1[("BTC", "youtube")]["entry_on_stock_scale"] == 0
    assert res["q2_coin_rows_in_alpha_13w"]["rows"][0]["rows"] == 1
    assert [r["id"] for r in res["q3_named_calls"]["rows"]] == [630005]


@pytest.mark.skipif(not PG, reason="needs TEST_PG_URL (scratch PostgreSQL)")
def test_cleanup_moves_rows_to_side_table_and_undo_moves_them_back(tmp_path, monkeypatch):
    """No outright delete: apply moves the coin rows into
    prediction_alpha_13w_excluded with reason + plan sha; undo restores the
    table exactly; a wrong sha or a missing side table writes nothing."""
    import importlib.util
    from sqlalchemy import create_engine, text
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "scripts", "alpha13w_coin_cleanup.py")
    spec = importlib.util.spec_from_file_location("coin_clean", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    eng = create_engine(PG)
    mig = open(os.path.join(os.path.dirname(path), "..", "migrations", "0031_alpha_13w_excluded.sql")).read()
    with eng.begin() as c:
        for t in ("prediction_alpha_13w_excluded", "prediction_alpha_13w", "predictions"):
            c.execute(text(f"DROP TABLE IF EXISTS {t}"))
        c.execute(text("""CREATE TABLE predictions (id INT PRIMARY KEY, forecaster_id INT, ticker TEXT,
            direction TEXT, sector TEXT, verified_by TEXT, source_type TEXT, entry_price NUMERIC)"""))
        c.execute(text("""CREATE TABLE prediction_alpha_13w (prediction_id INT PRIMARY KEY, forecaster_id INT,
            alpha_13w NUMERIC, stock_return NUMERIC, spy_return NUMERIC, entry_date DATE, window_close DATE)"""))
        c.execute(text("""INSERT INTO predictions VALUES
            (1, 9, 'AAPL', 'bullish', NULL, 'benzinga_web', 'benzinga', 190),
            (2, 9, 'BTC', 'bullish', NULL, 'youtube_haiku', 'youtube', 41),
            (3, 9, 'LTC', 'bullish', 'Real Estate', 'fmp_grades', 'fmp', 30)"""))
        c.execute(text("""INSERT INTO prediction_alpha_13w VALUES
            (1, 9, 2.50, 7.10, 4.60, '2025-01-02', '2025-04-03'),
            (2, 9, -12.30, -7.70, 4.60, '2025-01-02', '2025-04-03'),
            (3, 9, 1.00, 5.60, 4.60, '2025-01-02', '2025-04-03')"""))
    url = eng.url.render_as_string(hide_password=False).replace("postgresql+psycopg2", "postgresql")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("DATABASE_PUBLIC_URL", raising=False)

    def snap():
        with eng.connect() as c:
            return [tuple(r) for r in c.execute(text("SELECT * FROM prediction_alpha_13w ORDER BY 1"))]
    before = snap()
    out = str(tmp_path / "run1")
    mod.dry_run(out)
    sha = json.load(open(os.path.join(out, "summary.json")))["plan_sha256"]
    with pytest.raises(SystemExit):
        mod.apply(out, "0" * 64)                      # wrong sha
    with pytest.raises(SystemExit):
        mod.apply(out, sha)                           # side table missing
    assert snap() == before
    with eng.begin() as c:
        c.execute(text(mig))
    mod.apply(out, sha)
    assert [r[0] for r in snap()] == [1, 3]
    with eng.connect() as c:
        side = c.execute(text("SELECT prediction_id, alpha_13w, reason, plan_sha256 "
                              "FROM prediction_alpha_13w_excluded")).fetchall()
    assert [(r[0], str(r[1]), r[3]) for r in side] == [(2, "-12.30", sha)] and side[0][2].startswith("coin")
    backup = [f for f in os.listdir(out) if f.startswith("backup_")][0]
    mod.undo(os.path.join(out, backup), True)
    assert snap() == before
    with eng.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM prediction_alpha_13w_excluded")).scalar() == 0
