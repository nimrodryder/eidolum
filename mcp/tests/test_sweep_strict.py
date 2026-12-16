"""The live sweep fails on server trouble and asks every tool.

Until 2026-12-16 a timeout could pass as an "acceptable error" and the sweep
sets never asked eidolum_decided_soon, so that tool failing under load went
unseen. These tests keep both holes closed.
"""

from __future__ import annotations

import asyncio

from eidolum_mcp.server import build_server
from scripts import live_sweep
from tests.test_tools import FakeAPI


def _registered_tools() -> set[str]:
    async def names() -> set[str]:
        from mcp import Client

        async with Client(build_server(report_usage=False, client_factory=FakeAPI().client)) as c:
            return {t.name for t in (await c.list_tools()).tools}

    return asyncio.run(names())


def test_standard_sweep_asks_every_tool():
    asked = {tool for tool, _args, _ok in live_sweep.FIXED}
    assert _registered_tools() - asked == set()


def test_server_trouble_texts_are_caught():
    for text in (
        "Eidolum did not answer in time. Try again in a minute.",
        "Eidolum returned HTTP 504. Try again later.",
        "Eidolum returned HTTP 422. Try again later.",
        "This summary is still being built. Try again in a minute.",
        "Eidolum's ranking of forecasters is being rebuilt right now, so the list is not available.",
        "Could not reach Eidolum (ConnectError). Check the internet connection.",
        "Eidolum's rate limit was hit. Wait a minute, then retry with fewer calls.",
        "Eidolum did not return one of the two profiles. Try again shortly.",
    ):
        assert live_sweep._SERVER_TROUBLE.search(text), text
    for text in (
        "No forecaster found matching 'zzzzqq'. Check the spelling or search by firm.",
        "Eidolum could not read that video link. Check it and try again.",
        "No board for these filters. Drop a filter (timeframe or direction first) and try again.",
    ):
        assert not live_sweep._SERVER_TROUBLE.search(text), text


def test_timeout_fails_even_where_an_error_is_the_right_answer():
    slow = FakeAPI({"/api/activity/decided-soon": (504, {"error": "timeout"})})
    rows = asyncio.run(live_sweep.run(slow.client, pause=0))
    decided = [r for r in rows if r["tool"] == "eidolum_decided_soon"]
    assert decided and all(r["problems"] for r in decided)
    assert any(r["expect_ok"] is None for r in decided)
    assert all("Server could not answer" in r["problems"][0] for r in decided)
    assert all("seconds" in r for r in rows)


def test_still_being_built_is_passed_on_in_plain_words():
    busy = FakeAPI({"/api/activity/decided-soon": (503, {"detail": "This summary is still being built. Try again in a minute."})})

    async def ask() -> str:
        from mcp import Client

        async with Client(build_server(report_usage=False, client_factory=busy.client)) as c:
            r = await c.call_tool("eidolum_decided_soon", {})
            return r.content[0].text

    assert "still being built" in asyncio.run(ask())


def test_slow_answer_fails_even_when_it_passes_the_rules(monkeypatch):
    # 2026-12-16 on main: leaderboard answers took 16 s and still counted as passed,
    # because the rule check replaced the "Slow" finding.
    monkeypatch.setattr(live_sweep, "SLOW_SECONDS", -1.0)
    rows = asyncio.run(live_sweep.run(FakeAPI().client, pause=0))
    ok = [r for r in rows if "answer" in r]
    assert ok and all(any(p.startswith("Slow: took") for p in r["problems"]) for r in ok)
