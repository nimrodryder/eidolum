"""G3: a miss is never a dead end, and a near name is never the answer.

Live 2026-12-20 (G0): on 29 of 80 popular names the top search hit was a
different person ('Mark Tilbury' -> 'Mark Lear', 'Morgan Housel' -> 'Morgan
Stanley'). Names below are made up apart from those patterns."""

from __future__ import annotations

import json

from eidolum_mcp import shape
from tests.test_tools import FakeAPI, _nvda_body, call, data

LEAR = {"id": 501, "name": "Mark Lear", "firm": "Northbank", "platform": "institutional",
        "scored_predictions": 219}
STANLEY = {"id": 502, "name": "Morgan Stanley", "platform": "institutional", "scored_predictions": 9000}
IVES = {"id": 503, "name": "Daniel Ives", "firm": "Wedbush", "platform": "institutional",
        "scored_predictions": 300}
UBS = {"id": 504, "name": "UBS Group AG", "platform": "institutional", "scored_predictions": 9000}
KEVIN = {"id": 505, "name": "Kevin Paffrath", "handle": "MeetKevin", "platform": "youtube",
         "scored_predictions": 120}


def _api(**extra) -> FakeAPI:
    listing = {
        "mark tilbury": [LEAR], "mark": [LEAR],
        "morgan housel": [STANLEY], "morgan": [STANLEY],
        "dan ives": [IVES], "ubs": [UBS], "meet kevin": [KEVIN],
    }

    def search(request):
        return 200, listing.get(request.url.params["q"].lower(), [])

    routes = {
        "/api/analysts": search,
        "/api/asset/NVDA/consensus": (200, _nvda_body()),
        "/api/tickers/search": lambda r: (200, [
            {"ticker": "ZZZZ", "name": "Zeta Zinc Corp", "match_type": "database"},
            {"ticker": "ZZZZQ", "name": "ZZZZQ", "match_type": "database"},
        ]),
    }
    routes.update(extra)
    return FakeAPI(routes)


def _text(res) -> str:
    return res.content[0].text


async def test_a_near_name_is_never_the_answer():
    api = _api()
    res = await call(api, "eidolum_get_forecaster", {"forecaster": "Mark Tilbury"})
    assert res.is_error
    assert "No exact match for 'Mark Tilbury'. Near names, not the same person: Mark Lear" in _text(res)
    # Mark Lear's profile was never fetched: nothing of his record can leak in.
    assert not [r for r in api.requests if r.url.path == "/api/forecaster/501"]

    res = await call(api, "eidolum_check_call", {"forecaster": "Morgan Housel", "ticker": "NVDA"})
    text = _text(res)
    assert res.is_error and "Near names, not the same person: Morgan Stanley" in text
    # Person + stock: who Eidolum does track on that stock, names only.
    assert "On NVDA, the best checked records belong to:" in text and "Dana Whitfield (Northbank)" in text

    res = await call(api, "eidolum_compare", {"first": "Dan Ives", "second": "Mark Tilbury"})
    assert res.is_error and "Near names, not the same person: Mark Lear" in _text(res)


async def test_same_name_still_found_by_prefix_firm_or_handle():
    for typed, rid in (("Dan Ives", 503), ("UBS", 504), ("Meet Kevin", 505)):
        rows = {"dan ives": [IVES], "ubs": [UBS], "meet kevin": [KEVIN]}[typed.lower()]
        assert shape.has_all_words(typed, rows[0]), typed
    assert not shape.has_all_words("Mark Tilbury", LEAR)
    assert not shape.has_all_words("Morgan Housel", STANLEY)


async def test_search_says_no_exact_match_and_keeps_the_rows_as_near_names():
    out = data(await call(_api(), "eidolum_search_forecasters", {"query": "Morgan Housel"}))
    assert out["no_exact_match"] is True
    assert out["near_names_note"] == shape.NO_EXACT_MATCH_NOTE
    assert [m["name"] for m in out["matches"]] == ["Morgan Stanley"]
    assert "ask which" in out["next_step"]
    out = data(await call(_api(), "eidolum_search_forecasters", {"query": "Dan Ives"}))
    assert "no_exact_match" not in out


async def test_watchlist_names_near_names_for_a_miss():
    api = _api(**{"/api/forecaster/503/activity": (200, {"scored": [], "new": []})})
    res = await call(api, "eidolum_watchlist", {"forecasters": ["Dan Ives", "Mark Tilbury"]})
    out = data(res)
    assert out["not_found"] == ["Mark Tilbury"]
    assert [n["name"] for n in out["near_names"]["Mark Tilbury"]] == ["Mark Lear"]
    assert "Near names, not the same person: Mark Lear" in out["summary"]
    assert "219" not in json.dumps(out["near_names"])  # names only, no record


async def test_unknown_symbol_names_similar_symbols():
    res = await call(_api(), "eidolum_ticker_calls", {"ticker": "ZZZZQ"})
    assert res.is_error
    assert "Other symbols with a similar symbol or name: ZZZZ (Zeta Zinc Corp)." in _text(res)
    assert "ZZZZQ (" not in _text(res)  # never the asked symbol itself
