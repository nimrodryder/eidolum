"""Open calls whose check date is close: who is about to be proven right or
wrong. Names below are made up."""

from __future__ import annotations

import json

from eidolum_mcp.card import CARD_HTML
from tests.test_tools import FakeAPI, assert_no_leaks, call, data


def _call(i: int, name: str, firm, source: str, ticker: str, direction: str, days_left: int,
          record: tuple[int, int, int]) -> dict:
    r, c, w = record
    n = r + c + w
    return {
        "id": 8000 + i, "ticker": ticker, "direction": direction,
        "prediction_date": "2026-09-14T00:00:00",
        "evaluation_date": f"2026-12-{12 + days_left:02d}T00:00:00",
        "window_days": 90, "source": source, "days_left": days_left,
        "forecaster_id": 300 + i, "forecaster_name": name, "firm": firm,
        "company_name": f"{ticker} Inc",
        "record": {"scored": n, "right": r, "close": c, "wrong": w,
                   "accuracy": round(100 * (r + c / 2) / n, 1) if n else None},
        # what the API must never pass on, even if a future version sent it
        "target_price": 111.0,
    }


def _body(**over) -> dict:
    body = {
        "as_of": "2026-12-12T09:00:00Z", "window_days": 7,
        "from": "2026-12-12", "to": "2026-12-19", "ticker": None, "source": None,
        "open_calls_decided": 214,
        "by_source": {"wallst": 180, "youtube": 30, "x": 4},
        "forecasters": 120, "solid_record_min_calls": 30,
        "calls": [
            _call(1, "Dana Whitfield", "Harbor Securities", "wallst", "NVDA", "bullish", 3, (60, 8, 12)),
            _call(2, "Chip Channel", None, "youtube", "AMD", "bullish", 2, (20, 2, 13)),
            _call(3, "Omar Reyes", "Pier Capital", "wallst", "TSLA", "bearish", 5, (25, 5, 20)),
            _call(4, "Rowan Tate", None, "wallst", "PLTR", "bullish", 1, (3, 0, 1)),
            _call(5, "New Voice", None, "x", "SOFI", "bullish", 0, (0, 0, 0)),
        ],
    }
    body.update(over)
    return body


def _api(body=None, status=200) -> FakeAPI:
    return FakeAPI({"/api/activity/decided-soon": (status, body if body is not None else _body())})


async def test_decided_soon_lists_open_calls_with_each_record():
    api = _api()
    out = data(await call(api, "eidolum_decided_soon", {}))
    assert_no_leaks(out)
    assert out["open_calls_decided"] == 214
    assert out["period"] == {"from": "2026-12-12", "to": "2026-12-19", "days": 7}
    assert out["by_source"] == [{"source": "Wall St", "open_calls": 180},
                                {"source": "YouTube", "open_calls": 30},
                                {"source": "X", "open_calls": 4}]
    first = out["calls"][0]
    assert (first["ticker"], first["direction"], first["check_date"], first["days_left"]) == (
        "NVDA", "up", "2026-12-15", 3)
    assert first["forecaster"]["name"] == "Dana Whitfield"
    assert first["forecaster"]["source"] == "Wall St"
    assert first["forecaster_record"]["scored_calls"] == 80
    assert first["forecaster_record"]["accuracy_pct"] == 80.0
    assert first["eidolum_url"].endswith("/prediction/8001")
    # Small records carry the caution; no record says so instead of "0%".
    small = next(c for c in out["calls"] if c["ticker"] == "PLTR")
    assert "not proven yet" in small["forecaster_record"]["sample_warning"]
    none = next(c for c in out["calls"] if c["ticker"] == "SOFI")
    assert none["forecaster_record"] == {"scored_calls": 0, "note": "No checked calls yet."}

    assert out["summary"].startswith("214 open calls reach their check date in the next 7 days")
    assert "30+ checked calls: Dana Whitfield (80.0% accuracy on 80 checked calls)" in out["summary"]
    assert "Nothing here says which way a stock will go." in out["summary"]
    assert "not a forecast" in out["how_to_read"]


async def test_decided_soon_passes_filters_and_validates_the_symbol():
    api = _api(_body(ticker="BRK.B", source="wallst", open_calls_decided=1,
                     by_source={"wallst": 1, "youtube": 0, "x": 0}, calls=[]))
    out = data(await call(api, "eidolum_decided_soon",
                          {"days": 30, "source": "wallst", "ticker": "brk/b", "limit": 5}))
    req = [r for r in api.requests if r.url.path == "/api/activity/decided-soon"][0]
    assert dict(req.url.params) == {"days": "30", "source": "wallst", "ticker": "BRK.B"}
    assert out["ticker"] == "BRK.B" and out["source"] == "Wall St"
    assert "by_source" not in out
    assert out["eidolum_url"].endswith("/asset/BRK.B")

    bad = await call(api, "eidolum_decided_soon", {"ticker": "not a symbol!"})
    assert bad.is_error and "plain symbol" in bad.content[0].text


async def test_decided_soon_limit_and_empty_period():
    out = data(await call(_api(), "eidolum_decided_soon", {"limit": 2}))
    assert len(out["calls"]) == 2
    empty = _body(open_calls_decided=0, by_source={"wallst": 0, "youtube": 0, "x": 0}, calls=[])
    out = data(await call(_api(empty), "eidolum_decided_soon", {}))
    assert out["calls"] == [] and out["summary"].startswith("No open calls reach their check date")


async def test_decided_soon_on_an_older_server_says_so():
    r = await call(_api({"detail": "Not Found"}, status=404), "eidolum_decided_soon", {})
    assert r.is_error and "does not offer this yet" in r.content[0].text


async def test_decided_soon_never_reads_like_advice():
    out = data(await call(_api(), "eidolum_decided_soon", {}))
    text = json.dumps(out).lower()
    for word in ("buy", "sell", "should", "recommend", "expect", "consensus says"):
        assert word not in text, word


def test_decided_soon_card_lists_wall_st_only():
    assert "else if (isNum(d.open_calls_decided) && Array.isArray(d.calls)) renderSoon(d);" in CARD_HTML
    body = CARD_HTML[CARD_HTML.index("function renderSoon"):CARD_HTML.index("function renderVideo")]
    assert 'c.forecaster.source === "Wall St"' in body
    assert "still open" in body and "FINE_NOW" in body
    assert "does not make the next call right" in CARD_HTML
    assert "innerHTML" not in body
