"""Fixes from the 2026-12-15 review with real tools (341 live answers)."""

from __future__ import annotations

from datetime import date

from eidolum_mcp import shape
from eidolum_mcp.card import CARD_HTML

TODAY = date(2026, 12, 15)


def _f(fid, name, acc, n, call_date, source="wallst"):
    return {"id": fid, "name": name, "source": source, "ticker_accuracy": acc,
            "ticker_predictions": n, "ticker_right": n, "ticker_close": 0, "ticker_wrong": 0,
            "latest_call": {"direction": "bullish", "prediction_date": call_date, "outcome": "hit"},
            "ranking": "shrunk_three_tier"}


def _body():
    return {"ticker": "AAPL", "company_name": "Apple Inc.", "total_predictions": 100,
            "top_accurate_forecasters": [
                _f(1, "Old Bank", 84.2, 19, "2019-07-18"),
                _f(2, "Recent Analyst", 78.6, 14, "2026-05-01"),
                _f(3, "Old Channel", 90.0, 20, "2018-01-01", source="youtube"),
            ]}


def test_stock_lists_put_people_who_called_it_lately_first():
    out = shape.ticker_calls(_body(), 10, False, TODAY)
    assert [r["name"] for r in out["wall_st_most_accurate_on_this_ticker"]] == ["Recent Analyst", "Old Bank"]
    assert [r["name"] for r in out["most_accurate_on_this_ticker"]][0] == "Recent Analyst"
    # Rows the answer lists in full are named by their place there.
    assert out["wall_st_most_accurate_on_this_ticker"][1]["same_as_row"] == 2
    old = out["most_accurate_on_this_ticker"][1]["latest_call_on_this_ticker"]
    assert old["over_a_year_ago"] is True
    assert out["best_wall_st_record_overall"]["name"] == "Old Bank"
    assert out["most_accurate_order"] == "called_it_in_the_last_year_first"
    assert "over_a_year_ago" in out["most_accurate_note"]
    # Without today (the portfolio's own call) the ranking order stays.
    plain = shape.ticker_calls(_body(), 10, False)
    assert plain["wall_st_most_accurate_on_this_ticker"][0]["name"] == "Old Bank"
    assert "most_accurate_order" not in plain


def test_search_leaves_out_insider_filers_but_keeps_an_exact_name():
    rows = [{"name": "Goldman Sachs", "platform": "institutional"},
            {"name": "GOLDMAN NEAL I", "platform": "insider"},
            {"name": "Goldman", "platform": "insider"}]
    kept, hidden = shape.hide_filing_entities("goldman", rows)
    assert [r["name"] for r in kept] == ["Goldman Sachs", "Goldman"] and hidden == 1
    only = [{"name": "CITIGROUP INC", "platform": "insider"}]
    assert shape.hide_filing_entities("citigroup inc", only) == (only, 0)


def test_a_coin_is_named_as_the_coin():
    assert shape.company_name("BTC", "Grayscale Bitcoin Mini Trust ETF") == "Bitcoin"
    assert shape.company_name("BTC", "Bitcoin") == "Bitcoin"
    assert shape.company_name("AAPL", "Apple Inc.") == "Apple Inc."


def test_all_hold_stock_does_not_read_zero_percent_up():
    line = shape._holding_line({"ticker": "ESLT.TA", "coverage": "no_ranked_forecasters",
                                "coverage_note": "Nobody can be shown.",
                                "call_counts": {"total": 6, "up_pct": 0, "neutral_pct": 100}})
    assert line == "ESLT.TA: Nobody can be shown. All 6 calls on it said hold."
    assert ".." not in line


def test_card_uses_the_approved_brand():
    # One ink on white, colour only for results; no gold, no yellow "close".
    assert "--gold" not in CARD_HTML and "#9a7417" not in CARD_HTML and "--warn" not in CARD_HTML
    assert "#212121" in CARD_HTML and "#107932" in CARD_HTML and "#c72b2a" in CARD_HTML
    assert "Accuracy counts a close call as half." in CARD_HTML
    # The caution note is plain text, not a coloured side stripe.
    assert "border-left" not in CARD_HTML


def test_card_script_parses(tmp_path):
    """A missing brace once left every card blank while all other tests
    passed (2026-12-15). Node checks the card's script for syntax errors."""
    import re
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    scripts = re.findall(r"<script>(.*?)</script>", CARD_HTML, re.S)
    assert scripts
    for i, js in enumerate(scripts):
        f = tmp_path / f"card{i}.js"
        f.write_text(js)
        res = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr


def test_plain_returns_lead_and_nothing_is_adjusted():
    # 2026-12-16 (Nimrod): "+22.4% adjusted vs the S&P 500" was unclear. The
    # reader sees how much the stocks rose and the S&P 500 in the same weeks;
    # the weighting only orders the list and is never shown.
    from eidolum_mcp import evidence as ev
    from eidolum_mcp.card import CARD_HTML

    blk = ev.return_block(29.04, 68, 38.2, 9.16)
    assert blk["avg_13_week_stock_return_pct"] == 38.2
    assert blk["avg_13_week_sp500_return_pct"] == 9.16
    assert "rose 38.2%" in ev.plain_return_words(blk)
    assert "S&P 500 rose 9.2%" in ev.plain_return_words(blk)
    # An older API (no plain numbers): the gap only, no half-filled fields.
    old = ev.return_block(29.04, 68)
    assert "avg_13_week_stock_return_pct" not in old
    assert "vs the S&P 500" in ev.plain_return_words(old)
    assert "adjusted" not in CARD_HTML and "ranked_as_return_pct" not in CARD_HTML
    assert not hasattr(shape, "add_ranked_as")
    # Career and last-12-months plain moves come from the running totals.
    track = {"available": True, "total_picks": 2, "profit_expert": 30.0, "profit_market": 10.0,
             "recent_calls": 2, "beat_market_pct": None,
             "series": [{"date": "2026-11-01", "expert": 20.0, "market": 4.0},
                        {"date": "2026-12-01", "expert": 30.0, "market": 10.0}]}
    out = ev.returns_by_period(track, date(2026, 12, 16))
    assert out["career"]["avg_13_week_stock_return_pct"] == 15.0
    assert out["career"]["avg_13_week_sp500_return_pct"] == 5.0
    assert out["last_12_months"]["avg_13_week_stock_return_pct"] == 15.0
