"""Bugs found in the live bug hunt of 2026-12-15 (names below are made up)."""

from __future__ import annotations

import copy

from eidolum_mcp import shape
from tests.test_tools import FakeAPI, call, data, fx


def _fallback_board(request):
    rows = fx("leaderboard")
    for r in rows:
        r["ranked_by"] = "accuracy_fallback"
    return 200, rows


async def test_main_board_on_the_accuracy_fallback_is_an_error_not_a_ranking():
    # Live 2026-12-15: the ranking failed for a while and the API served its
    # accuracy list (analysts last seen in 2018 on top) as the default board.
    api = FakeAPI({"/api/leaderboard": _fallback_board})
    for args in ({}, {"source": "wallst"}, {"direction": "down"}):
        r = await call(api, "eidolum_leaderboard", args)
        assert r.is_error, args
        text = r.content[0].text
        assert "rebuilt" in text and "eidolum_" not in text.split(":", 1)[1]


async def test_a_sliced_board_on_accuracy_still_answers_and_says_so():
    # A thin slice is ranked by accuracy on purpose: that is not an outage.
    api = FakeAPI({"/api/leaderboard": _fallback_board})
    out = data(await call(api, "eidolum_leaderboard", {"sector": "Utilities"}))
    assert out["rows"] and out["ranked_on"] == "accuracy"


async def test_top_calls_with_no_ranking_is_an_error_not_an_empty_list():
    # Live: once top_forecasters_counted was 0 and the answer read "none of
    # the top-ranked forecasters has a call", a minute later it was 63.
    for body in ({"available": False, "open_call_days": 180, "best_expert_count": 0,
                  "experts": [], "stocks": []},
                 {"open_call_days": 180, "experts": [], "stocks": []}):
        r = await call(FakeAPI({"/api/simple/best-experts-now": (200, body)}),
                       "eidolum_top_calls_now", {"direction": "down"})
        assert r.is_error
        assert "rebuilt" in r.content[0].text
        assert "none of the top" not in r.content[0].text.lower()


def test_how_chosen_never_says_the_top_highest():
    body = copy.deepcopy(fx("best_experts_now"))
    body.pop("best_expert_count", None)
    out = shape.top_calls_now(body)
    assert "the top highest" not in out["how_chosen"]
    assert out["how_chosen"].startswith("Top-ranked forecasters = the highest on")


async def test_split_summary_reads_as_a_sentence_with_a_source_filter():
    out = data(await call(FakeAPI(), "eidolum_top_calls_now", {"direction": "split", "source": "youtube"}))
    assert "disagree on among" not in out["summary"]
    out = data(await call(FakeAPI(), "eidolum_top_calls_now", {"direction": "split"}))
    assert out["summary"].startswith("Top-ranked forecasters disagree on these stocks")


async def test_decided_soon_one_call_reads_in_the_singular():
    body = {"window_days": 3, "from": "2026-12-15", "to": "2026-12-18", "open_calls_decided": 1,
            "by_source": {"wallst": 1}, "calls": [{
                "id": 1, "ticker": "NVDA", "direction": "bullish", "prediction_date": "2025-12-18",
                "evaluation_date": "2026-12-18", "window_days": 365, "source": "wallst",
                "forecaster": {"id": 7, "name": "Ann Lee", "platform": "institutional",
                               "scored": 180, "right": 67, "close": 36, "wrong": 77, "accuracy": 47.2}}]}
    out = data(await call(FakeAPI({"/api/activity/decided-soon": (200, body)}),
                          "eidolum_decided_soon", {"days": 3}))
    assert "1 open call reaches its check date" in out["summary"]


async def test_best_investor_questions_point_at_the_board():
    # Phone test 2026-12-15: "Who was the best investor last year" got a web
    # search with the plug-in on. Apps that load tools on demand find them by
    # words, so "investor" must be in the instructions and the board's summary.
    from mcp import Client

    from eidolum_mcp.server import INSTRUCTIONS, build_server

    assert "best\ninvestor" in INSTRUCTIONS or "best investor" in INSTRUCTIONS
    assert "not the\n  returns of funds" in INSTRUCTIONS or "not the returns of funds" in INSTRUCTIONS
    async with Client(build_server(report_usage=False)) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    first_line = tools["eidolum_leaderboard"].description.strip().splitlines()[0]
    assert "investor" in first_line and "stock picker" in first_line
