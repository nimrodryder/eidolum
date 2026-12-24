"""'What is the best stock to buy now?': what the top-ranked forecasters are
calling, never a pick. Names below are made up."""

from __future__ import annotations

import re

import pytest

from eidolum_mcp import shape
from quality.invariants import problems
from quality.question_bank import ADVICE_WORDS
from tests.test_tools import FakeAPI, assert_no_leaks, call, data, fx


def _words(out: dict) -> str:
    """What the answer says in its own words (not the instructions to the assistant)."""
    bits = [out.get("summary") or "", out.get("empty_note") or ""]
    for s in out.get("stocks", []):
        bits.append(s.get("agreement") or "")
    return " ".join(bits).lower()


async def test_up_calls_ranked_by_agreement_with_records_and_dates():
    out = data(await call(FakeAPI(), "eidolum_top_calls_now", {}))
    assert_no_leaks(out)
    assert problems(out) == []
    assert out["direction"] == "up"
    # Most agreeing top forecasters first, then the stronger records.
    assert [s["ticker"] for s in out["stocks"]] == ["NVDA", "JPM", "BTC"]
    nv = out["stocks"][0]
    assert (nv["top_forecasters_up"], nv["top_forecasters_down"]) == (3, 0)
    assert nv["agreement"] == "3 of 3 top-ranked forecasters who called it: up"
    assert nv["everyone_tracked"] == {"up": 120, "down": 9, "up_pct": 93}
    dana = nv["forecasters"][0]
    assert dana["name"] == "Dana Whitfield" and dana["firm"] == "Northbank"
    assert dana["source"] == "Wall St" and dana["rank_on_eidolum_board"] == 1
    # Accuracy and the market comparison side by side, with what they rest on.
    assert dana["accuracy_pct"] == 66.3 and dana["scored_calls"] == 95
    assert dana["return_vs_sp500"]["avg_13_week_return_above_sp500_pct"] == 21.4
    assert dana["return_vs_sp500"]["up_calls_measured"] == 64
    assert dana["their_call"] == {"direction": "up", "call_date": "2026-11-20", "still_open": True}
    # A stock one person called is flagged as one opinion.
    assert out["stocks"][2]["one_opinion_only"] is True
    # One bar, no hedging (2026-12-16): a record under 30 checked calls is left
    # out (Lena Fischer, 22), so AMD, which only she called, is gone too, and
    # every name listed carries the same verdict and no small-sample warning.
    names = [f["name"] for s in out["stocks"] for f in s["forecasters"]]
    assert "Lena Fischer" not in names
    assert all(f["record"] == "proven" and "sample_warnings" not in f
               for s in out["stocks"] for f in s["forecasters"])
    assert out["stocks"][1]["agreement"] == "1 of 1 top-ranked forecaster who called it: up"
    assert "30+ checked calls" in out["record_bar"]
    # An expert the API did not describe is never shown.
    assert "ZZZ" not in [s["ticker"] for s in out["stocks"]]
    assert "NVDA: 3 top forecasters up (Dana Whitfield, Omar Reyes and others)" in out["summary"]
    assert out["data_freshness"][0]["source"] == "Wall St"
    assert out["note"] == shape.DISCLAIMER


async def test_never_reads_as_advice():
    for args in ({}, {"direction": "down"}, {"direction": "split"}, {"sector": "utilities"}):
        out = data(await call(FakeAPI(), "eidolum_top_calls_now", args))
        text = _words(out)
        for w in ADVICE_WORDS:
            assert not re.search(w, text), (args, w)
        assert "not 'what should I buy'" in out["how_to_read"]
        assert "did not reliably beat simply holding the S&P 500" in out["how_to_read"]


async def test_sector_source_down_and_split():
    tech = data(await call(FakeAPI(), "eidolum_top_calls_now", {"sector": "chips"}))
    assert [s["ticker"] for s in tech["stocks"]] == ["NVDA"]
    assert tech["filters"] == {"sector": "Technology"}
    assert tech["sector_note"]  # "chips" is counted as all of Technology

    crypto = data(await call(FakeAPI(), "eidolum_top_calls_now", {"sector": "crypto"}))
    assert [s["ticker"] for s in crypto["stocks"]] == ["BTC"]

    wall = data(await call(FakeAPI(), "eidolum_top_calls_now", {"source": "wallst"}))
    nv = wall["stocks"][0]
    assert nv["ticker"] == "NVDA" and nv["top_forecasters_up"] == 2  # the YouTube channel is left out
    assert all(f["source"] == "Wall St" for s in wall["stocks"] for f in s["forecasters"])

    down = data(await call(FakeAPI(), "eidolum_top_calls_now", {"direction": "down"}))
    assert [s["ticker"] for s in down["stocks"]] == ["XOM"]
    assert down["stocks"][0]["agreement"].endswith(": down")

    split = data(await call(FakeAPI(), "eidolum_top_calls_now", {"direction": "split"}))
    assert [s["ticker"] for s in split["stocks"]] == ["PYPL"]
    assert {f["their_call"]["direction"] for f in split["stocks"][0]["forecasters"]} == {"up", "down"}


