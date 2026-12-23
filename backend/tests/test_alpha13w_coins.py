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


MIGRATIONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")


def _alpha_table(c):
    """prediction_alpha_13w exactly as production has it (migration 0026: REAL columns)."""
    c.exec_driver_sql(open(os.path.join(MIGRATIONS, "0026_prediction_alpha_13w.sql")).read())


def test_coin_rule_lists_come_from_the_evaluator_lists():
    from crypto_prices import COLLISION_SYMBOLS, CRYPTO_TICKERS, EQUITY_SOURCES
    p = ra.coin_params()
    assert set(p["coins"]) == set(CRYPTO_TICKERS) and "BTC" in p["coins"]
    assert set(p["collisions"]) == set(COLLISION_SYMBOLS)
    assert set(p["equity_sources"]) == set(EQUITY_SOURCES)
    assert {"insider_filing", "congress_filing"} <= set(p["equity_sources"])
    assert ":coins" in ra._FILL_SQL and ":collisions" in ra._FILL_SQL and ":equity_sources" in ra._FILL_SQL


@pytest.mark.parametrize("sym", ["SOL", "ATOM", "LTC", "TRX", "SAND"])
@pytest.mark.parametrize("src", ["insider_filing", "congress_filing"])
def test_stock_trade_filings_on_collision_symbols_are_the_stock(sym, src):
    """An insider or congress trade on SOL is an Emeren share, not Solana
    (2026-12-23: 99 scored such rows, all with a stock-scale entry price)."""
    from crypto_prices import equity_route_for_row, is_crypto_for_source
    assert not is_crypto_for_source(sym, src)
    assert equity_route_for_row(sym, src, date(2025, 1, 2))
    assert is_crypto_for_source(sym, "x_scraper") and not equity_route_for_row(sym, "x_scraper", date(2025, 1, 2))


def test_filings_do_not_change_pure_coins():
    """BTC/ETH/LINK have no stock of their own in the collision list; a filing
    there stays a coin row (open decision, see PR text)."""
    from crypto_prices import is_crypto_for_source
    for sym in ("BTC", "ETH", "LINK"):
        assert is_crypto_for_source(sym, "insider_filing")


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
        _alpha_table(c)
        d0 = date(2025, 1, 2)
        for i in range(140):
            d = d0 + timedelta(days=i)
            for tk, px in (("SPY", 500 + i), ("BTC", 40 + i * 0.1), ("LTC", 60), ("AAPL", 200 + i), ("SOL", 2),
                           ("ATOM", 5 + i * 0.01)):
                c.execute(text("INSERT INTO price_bars VALUES (:t, :d, :p)"), {"t": tk, "d": d, "p": px})
        rows = [
            (1, "AAPL", None, "benzinga_web"),     # a stock: in
            (2, "BTC", None, "youtube_haiku"),     # coin, sector missing: OUT (was in)
            (3, "BTC", "Crypto", "x_scraper"),     # coin with sector: out (as before)
            (4, "LTC", "Real Estate", "fmp_grades"),  # LTC Properties from an analyst feed: in
            (5, "SOL", None, "x_scraper"),         # Solana call priced as Emeren: OUT
            (6, "SOL", None, "insider_filing"),    # Emeren insider trade: the stock, in
            (7, "ATOM", None, "congress_filing"),  # Atomera congress trade: the stock, in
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
    assert got == {1, 4, 6, 7}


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
                                 (5, "SOL", None, "x_scraper"), (6, "SOL", None, "insider_filing")):
            c.execute(text("""INSERT INTO predictions (id, forecaster_id, ticker, direction, prediction_date,
                sector, verified_by, source_type) VALUES (:i, 9, :t, 'bullish', :d, :s, :v, 'x')"""),
                      {"i": pid, "t": tk, "d": d0, "s": sec, "v": vb})
    db = sessionmaker(bind=eng)()
    try:
        calls, _ = ip.load_calls(db, date(2025, 1, 10))
    finally:
        db.close()
    assert {c["prediction_id"] for c in calls} == {1, 4, 6}


