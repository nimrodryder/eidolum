"""The portfolio check: one call with every holding, one compact answer per
holding. Names below are made up."""

from __future__ import annotations

import json
import re

from eidolum_mcp import shape
from tests.test_tools import FakeAPI, _nvda_body, assert_no_leaks, call, data, fx


def _text(result) -> str:
    """What the assistant reads: short lines, not the card's JSON (D5)."""
    assert not result.is_error, result.content
    return result.content[0].text


def _with_latest(body: dict) -> dict:
    """The API's newest call per ranked forecaster (backend ticker_latest_calls)."""
    latest = {
        2: {"prediction_id": 9001, "direction": "bullish", "prediction_date": "2026-05-06T13:00:00",
            "evaluation_date": "2027-05-06T13:00:00", "outcome": "pending"},
        3: {"prediction_id": 9002, "direction": "bearish", "prediction_date": "2026-02-10T09:00:00",
            "evaluation_date": "2026-05-11T09:00:00", "outcome": "hit"},
    }
    for f in body["top_accurate_forecasters"]:
        f["latest_call"] = latest.get(f["id"])
    return body


def _thin_body(ticker: str) -> dict:
    body = fx("consensus")
    body.update({"ticker": ticker, "company_name": f"{ticker} Inc", "top_min_used": 5,
                 "top_min_note": f"Few forecasters have 10+ checked calls on {ticker}, "
                                 "so this list includes records with 5+."})
    body["top_accurate_forecasters"] = [
        {"id": 41, "name": "Rowan Tate", "firm": "Pier Capital", "source": "wallst",
         "ticker_predictions": 7, "ticker_right": 5, "ticker_close": 1, "ticker_wrong": 1,
         "ticker_accuracy": 78.6, "ranking": "shrunk_three_tier"},
    ]
    return body


def _fund_body() -> dict:
    """An index fund: calls from YouTube and X only."""
    body = fx("consensus")
    body.update({"ticker": "SPY", "company_name": "SPDR S&P 500 ETF", "sector": None})
    body["top_accurate_forecasters"] = [
        {"id": 51, "name": "Macro Channel", "source": "youtube", "ticker_predictions": 14,
         "ticker_right": 8, "ticker_close": 2, "ticker_wrong": 4, "ticker_accuracy": 64.3,
         "ranking": "shrunk_three_tier"},
    ]
    return body


def _api(**extra) -> FakeAPI:
    routes = {
        "/api/asset/NVDA/consensus": (200, _with_latest(_nvda_body())),
        "/api/asset/SOFI/consensus": (200, _thin_body("SOFI")),
        "/api/asset/SPY/consensus": (200, _fund_body()),
    }
    routes.update(extra)
    return FakeAPI(routes)


