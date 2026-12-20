"""The weekly check (G1): the portfolio check with a window says what happened
on each holding lately. Names below are made up; today is 2026-12-09."""

from __future__ import annotations

import copy
import json
from urllib.parse import parse_qs

import httpx

from quality.invariants import problems
from eidolum_mcp import shape
from tests.test_portfolio import _fund_body, _text, _thin_body, _with_latest
from tests.test_tools import LEAK_MARKERS, FakeAPI, _nvda_body, assert_no_leaks, call, data


def _q(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}


def _soon_call(i: int, name: str, firm, ticker: str, check: str, record=(20, 3, 7)) -> dict:
    r, c, w = record
    return {"id": 7000 + i, "ticker": ticker, "direction": "bullish",
            "prediction_date": "2026-09-10T00:00:00", "evaluation_date": f"{check}T00:00:00",
            "window_days": 90, "source": "wallst", "days_left": 3,
            "forecaster_id": 600 + i, "forecaster_name": name, "firm": firm,
            "record": {"scored": r + c + w, "right": r, "close": c, "wrong": w},
            "target_price": 111.0}  # never passed on


def _soon_route(request: httpx.Request):
    q = _q(request)
    t, days = q.get("ticker"), int(q.get("days", "7"))
    to = "2026-12-16" if days == 7 else "2027-02-07"
    if t == "NVDA" and days == 7:
        calls = [_soon_call(1, "Rowan Tate", "Pier Capital", "NVDA", "2026-12-12"),
                 _soon_call(2, "Ida Brenn", None, "NVDA", "2026-12-11")]
        return 200, {"window_days": 7, "from": "2026-12-09", "to": to, "ticker": "NVDA",
                     "open_calls_decided": 2, "by_source": {"wallst": 2}, "calls": calls}
    if t == "SOFI" and days == 60:
        return 200, {"window_days": 60, "from": "2026-12-09", "to": to, "ticker": "SOFI",
                     "open_calls_decided": 1, "by_source": {"wallst": 1},
                     "calls": [_soon_call(3, "Rowan Tate", "Pier Capital", "SOFI", "2027-01-20")]}
    return 200, {"window_days": days, "from": "2026-12-09", "to": to, "ticker": t,
                 "open_calls_decided": 0, "by_source": {}, "calls": []}


def _decided_body() -> dict:
    row = {"id": 8101, "ticker": "NVDA", "direction": "bullish", "outcome": "hit",
           "check_day": "2026-12-08", "call_day": "2026-09-09", "forecaster_id": 2,
           "forecaster_name": "Dana Whitfield", "source": "wallst",
           "target_price": 380.0, "source_url": "https://vendor.example/article"}  # never passed on
    return {"days": 7, "window": {"from": "2026-12-03", "to": "2026-12-09"},
            "per_ticker_rows_max": 10,
            "tickers": [{"ticker": "NVDA", "decided": 5, "right": 3, "close": 1, "wrong": 1},
                        {"ticker": "SOFI", "decided": 0, "right": 0, "close": 0, "wrong": 0},
                        {"ticker": "SPY", "decided": 0, "right": 0, "close": 0, "wrong": 0}],
            "calls": [row, {**row, "id": 8102, "outcome": "miss", "forecaster_name": "Chip Channel",
                            "source": "youtube", "direction": "bearish"}]}


def _nvda_this_week() -> dict:
    body = _with_latest(_nvda_body())
    for f in body["top_accurate_forecasters"]:
        if f["id"] == 5:  # Lena Fischer made a new call two days ago
            f["latest_call"] = {"prediction_id": 9005, "direction": "bullish",
                                "prediction_date": "2026-12-07T15:00:00",
                                "evaluation_date": "2027-03-07T15:00:00", "outcome": "pending"}
    return body


def _api(decided=(200, None), **extra) -> FakeAPI:
    routes = {
        "/api/asset/NVDA/consensus": (200, _nvda_this_week()),
        "/api/asset/SOFI/consensus": (200, _thin_body("SOFI")),
        "/api/asset/SPY/consensus": (200, _fund_body()),
        "/api/activity/decided-soon": _soon_route,
        "/api/activity/decided": (decided[0], decided[1] if decided[1] is not None else _decided_body()),
    }
    routes.update(extra)
    return FakeAPI(routes)


def _no_leaks_in_text(text: str) -> None:
    shape.assert_safe_text(text)
    for marker in LEAK_MARKERS:
        assert marker not in text, marker


