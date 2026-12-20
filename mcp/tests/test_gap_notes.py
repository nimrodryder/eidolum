"""Gap notes: when an answer comes up short, one small POST says what was
missing (a symbol, a quoted call, a forecaster id), never the question and
never a typed name (directory policy 1.E, 2026-12-20); it is off with the
usage switch and never breaks an answer."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from eidolum_mcp import shape
from tests.test_tools import FakeAPI, call, data, fx

DEMAND = "/api/mcp/demand"


def _notes(api: FakeAPI) -> list[dict[str, Any]]:
    return [
        json.loads(r.content)
        for r in api.requests
        if r.method == "POST" and r.url.path == DEMAND
    ]


def _api(**overrides: tuple[int, Any]) -> FakeAPI:
    return FakeAPI({"/api/mcp/usage": (204, None), DEMAND: (204, None), **overrides})


async def test_unknown_name_in_search_is_not_sent_and_not_claimed():
    api = _api(**{"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "Someone New"},
                          report_usage=True))
    assert out["matches"] == []
    assert "gap_counted" not in out
    assert _notes(api) == []
    sent = json.dumps([json.loads(r.content) for r in api.requests if r.method == "POST"])
    assert "Someone New" not in sent


async def test_found_names_send_no_name_note():
    api = _api()
    out = data(await call(api, "eidolum_search_forecasters", {"query": "miller"},
                          report_usage=True))
    assert out["matches"] and "gap_counted" not in out
    assert _notes(api) == []


async def test_nothing_is_sent_when_usage_is_off():
    api = _api(**{"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "Someone New"}))
    assert "gap_counted" not in out  # nothing sent, so nothing claimed
    assert _notes(api) == []


async def test_a_failing_note_never_breaks_the_answer():
    api = FakeAPI({"/api/stock/ZZZZQ": (404, {"detail": "none"}), DEMAND: (500, {"detail": "boom"}),
                   "/api/mcp/usage": (204, None)})
    res = await call(api, "eidolum_ticker_calls", {"ticker": "zzzzq"}, report_usage=True)
    assert res.is_error and "ZZZZQ" in res.content[0].text
    assert len(_notes(api)) == 1


async def test_profile_lookup_counts_interest_by_id_only():
    api = _api()
    data(await call(api, "eidolum_get_forecaster", {"forecaster": "1106"}, report_usage=True))
    assert _notes(api) == [{"kind": "forecaster", "forecaster_id": 1106}]


async def test_unknown_name_in_profile_lookup_is_not_sent():
    api = _api(**{"/api/analysts": (200, [])})
    res = await call(api, "eidolum_get_forecaster", {"forecaster": "Nobody Known"},
                     report_usage=True)
    assert res.is_error and "counted anonymously" not in res.content[0].text
    assert _notes(api) == []


async def test_stock_without_calls_is_noted():
    api = _api()
    res = await call(api, "eidolum_ticker_calls", {"ticker": "zzzzq"}, report_usage=True)
    assert res.is_error and "counted anonymously" in res.content[0].text
    assert _notes(api) == [{"kind": "ticker", "value": "ZZZZQ"}]


async def test_quoted_call_newer_than_eidolum_has_is_noted():
    # The fixture's newest call from 1106 on WAL is 2026-05-20, long before
    # "today" (2026-12-09): a call quoted as news is not in Eidolum yet.
    api = _api()
    out = data(await call(api, "eidolum_check_call",
                          {"forecaster": "1106", "ticker": "WAL", "direction": "up"},
                          report_usage=True))
    assert out["gap_counted"] == shape.GAP_COUNTED_CALL
    assert _notes(api) == [
        {"kind": "call", "forecaster_id": 1106, "ticker": "WAL", "direction": "up"}
    ]


async def test_recent_call_already_in_eidolum_is_not_noted():
    recent = fx("on_ticker")
    recent["on_ticker"]["last_call_date"] = "2026-12-08"
    api = _api(**{"/api/forecaster/1106/on-ticker/WAL": (200, recent)})
    out = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"},
                          report_usage=True))
    assert "gap_counted" not in out
    assert _notes(api) == []


async def test_watchlist_and_compare_send_no_name_notes():
    api = _api(**{"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_watchlist", {"forecasters": ["Ghost Analyst", "1106"]},
                          report_usage=True))
    assert "gap_counted" not in out
    assert all(n.get("kind") != "name" for n in _notes(api))
    api = _api(**{"/api/analysts": (200, [])})
    res = await call(api, "eidolum_compare", {"first": "Ghost Analyst", "second": "1106"},
                     report_usage=True)
    assert res.is_error and "counted anonymously" not in res.content[0].text
    assert _notes(api) == []


async def test_portfolio_and_watchlist_send_no_gap_notes_at_all():
    """Red team IR1: a portfolio's missing symbols together are a piece of one
    person's holdings, so a portfolio check sends no gap note of any kind."""
    from tests.test_portfolio import _api as portfolio_api

    api = portfolio_api(**{"/api/mcp/usage": (204, None), DEMAND: (204, None)})
    out = data(await call(api, "eidolum_portfolio_check",
                          {"tickers": ["NVDA", "SOFI", "SPY", "ZZZZQ", "QQQQZ"]},
                          report_usage=True))
    assert "gap_counted" not in out
    assert _notes(api) == []
    api = _api(**{"/api/analysts": (200, [])})
    data(await call(api, "eidolum_watchlist", {"forecasters": ["Ghost Analyst", "1106"]},
                    report_usage=True))
    assert _notes(api) == []


async def test_ids_are_never_sent_as_names():
    api = _api(**{"/api/analysts": (200, [])})
    await call(api, "eidolum_search_forecasters", {"query": "123456"}, report_usage=True)
    assert _notes(api) == []


def test_quoted_call_missing_rules():
    today = date(2026, 12, 9)
    assert shape.quoted_call_missing(None, today)
    assert shape.quoted_call_missing({"on_ticker": {"last_call_date": "2026-11-01"}}, today)
    assert not shape.quoted_call_missing({"on_ticker": {"last_call_date": "2026-12-01"}}, today)
    assert not shape.quoted_call_missing(
        {"on_ticker": {}, "calls": [{"prediction_date": "2026-12-08T00:00:00"}]}, today
    )
    assert shape.quoted_call_missing({"on_ticker": {"last_call_date": "garbage"}}, today)


async def test_video_lookup_asks_the_api_not_to_save():
    """readOnlyHint: the plug-in's video lookup only reads (save=0)."""
    from tests.test_video import _video_body

    api = _api(**{"/api/simple/video-check": (200, {"status": "not_tracked"})})
    out = data(await call(api, "eidolum_video_check", {"url": "https://youtu.be/Ab3_dEf-9hI"}))
    assert out["found"] is False and "requested" not in out
    (req,) = [r for r in api.requests if r.url.path == "/api/simple/video-check"]
    assert req.url.params.get("save") == "0"
    assert _video_body  # the found case is covered in test_video.py