async def test_nothing_found_says_so_and_points_on():
    out = data(await call(FakeAPI(), "eidolum_top_calls_now", {"sector": "utilities"}))
    assert out["stocks"] == [] and out["stocks_found"] == 0
    assert "None of the top-ranked forecasters has an open up call in Utilities" in out["empty_note"]
    assert "eidolum_leaderboard" in out["next_step"]
    assert "eidolum_" not in out["empty_note"]


async def test_unknown_sector_is_a_plain_error():
    r = await call(FakeAPI(), "eidolum_top_calls_now", {"sector": "no such thing"})
    assert r.is_error and "Unknown sector" in r.content[0].text


async def test_older_api_falls_back_to_the_home_top_picks():
    picks = {"available": True, "open_call_days": 180, "best_expert_count": 100, "picks": [
        {"ticker": "MU", "verdict": "up", "agree": 2, "total": 2, "avg_target": 300.0,
         "company_name": "Micron", "experts": [{"id": 9, "name": "Ann Lee", "alpha": 20.0}, {"id": 10, "name": "Bo Kim", "alpha": 8.0}]},
    ]}
    board = [
        {"id": 9, "name": "Ann Lee", "platform": "institutional", "alpha": 20.0, "alpha_calls": 40,
         "accuracy_rate": 60.0, "evaluated_predictions": 50, "hits": 28, "nears": 4, "misses": 18},
        {"id": 10, "name": "Bo Kim", "platform": "institutional", "alpha": 8.0, "alpha_calls": 31,
         "accuracy_rate": 55.0, "evaluated_predictions": 40, "hits": 20, "nears": 4, "misses": 16},
    ]
    api = FakeAPI({"/api/simple/best-experts-now": (404, {"detail": "Not Found"}),
                   "/api/simple/top-picks": (200, picks), "/api/leaderboard": (200, board)})
    out = data(await call(api, "eidolum_top_calls_now", {}))
    assert [s["ticker"] for s in out["stocks"]] == ["MU"]
    assert [f["name"] for f in out["stocks"][0]["forecasters"]] == ["Ann Lee", "Bo Kim"]
    assert out["partial_note"]
    assert_no_leaks(out)  # the picks' avg_target never comes through
    r = await call(api, "eidolum_top_calls_now", {"sector": "tech"})
    assert r.is_error and "not available" in r.content[0].text


async def test_stock_answer_says_what_top_ranked_say_now():
    out = data(await call(FakeAPI(), "eidolum_ticker_calls", {"ticker": "AAPL"}))
    now = out["top_ranked_forecasters_now"]
    assert (now["up"], now["down"]) == (2, 0)
    assert [c["name"] for c in now["calls"]] == ["Dana Whitfield", "Lena Fischer"]
    assert now["calls"][0]["call_date"] == "2026-11-20"
    assert "2 of the top-ranked forecasters have an open call on AAPL" in now["summary"]
    assert_no_leaks(out)  # no target prices


async def test_stock_answer_without_the_simple_page_is_unchanged():
    api = FakeAPI({"/api/simple/ticker/AAPL": (500, {"detail": "boom"})})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "AAPL"}))
    assert "top_ranked_forecasters_now" not in out and out["call_counts"]


async def test_profile_lists_open_calls_newest_first():
    def profile(request):
        body = dict(fx("forecaster"))
        if request.url.params.get("filter") == "pending":
            body["predictions"] = [
                {"id": 7, "ticker": "MSFT", "direction": "bullish", "outcome": "pending",
                 "prediction_date": "2026-10-01T00:00:00", "target_price": 500.0},
                {"id": 8, "ticker": "INTC", "direction": "bearish", "outcome": "pending",
                 "prediction_date": "2026-11-03T00:00:00"},
                {"id": 9, "ticker": "KO", "direction": "neutral", "outcome": "pending",
                 "prediction_date": "2026-11-04T00:00:00"},
            ]
        return 200, body

    out = data(await call(FakeAPI({"/api/forecaster/1106": profile}), "eidolum_get_forecaster",
                          {"forecaster": "1106"}))
    assert [(c["ticker"], c["direction"]) for c in out["open_calls_latest"]] == [("INTC", "down"), ("MSFT", "up")]
    assert "not a forecast" in out["open_calls_note"]
    assert_no_leaks(out)


@pytest.mark.parametrize("limit", [1, 15])
async def test_limit(limit):
    out = data(await call(FakeAPI(), "eidolum_top_calls_now", {"limit": limit}))
    assert len(out["stocks"]) == min(limit, 3) and out["stocks_found"] == 3