async def test_portfolio_check_one_answer_per_holding():
    api = _api()
    res = await call(api, "eidolum_portfolio_check",
                     {"tickers": ["nvda", "$SOFI", "SPY", "LUMI.TA", "VOO", "NVDA"]})
    out, text = data(res), _text(res)
    assert_no_leaks(out)
    by = {h["ticker"]: h for h in out["holdings"]}
    assert list(by) == ["NVDA", "SOFI", "SPY", "LUMI.TA", "VOO"]  # order kept, NVDA once
    assert {t: h["coverage"] for t, h in by.items()} == {
        "NVDA": "solid", "SOFI": "thin", "SPY": "no_wall_st",
        "LUMI.TA": "not_in_eidolum", "VOO": "not_in_eidolum",
    }
    assert out["portfolio"] == {"holdings_checked": 5, "solid": 1, "thin": 1, "no_wall_st": 1,
                                "not_in_eidolum": 2}

    # Wall St first (what the card shows), three at most, from the whole ranking.
    nv = by["NVDA"]
    assert [r["name"] for r in nv["most_accurate_wall_st"]] == [
        "Dana Whitfield", "Omar Reyes", "Lena Fischer"]
    assert [r["name"] for r in nv["most_accurate_other_sources"]] == ["Chip Channel", "Semis Trader"]
    assert nv["call_counts"]["total"] > 0 and nv["eidolum_url"].endswith("/asset/NVDA")

    # "What are they saying now": each name's newest call on the stock, with dates.
    dana, omar = nv["most_accurate_wall_st"][:2]
    assert dana["latest_call_on_this_ticker"] == {
        "direction": "up", "call_date": "2026-05-06", "result": "open", "check_date": "2027-05-06",
        "is_open": True, "eidolum_url": "https://www.eidolum.com/prediction/9001",
        "over_a_year_ago": False, "seal": "sealed 2026-12-09, after its check day"}
    assert omar["latest_call_on_this_ticker"]["result"] == "right"
    assert omar["latest_call_on_this_ticker"]["is_open"] is False

    # Thin and missing data are said plainly.
    assert "5+" in by["SOFI"]["coverage_note"]
    assert by["SOFI"]["most_accurate_wall_st"][0]["sample_warning"]
    assert "Wall St" in by["SPY"]["coverage_note"] and "most_accurate_wall_st" not in by["SPY"]
    assert "Tel Aviv" in by["LUMI.TA"]["coverage_note"]
    assert "index funds" in by["VOO"]["coverage_note"]
    assert "not in Eidolum (LUMI.TA, VOO)" in out["summary"]
    assert "Dana Whitfield (Northbank), 27 of 40 checked calls right" in text
    assert "NVDA (NVIDIA Corporation): Dana Whitfield (Northbank), 27 of 40 checked calls right; " \
           "newest call: up on 2026-05-06, open until 2027-05-06." in text
    assert "not in Eidolum (LUMI.TA, VOO)" in text and "Tel Aviv" in text
    assert "(few checked calls: not proven yet)" in text  # SOFI, thin (D4)
    assert out["data_freshness"][0]["source"] == "Wall St"

    # One stock page per symbol (two spellings for LUMI.TA, which is unknown).
    stock_pages = [r.url.path for r in api.requests if r.url.path.startswith("/api/asset/")]
    assert stock_pages.count("/api/asset/NVDA/consensus") == 1
    assert all(r.method == "GET" for r in api.requests)


async def test_portfolio_check_never_grades_or_advises():
    res = await call(_api(), "eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI", "SPY"]})
    out = data(res)
    # The words it says (not the instructions to the assistant, which name what not to do).
    said = [ln for ln in _text(res).splitlines() if not ln.startswith("How to read:")]
    words = [out["summary"], *said] + [h.get("coverage_note") or "" for h in out["holdings"]]
    text = " ".join(words).lower()
    for word in (r"\bscore\b", r"\bgrade", "rating of your", "you should", "recommend", "will rise",
                 "will fall", r"\bbuy\b", r"\bsell\b", r"\bhold\b"):
        assert not re.search(word, text), word
    # It says in so many words that a record on one stock does not predict the next call.
    assert "does not make that person's next call on it more likely to be right" in out["how_to_read"]
    assert out["note"] == shape.DISCLAIMER


async def test_portfolio_check_caps_holdings_and_keeps_going_when_one_fails():
    api = _api(**{"/api/asset/AAPL/consensus": (429, {"detail": "slow down"})})
    many = ["NVDA", "AAPL"] + [f"T{i}" for i in range(20)]
    res = await call(api, "eidolum_portfolio_check", {"tickers": many})
    out = data(res)
    assert len(out["holdings"]) == shape.PORTFOLIO_MAX
    assert out["not_checked"] == [f"T{i}" for i in range(13, 20)]
    assert "Only the first 15 holdings were checked" in _text(res)
    aapl = next(h for h in out["holdings"] if h["ticker"] == "AAPL")
    assert aapl["coverage"] == "could_not_load" and "rate limit" in aapl["coverage_note"]
    assert out["holdings"][0]["coverage"] == "solid"