async def test_weekly_check_says_what_happened_on_each_holding():
    api = _api()
    res = await call(api, "eidolum_portfolio_check",
                     {"tickers": ["NVDA", "SOFI", "SPY", "VOO"], "days": 7})
    out, text = data(res), _text(res)
    assert_no_leaks(out)
    _no_leaks_in_text(text)
    by = {h["ticker"]: h for h in out["holdings"]}

    w = out["window"]
    assert (w["days"], w["from"], w["to"]) == (7, "2026-12-03", "2026-12-09")
    assert (w["calls_decided"], w["right"], w["close"], w["wrong"]) == (5, 3, 1, 1)
    assert (w["new_calls_by_ranked"], w["holdings_with_new_calls"], w["open_calls_due"]) == (1, 1, 2)
    assert "decided_note" not in w and w["sources"] == "Wall St"
    assert text.splitlines()[0] == w["line"]  # the totals come first

    nv = by["NVDA"]["this_window"]
    assert nv["decided"]["calls"] == 5 and len(nv["decided"]["newest"]) == 2
    first = dict(nv["decided"]["newest"][0])
    first.pop("seal", None)
    assert first == {
        "name": "Dana Whitfield", "source": "Wall St", "direction": "up", "result": "right",
        "call_date": "2026-09-09", "check_date": "2026-12-08", "call_id": 8101}
    assert [c["name"] for c in nv["new_calls_by_ranked"]] == ["Lena Fischer"]
    assert nv["new_calls_by_ranked"][0]["check_date"] == "2027-03-07"
    assert nv["due"]["calls"] == 2 and nv["due"]["first_check_date"] == "2026-12-11"
    assert nv["line"] == (
        "Last 7 days on NVDA: 5 Wall St calls decided (3 right, 1 close, 1 wrong); new Wall St "
        "calls by ranked analysts: Lena Fischer (Alder & Co) said up on 2026-12-07; 2 open Wall St "
        "calls due by 2026-12-16, the first on 2026-12-11.")
    assert "  " + nv["line"] in text

    # A quiet holding says so once, with the next date when there is one. Never padded.
    assert by["SOFI"]["this_window"]["line"] == (
        "Nothing new on SOFI in the last 7 days: no Wall St calls decided, no new Wall St call by "
        "a ranked analyst, no Wall St call due in the next 7 days. Next call due: 2027-01-20.")
    assert by["SPY"]["this_window"]["line"].endswith("no Wall St call due in the next 7 days, nor in the next 60.")
    assert "this_window" not in by["VOO"]  # nothing to say on a stock Eidolum lacks

    # One read of decided calls for every holding Eidolum has; due calls per stock.
    decided = [r for r in api.requests if r.url.path == "/api/activity/decided"]
    # GR1: every window read asks for Wall St only until PR 151's date fix.
    assert len(decided) == 1 and _q(decided[0]) == {
        "tickers": "NVDA,SOFI,SPY", "days": "7", "source": "wallst"}
    soon = sorted((_q(r)["ticker"], _q(r)["days"], _q(r)["source"]) for r in api.requests
                  if r.url.path == "/api/activity/decided-soon")
    assert soon == [("NVDA", "7", "wallst"), ("SOFI", "60", "wallst"), ("SOFI", "7", "wallst"),
                    ("SPY", "60", "wallst"), ("SPY", "7", "wallst")]
    assert all(r.method == "GET" for r in api.requests)


async def test_every_call_in_the_window_carries_its_seal():
    """Live sweep 2026-12-20 (run 50651546683): window calls had no id, so
    the proof step (PR 157) could not add their seal. Each row now names its
    call (call_id) and gets the same seal phrase as every listed call."""
    res = await call(_api(), "eidolum_portfolio_check",
                     {"tickers": ["NVDA", "SOFI", "SPY"], "days": 7})
    out = data(res)
    assert problems(out, whole=True) == []
    nv = next(h for h in out["holdings"] if h["ticker"] == "NVDA")["this_window"]
    rows = nv["decided"]["newest"] + nv["new_calls_by_ranked"] + nv["due"]["listed"]
    assert rows and all(r.get("call_id") and r.get("seal") for r in rows)


async def test_weekly_check_before_the_server_offers_decided_calls():
    """Live today the decided read is a draft (PR 165): the answer leaves
    decided calls out, says nothing about them (GR2) and never claims "no
    calls decided"."""
    res = await call(_api(decided=(404, {"detail": "Not Found"})), "eidolum_portfolio_check",
                     {"tickers": ["NVDA", "SOFI"], "days": 7})
    out, text = data(res), _text(res)
    w = out["window"]
    assert "calls_decided" not in w and "decided_note" not in w
    assert "decided" not in w["line"] and "not available" not in text
    by = {h["ticker"]: h for h in out["holdings"]}
    assert "decided" not in by["NVDA"]["this_window"]
    assert "no calls decided" not in json.dumps(out) and "no calls decided" not in text
    assert by["SOFI"]["this_window"]["line"].startswith(
        "No new Wall St call on SOFI by a ranked analyst in the last 7 days, and no Wall St call due")