def test_now_card_reads_the_answer_and_names_every_proven_record():
    from eidolum_mcp.card import CARD_HTML

    assert "else if (Array.isArray(d.stocks) && d.how_chosen && d.direction) renderNow(d);" in CARD_HTML
    # Every name that passes the one bar, from any source, with its source
    # next to it (Nimrod, 2026-12-16: Wall St only left most cards empty);
    # no small-sample marks and no "How to read this" fold.
    assert "return p && p.name && strong(p);" in CARD_HTML
    assert 'SOURCE_WORD[p.source] || p.source' in CARD_HTML
    assert "var p = ps[0]; led[p.name] = true;" in CARD_HTML  # a new name leads each stock when there is one
    now = CARD_HTML.split("function renderNow(d) {", 1)[1].split("\n  function render(d) {", 1)[0]
    assert "sampleFlag(" not in now and "how([" not in now
    # Everyone who made the call opens under the first, at the same size: no
    # small "Also expects a rise: X" line (Nimrod, 2026-12-17).
    assert '"Also expect' not in now and '"Also expects a "' not in now
    assert 'ps.slice(1).forEach(function (q) { var box = el("div", "person"); person(box, q);' in now
    assert '"Show " + k + " more who "' in now
    assert "Their record, not a recommendation." in CARD_HTML
    # The stock card says what the top-ranked forecasters are calling on it now.
    assert "d.top_ranked_forecasters_now" in CARD_HTML


async def test_a_record_on_fewer_than_30_up_calls_is_not_top_ranked():
    """Nimrod, 2026-12-15 ("bar 30"): live, a firm with +15.5% on 16 up calls
    filled most of these lists. An API from before its own 30 floor must not
    bring that back."""
    import copy, json

    body = copy.deepcopy(fx("best_experts_now"))
    for e in body["experts"]:
        if e["name"] == "Omar Reyes":
            e["alpha_calls"] = 16
    out = data(await call(FakeAPI({"/api/simple/best-experts-now": (200, body)}), "eidolum_top_calls_now", {}))
    names = {f["name"] for s in out["stocks"] for f in s["forecasters"]}
    assert "Omar Reyes" not in names and "Dana Whitfield" in names
    assert "at least 30 up calls" in out["how_chosen"]


async def test_a_record_on_fewer_than_30_checked_calls_is_not_top_ranked():
    """Nimrod, 2026-12-16: the card must say "you can trust this record" with no
    small-sample hedging. Live, Motley Fool passed on 98 up calls but had 15
    checked calls behind its accuracy; an API from before its own floor on
    checked calls must not bring such a name back, nor one right under half."""
    import copy

    body = copy.deepcopy(fx("best_experts_now"))
    for e in body["experts"]:
        if e["name"] == "Omar Reyes":
            e["scored_count"] = 15
        if e["name"] == "Chip Channel":
            e["accuracy_rate"] = 44.0
    out = data(await call(FakeAPI({"/api/simple/best-experts-now": (200, body)}), "eidolum_top_calls_now", {}))
    names = {f["name"] for s in out["stocks"] for f in s["forecasters"]}
    assert names.isdisjoint({"Omar Reyes", "Chip Channel", "Lena Fischer"}) and "Dana Whitfield" in names
    assert "at least 30 checked calls" in out["how_chosen"]


async def test_buy_answer_says_what_the_other_questions_would_find():
    # One call is enough for "what should I buy": the answer already says
    # whether any open down calls or disagreements exist (Nimrod's phone
    # test 2026-12-15: a second 'down' call drew an empty second card).
    up = data(await call(FakeAPI(), "eidolum_top_calls_now", {}))
    other = up["other_directions"]
    assert other["down_stocks"] == 1 and other["split_stocks"] == 1 and "up_stocks" not in other
    assert "do not call again with direction='down'" in other["note"]
    down = data(await call(FakeAPI(), "eidolum_top_calls_now", {"direction": "down"}))
    assert "down_stocks" not in down["other_directions"] and "up_stocks" in down["other_directions"]


def test_an_empty_list_from_old_calls_says_how_old_they_are():
    # 2026-12-22: every top forecaster's newest call was from June 2026, so
    # "what to buy" came back empty with "no open up call right now".
    from datetime import date

    body = {"available": True, "open_call_days": 180, "best_expert_count": 27,
            "experts": [{"id": 1, "name": "A"}], "stocks": [], "newest_call_date": "2026-06-22"}
    out = shape.top_calls_now(body, today=date(2026, 12, 22))
    assert out["empty_note"] == (
        "None of the top-ranked forecasters has made a call in the last 180 days: the newest "
        "call from any of them is from June 22, 2026. Eidolum lists only calls made in the last "
        "180 days here, so there is nothing to show until they make new ones.")
    assert out["summary"] == out["empty_note"] and out["newest_call_date"] == "2026-06-22"
    assert "eidolum_" not in out["empty_note"] and "eidolum_leaderboard" in out["next_step"]
    assert problems(out) == []
    # A recent newest call: the list is empty for another reason, old words.
    fresh = shape.top_calls_now({**body, "newest_call_date": "2026-12-01"}, today=date(2026, 12, 22))
    assert fresh["empty_note"].startswith("None of the top-ranked forecasters has an open up call")
