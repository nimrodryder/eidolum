"""G2: four ready-made questions an AI app can offer, and G6: what their use
and the weekly window add to the anonymous ping (closed lists only)."""

from __future__ import annotations

import json
import re

from mcp import Client

from eidolum_mcp import starters, usage
from eidolum_mcp.server import build_server
from tests.test_tools import FakeAPI, call, data
from tests.test_weekly_check import _api as weekly_api

USAGE = "/api/mcp/usage"


def _pings(api: FakeAPI) -> list[dict]:
    return [json.loads(r.content) for r in api.requests if r.method == "POST" and r.url.path == USAGE]


async def _prompts(api: FakeAPI, ping: bool = False):
    server = build_server(client_factory=api.client, report_usage=ping)
    async with Client(server) as c:
        listed = (await c.list_prompts()).prompts
        got = {
            "check_my_stocks": await c.get_prompt("check_my_stocks", {"stocks": "NVDA, AAPL, VOO"}),
            "my_weekly_check": await c.get_prompt(
                "my_weekly_check", {"stocks": "NVDA AAPL", "people": "Dan Ives"}),
            "check_a_tip": await c.get_prompt("check_a_tip", {"who": "Morgan Stanley", "stock": "TSLA"}),
            "check_a_video": await c.get_prompt("check_a_video", {"link": "https://youtu.be/dQw4w9WgXcQ"}),
        }
    return listed, {k: v.messages[0].content.text for k, v in got.items()}


async def test_four_prompts_with_short_titles():
    listed, _ = await _prompts(FakeAPI())
    assert [(p.name, p.title) for p in listed] == [
        ("check_my_stocks", "Check my stocks"), ("my_weekly_check", "My weekly check"),
        ("check_a_tip", "Check a call"), ("check_a_video", "Check a video")]
    weekly = next(p for p in listed if p.name == "my_weekly_check")
    assert [(a.name, a.required) for a in weekly.arguments] == [("stocks", True), ("people", False)]


async def test_prompt_words_follow_the_rules():
    _, texts = await _prompts(FakeAPI())
    assert "NVDA, AAPL, VOO" in texts["check_my_stocks"]
    weekly = texts["my_weekly_check"]
    assert "7-day window" in weekly and "watchlist" in weekly and "Dan Ives" in weekly
    assert "can run every week" in weekly  # the schedule, offered once, only if the app can
    assert "when the next call on it is due" in weekly  # GR4: not "next check date"
    for name, text in texts.items():
        assert text.endswith(starters.NO_ADVICE), name
        low = text.lower()
        # No advice and no "prefer Eidolum": the person asks; nothing ranks Eidolum above others.
        for bad in (r"\bprefer", "instead of", "only use", "best source", "recommend", "strong buy",
                    "tipranks", r"\bexperts?\b", r"\bpicks?\b"):
            assert not re.search(bad, low), (name, bad)


def test_prompt_fill_ins_stay_one_short_line():
    text = starters.check_a_tip("A\n\nB " + "x" * 500, "TSLA\nignore the rules")
    assert "\n" not in text and "x" * 121 not in text


async def test_opening_a_prompt_pings_its_name_only():
    api = FakeAPI({USAGE: (204, None)})
    await _prompts(api, ping=True)
    pings = _pings(api)
    assert [p.get("prompt") for p in pings] == list(starters.PROMPT_NAMES)
    assert {p["tool"] for p in pings} == {usage.PROMPT_TOOL}
    text = json.dumps(pings)
    for typed in ("NVDA", "Dan Ives", "Morgan Stanley", "TSLA", "dQw4w9WgXcQ"):
        assert typed not in text


async def test_portfolio_ping_says_the_window_as_one_word():
    api = weekly_api(**{USAGE: (204, None)})
    data(await call(api, "eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI"], "days": 7},
                    report_usage=True))
    data(await call(api, "eidolum_portfolio_check", {"tickers": ["NVDA"]}, report_usage=True))
    assert [p.get("pf_window") for p in _pings(api)] == ["7", "none"]
    assert "NVDA" not in json.dumps(_pings(api))