async def test_portfolio_check_company_names_and_garbage():
    out = data(await call(_api(), "eidolum_portfolio_check", {"tickers": ["Bank Leumi", "NVDA", "  "]}))
    first = out["holdings"][0]
    assert first["coverage"] == "not_a_symbol" and "ticker symbol" in first["coverage_note"]
    res = await call(_api(), "eidolum_portfolio_check", {"tickers": ["  "]})
    assert res.is_error


async def test_portfolio_check_newest_call_from_the_listed_calls_on_an_older_api():
    """Before the API sends latest_call, the newest listed call stands in."""
    body = _nvda_body()
    body["pending_predictions"][0]["forecaster"] = {"id": 2, "name": "Dana Whitfield"}
    out = data(await call(FakeAPI({"/api/asset/NVDA/consensus": (200, body)}),
                          "eidolum_portfolio_check", {"tickers": ["NVDA"]}))
    dana = out["holdings"][0]["most_accurate_wall_st"][0]
    assert dana["latest_call_on_this_ticker"]["is_open"] is True
    assert dana["latest_call_on_this_ticker"]["call_date"] == "2026-12-09"
    assert "Omar Reyes" not in json.dumps(
        [r.get("latest_call_on_this_ticker") for r in out["holdings"][0]["most_accurate_wall_st"]])


async def test_ticker_calls_rows_carry_the_newest_call_too():
    out = data(await call(FakeAPI({"/api/asset/NVDA/consensus": (200, _with_latest(_nvda_body()))}),
                          "eidolum_ticker_calls", {"ticker": "NVDA"}))
    dana = next(r for r in out["most_accurate_on_this_ticker"] if r["name"] == "Dana Whitfield")
    assert dana["latest_call_on_this_ticker"]["call_date"] == "2026-05-06"


def test_portfolio_card_reads_the_portfolio_answer_and_lists_wall_st_only():
    from eidolum_mcp.card import CARD_HTML

    assert "else if (Array.isArray(d.holdings) && d.portfolio) renderPortfolio(d);" in CARD_HTML
    assert "h.most_accurate_wall_st" in CARD_HTML
    assert "most_accurate_other_sources" not in CARD_HTML  # names it picks are Wall St only
    assert "var PORTFOLIO_ROWS = 15;" in CARD_HTML


async def test_portfolio_check_says_when_the_newest_call_is_years_old():
    """The best record on a stock can belong to someone who stopped calling it
    years ago (live: Raymond James on AAPL, last call 2019). Say so."""
    body = _with_latest(_nvda_body())
    for f in body["top_accurate_forecasters"]:
        if f["id"] == 2:
            f["latest_call"].update(prediction_date="2019-07-18T00:00:00",
                                    evaluation_date="2019-10-16T00:00:00", outcome="hit")
    res = await call(FakeAPI({"/api/asset/NVDA/consensus": (200, body)}),
                     "eidolum_portfolio_check", {"tickers": ["NVDA"]})
    out, text = data(res), _text(res)
    h = out["holdings"][0]
    # Whoever called it in the last year comes first; the best record of all is kept and named.
    assert [r["name"] for r in h["most_accurate_wall_st"]] == ["Omar Reyes", "Dana Whitfield", "Lena Fischer"]
    omar, dana = h["most_accurate_wall_st"][:2]
    assert dana["latest_call_on_this_ticker"]["over_a_year_ago"] is True
    assert omar["latest_call_on_this_ticker"]["over_a_year_ago"] is False
    assert h["best_wall_st_record_overall"]["name"] == "Dana Whitfield"
    assert h["wall_st_order"] == "called_it_in_the_last_year_first"
    assert "NVDA (NVIDIA Corporation): Omar Reyes" in text
    assert "among analysts who called it in the last 12 months" in text
    assert "best record of all: Dana Whitfield (Northbank), 27 of 40 checked calls right, " \
           "last call on it 2019-07-18" in text
    assert "over_a_year_ago" in out["how_to_read"]

    from eidolum_mcp.card import CARD_HTML

    assert "if (lc.over_a_year_ago)" in CARD_HTML and "No call on it since" in CARD_HTML