def _load_script(name):
    import importlib.util
    path = os.path.join(os.path.dirname(MIGRATIONS), "scripts", name)
    spec = importlib.util.spec_from_file_location(name[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _runner_tables(eng):
    from sqlalchemy import text
    with eng.begin() as c:
        for t in ("prediction_alpha_13w", "predictions", "price_bars"):
            c.execute(text(f"DROP TABLE IF EXISTS {t}"))
        c.execute(text("""CREATE TABLE predictions (id INT PRIMARY KEY, forecaster_id INT, ticker TEXT,
            direction TEXT, prediction_date TIMESTAMP, sector TEXT, verified_by TEXT, source_type TEXT,
            outcome TEXT, entry_price NUMERIC, target_price NUMERIC, actual_return NUMERIC)"""))
        c.execute(text("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close NUMERIC, PRIMARY KEY (ticker, bar_date))"))
        _alpha_table(c)
        c.execute(text("INSERT INTO price_bars VALUES ('BTC', '2025-01-02', 40)"))
        c.execute(text("""INSERT INTO predictions VALUES
            (630005, 9, 'BTC', 'bullish', '2025-01-02', NULL, 'youtube_haiku', 'youtube', 'hit', 95000, 120000, 10),
            (2, 9, 'BTC', 'bullish', '2025-01-02', NULL, 'x_scraper', 'x', 'miss', 41, 50, -3),
            (3, 7, 'SOL', 'bullish', '2025-01-02', NULL, 'insider_filing', 'insider', 'hit', 2, NULL, 5)"""))
        c.execute(text("""INSERT INTO prediction_alpha_13w (prediction_id, forecaster_id, alpha_13w, stock_return,
            spy_return, entry_date, window_close) VALUES (2, 9, -5.25, -3, 2, '2025-01-02', '2025-04-03'),
            (3, 7, 1.5, 4, 2, '2025-01-02', '2025-04-03')"""))
    return eng.url.render_as_string(hide_password=False).replace("postgresql+psycopg2", "postgresql")


@pytest.mark.skipif(not PG, reason="needs TEST_PG_URL (scratch PostgreSQL)")
def test_coin_readonly_checks_run_and_write_nothing(tmp_path):
    """The PC runner, on the production column types (REAL alpha_13w: ROUND
    needs a numeric cast, which broke q2 on the first live run). Every query
    runs on a read-only session; the JSON file is there after the run."""
    import psycopg2
    from sqlalchemy import create_engine
    mod = _load_script("coin_series_readonly_checks.py")
    url = _runner_tables(create_engine(PG))
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True, autocommit=False)
    out = tmp_path / "ro.json"
    try:
        res = mod.run(conn, str(out))
        with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
            conn.cursor().execute("DELETE FROM predictions")
    finally:
        conn.close()
    assert not any("error" in v for v in res.values()), res
    assert json.load(open(out)).keys() == res.keys()
    q1 = {(r["tk"], r["src"]): r for r in res["q1_coin_calls_by_symbol_sector_source"]["rows"]}
    assert q1[("BTC", "x")]["entry_on_stock_scale"] == 1 and q1[("BTC", "youtube")]["entry_on_stock_scale"] == 0
    assert ("SOL", "insider") not in q1                      # an Emeren insider trade is not a coin call
    q2 = res["q2_coin_rows_in_alpha_13w"]["rows"]
    assert len(q2) == 1 and q2[0]["rows"] == 1 and str(q2[0]["avg_alpha"]) == "-5.25"
    assert [r["id"] for r in res["q3_named_calls"]["rows"]] == [630005]


@pytest.mark.skipif(not PG, reason="needs TEST_PG_URL (scratch PostgreSQL)")
def test_coin_readonly_checks_keep_going_after_a_failed_query(tmp_path, monkeypatch):
    """A failing query is recorded, the next ones still run, and the file is
    written after each query (the first live run lost q1 when q2 failed)."""
    import psycopg2
    from sqlalchemy import create_engine
    mod = _load_script("coin_series_readonly_checks.py")
    url = _runner_tables(create_engine(PG))
    q = dict(mod.QUERIES)
    q["q2_coin_rows_in_alpha_13w"] = "SELECT no_such_column FROM predictions"
    monkeypatch.setattr(mod, "QUERIES", q)
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True, autocommit=False)
    out = tmp_path / "ro.json"
    try:
        res = mod.run(conn, str(out))
    finally:
        conn.close()
    saved = json.load(open(out))
    assert "error" in saved["q2_coin_rows_in_alpha_13w"]
    assert saved["q1_coin_calls_by_symbol_sector_source"]["rows"] and saved["q3_named_calls"]["rows"]
    assert res.keys() == saved.keys()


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
    mig = open(os.path.join(MIGRATIONS, "0031_alpha_13w_excluded.sql")).read()
    with eng.begin() as c:
        for t in ("prediction_alpha_13w_excluded", "prediction_alpha_13w", "predictions"):
            c.execute(text(f"DROP TABLE IF EXISTS {t}"))
        c.execute(text("""CREATE TABLE predictions (id INT PRIMARY KEY, forecaster_id INT, ticker TEXT,
            direction TEXT, sector TEXT, verified_by TEXT, source_type TEXT, entry_price NUMERIC)"""))
        _alpha_table(c)
        c.execute(text("""INSERT INTO predictions VALUES
            (1, 9, 'AAPL', 'bullish', NULL, 'benzinga_web', 'benzinga', 190),
            (2, 9, 'BTC', 'bullish', NULL, 'youtube_haiku', 'youtube', 41),
            (3, 9, 'LTC', 'bullish', 'Real Estate', 'fmp_grades', 'fmp', 30),
            (4, 7, 'ATOM', 'bullish', NULL, 'insider_filing', 'insider', 6.1)"""))
        c.execute(text("""INSERT INTO prediction_alpha_13w VALUES
            (1, 9, 2.50, 7.10, 4.60, '2025-01-02', '2025-04-03', '2025-04-05 06:07:08.123456+00'),
            (2, 9, -12.3071, -7.70, 4.60, '2025-01-02', '2025-04-03', '2025-04-05 06:07:08.654321+00'),
            (3, 9, 1.00, 5.60, 4.60, '2025-01-02', '2025-04-03', '2025-04-05 06:07:08+00'),
            (4, 7, 0.1, 4.70, 4.60, '2025-01-02', '2025-04-03', '2025-04-05 06:07:08+00')"""))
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
    assert json.load(open(os.path.join(out, "summary.json")))["rows_to_remove"] == 1   # ATOM insider row stays
    with eng.begin() as c:
        c.exec_driver_sql(mig)
    mod.apply(out, sha)
    assert [r[0] for r in snap()] == [1, 3, 4]
    with eng.connect() as c:
        side = c.execute(text("SELECT prediction_id, alpha_13w, reason, plan_sha256 "
                              "FROM prediction_alpha_13w_excluded")).fetchall()
    assert [(r[0], r[1], r[3]) for r in side] == [(2, before[1][2], sha)] and side[0][2].startswith("coin")
    backup = os.path.join(out, [f for f in os.listdir(out) if f.startswith("backup_")][0])
    mod.undo(backup, True)
    assert snap() == before                           # every column, computed_at included
    # the fallback path (side table lost): the backup file alone restores the same values
    mod.apply(out, sha)
    with eng.begin() as c:
        c.execute(text("DELETE FROM prediction_alpha_13w_excluded"))
    mod.undo([os.path.join(out, f) for f in sorted(os.listdir(out)) if f.startswith("backup_")][-1], True)
    assert snap() == before
    with eng.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM prediction_alpha_13w_excluded")).scalar() == 0
