"""Wall St vs YouTube vs X on the same yardsticks. Numbers below are made up."""

from __future__ import annotations

import json

from eidolum_mcp.card import CARD_HTML
from tests.test_tools import FakeAPI, assert_no_leaks, call, data


def _side(right, close, wrong, nf, up_n, avg, med, dir_n, dir_pct, up_pct, measured, beat) -> dict:
    n = right + close + wrong
    return {
        "forecasters": nf,
        "accuracy": {"scored": n, "right": right, "close": close, "wrong": wrong,
                     "accuracy": round(100 * (right + close / 2) / n, 1) if n else None},
        "up_vs_sp500": {"calls": up_n, "avg_alpha": avg, "median_alpha": med},
        "direction": {"calls": dir_n, "right_pct": dir_pct, "always_up_pct": up_pct},
        "forecasters_vs_sp500": {"measured": measured, "beat_sp500": beat},
    }


def _body(**over) -> dict:
    body = {
        "as_of": "2026-12-12T09:00:00Z", "period": "2y", "from": "2024-12-12", "to": "2026-12-12",
        "sector": None, "min_up_calls_per_forecaster": 10,
        "sources": {
            "wallst": _side(30000, 4000, 26000, 2100, 41000, 0.8, 0.3, 52000, 58.1, 57.0, 900, 470),
            "youtube": _side(3000, 500, 3500, 180, 5200, 2.4, -0.6, 6100, 55.0, 58.2, 90, 38),
            "x": _side(12, 1, 9, 6, 8, None, None, 9, None, None, 0, 0),
        },
    }
    body.update(over)
    return body


def _api(body=None, status=200) -> FakeAPI:
    return FakeAPI({"/api/sources/showdown": (status, body if body is not None else _body())})


async def test_showdown_puts_the_three_sources_side_by_side():
    api = _api()
    out = data(await call(api, "eidolum_source_showdown", {}))
    assert_no_leaks(out)
    req = [r for r in api.requests if r.url.path == "/api/sources/showdown"][0]
    assert dict(req.url.params) == {"period": "2y"}
    assert out["period"] == {"name": "last_2_years", "from": "2024-12-12", "to": "2026-12-12"}
    ws, yt, x = out["sources"]
    assert [s["source"] for s in out["sources"]] == ["Wall St", "YouTube", "X"]
    assert ws["accuracy"]["scored_calls"] == 60000 and ws["accuracy"]["accuracy_pct"] == 53.3
    assert ws["up_calls_vs_sp500"]["median_13_week_return_above_sp500_pct"] == 0.3
    assert ws["direction_vs_always_up"]["edge_pts"] == 1.1
    assert ws["forecasters_beating_sp500"] == {"measured": 900, "beat_sp500": 470, "share_pct": 52.2}
    # X: too few calls carries the caution and no made-up numbers.
    assert "not proven yet" in x["up_calls_vs_sp500"]["sample_warning"]
    assert "edge_pts" not in x["direction_vs_always_up"]
    assert "share_pct" not in x["forecasters_beating_sp500"]

    # Leaders: YouTube's big average is carried by a few calls, so the middle call
    # decides, and 0.9 points apart is about even (under 1 point).
    assert out["leaders"] == {"accuracy": "Wall St",
                              "up_calls_vs_sp500_median": "about even (Wall St and YouTube)",
                              "vs_always_saying_up": "Wall St"}
    assert "53.3% accuracy on 60000 checked calls" in out["summary"]
    assert "+2.4% vs the S&P 500 on average, -0.6% for the middle call" in out["summary"]
    assert "470 of 900 forecasters beat the S&P 500" in out["summary"]
    assert "Ahead on accuracy: Wall St. On up calls vs the S&P 500 (middle call): about even" in out["summary"]


async def test_showdown_sector_and_period():
    api = _api(_body(period="12m", sector="Technology"))
    out = data(await call(api, "eidolum_source_showdown", {"period": "last_12_months", "sector": "chips"}))
    req = [r for r in api.requests if r.url.path == "/api/sources/showdown"][0]
    assert dict(req.url.params) == {"period": "12m", "sector": "Technology"}
    assert out["sector"] == "Technology" and "Technology" in out["sector_note"]
    assert "sector=Technology" in out["eidolum_url"]
    bad = await call(api, "eidolum_source_showdown", {"sector": "underwater basket weaving"})
    assert bad.is_error and "Unknown sector" in bad.content[0].text


async def test_showdown_with_one_source_only_names_no_leader():
    body = _body()
    body["sources"]["youtube"] = _side(0, 0, 0, 0, 0, None, None, 0, None, None, 0, 0)
    out = data(await call(_api(body), "eidolum_source_showdown", {}))
    assert out["leaders"]["accuracy"] == "too few calls to compare"
    assert "YouTube: no checked calls." in out["summary"]


async def test_showdown_on_an_older_server_says_so():
    r = await call(_api({"detail": "Not Found"}, status=404), "eidolum_source_showdown", {})
    assert r.is_error and "does not offer this yet" in r.content[0].text


async def test_showdown_never_reads_like_advice():
    out = data(await call(_api(), "eidolum_source_showdown", {}))
    text = json.dumps(out).lower()
    for word in ("buy", "sell", "should", "recommend", "trust"):
        assert word not in text, word


def test_showdown_card_reads_the_showdown_answer():
    assert "else if (Array.isArray(d.sources) && d.leaders) renderShowdown(d);" in CARD_HTML
    body = CARD_HTML[CARD_HTML.index("function renderShowdown"):CARD_HTML.index("function renderSoon")]
    assert "middle call" in body and "saying rise every time" in body
    assert "compare the measures, not the counts" in body
    assert "innerHTML" not in body