async def test_without_days_no_window_and_no_extra_reads():
    api = _api()
    res = await call(api, "eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI"]})
    out = data(res)
    assert "window" not in out and all("this_window" not in h for h in out["holdings"])
    assert not [r for r in api.requests if r.url.path.startswith("/api/activity/decided")]


async def test_window_takes_7_14_or_30_days_only():
    res = await call(_api(), "eidolum_portfolio_check", {"tickers": ["NVDA"], "days": 5})
    assert res.is_error
    assert "days can be 7, 14 or 30 (7 for a weekly check), not 5." in res.content[0].text
    assert "validation" not in res.content[0].text
    res = await call(_api(), "eidolum_portfolio_check", {"tickers": ["NVDA"], "days": 30})
    assert data(res)["window"]["from"] == "2026-11-10"


async def test_a_due_list_cut_short_gives_no_first_date():
    """The due list is capped (3 per forecaster, best records first), so its
    earliest listed date is the first one only when every due call is listed."""
    def soon(request):
        status, body = _soon_route(request)
        body = copy.deepcopy(body)
        if body.get("ticker") == "NVDA":
            body["open_calls_decided"] = 40
        return status, body

    res = await call(_api(**{"/api/activity/decided-soon": soon}), "eidolum_portfolio_check",
                     {"tickers": ["NVDA"], "days": 7})
    nv = data(res)["holdings"][0]["this_window"]
    assert nv["due"]["calls"] == 40 and "first_check_date" not in nv["due"]
    assert "40 open Wall St calls due by 2026-12-16." in nv["line"]


async def test_ten_holdings_with_a_window_fit_6_kb_of_text():
    """D5 and G1: one call must be enough for a scheduled run, and the text the
    assistant reads stays small with or without a window."""
    tickers = ["NVDA", "AAPL", "MSFT", "AMZN", "META", "TSLA", "AMD", "PLTR", "AVGO", "GOOGL"]
    routes = {}
    for t in tickers:
        body = copy.deepcopy(_nvda_this_week())
        body.update({"ticker": t, "company_name": f"{t} Holdings Corporation"})
        for f in body["top_accurate_forecasters"]:
            if f["latest_call"] is None:  # everyone has a new call: the longest case
                f["latest_call"] = {"prediction_id": 9100 + f["id"], "direction": "bearish",
                                    "prediction_date": "2026-12-08T10:00:00",
                                    "evaluation_date": "2027-03-08T10:00:00", "outcome": "pending"}
        routes[f"/api/asset/{t}/consensus"] = (200, body)

    def soon(request):
        t = _q(request).get("ticker")
        calls = [_soon_call(i, f"Analyst Number {i}", "Some Long Firm Name & Co", t, "2026-12-12")
                 for i in range(5)]
        return 200, {"window_days": 7, "from": "2026-12-09", "to": "2026-12-16", "ticker": t,
                     "open_calls_decided": 5, "by_source": {"wallst": 5}, "calls": calls}

    dec = _decided_body()
    dec["tickers"] = [{"ticker": t, "decided": 12, "right": 7, "close": 2, "wrong": 3} for t in tickers]
    routes.update({"/api/activity/decided-soon": soon, "/api/activity/decided": (200, dec)})
    for days in (7, None):
        args = {"tickers": tickers, **({"days": days} if days else {})}
        res = await call(FakeAPI(routes), "eidolum_portfolio_check", args)
        text = _text(res)
        _no_leaks_in_text(text)
        assert len(text.encode()) <= 6000, (days, len(text.encode()))
        assert len(data(res)["holdings"]) == 10


async def test_one_switch_opens_youtube_and_x_after_the_date_fix(monkeypatch):
    """GR1: YouTube / X call dates are the day Eidolum read them until PR 151,
    so the window is Wall St only; EIDOLUM_WINDOW_ALL_SOURCES=1 opens it."""
    api = _api()
    out = data(await call(api, "eidolum_portfolio_check", {"tickers": ["NVDA"], "days": 7}))
    assert all(c["source"] == "Wall St"
               for c in out["holdings"][0]["this_window"]["new_calls_by_ranked"])
    monkeypatch.setenv("EIDOLUM_WINDOW_ALL_SOURCES", "1")
    api = _api()
    out = data(await call(api, "eidolum_portfolio_check", {"tickers": ["NVDA"], "days": 7}))
    assert out["window"]["sources"] == "all"
    assert all("source" not in _q(r) for r in api.requests
               if r.url.path.startswith("/api/activity/decided"))
    assert "by ranked forecasters" in out["window"]["line"]
