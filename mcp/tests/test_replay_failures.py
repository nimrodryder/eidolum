"""The nightly replay of kept failure cases (scripts/replay_failures.py):
judges each case the way the usage ping does, sends nothing anywhere, and
prints counts only (the Actions log is public)."""

from __future__ import annotations

import httpx

from scripts.replay_failures import _OutcomeClient, replay, report
from tests.test_tools import FakeAPI


def _client(api: FakeAPI) -> _OutcomeClient:
    return _OutcomeClient(base_url="https://api.test", transport=httpx.MockTransport(api.handler), retry_pause=0)


async def test_replay_judges_cases_and_flags_regressions():
    api = FakeAPI()
    cases = [
        {"id": "a" * 16, "tool": "eidolum_ticker_calls", "args": {"ticker": "AAPL"}, "fixed_at": None},
        {"id": "b" * 16, "tool": "eidolum_ticker_calls", "args": {"ticker": "ZZZZQ"}, "fixed_at": "2026-12-01"},
        {"id": "c" * 16, "tool": "eidolum_get_forecaster", "args": {"forecaster": 1106}, "fixed_at": None},
        {"id": "d" * 16, "tool": "eidolum_check_call", "args": {"ticker": "AAPL"}, "fixed_at": None},
    ]
    client = _client(api)
    results = await replay(cases, client, pause=0)
    await client.aclose()
    assert [r["outcome"] for r in results] == ["ok", "not_found", "ok", None]
    # Only GET reads: no usage ping or gap note leaves a replay.
    assert all(r.method == "GET" for r in api.requests)
    text, regressions = report(cases, results)
    assert regressions == 1
    assert "ZZZZQ" not in text and "AAPL" not in text and "1106" not in text
    assert "Regressions (worked before, fail now): 1" in text
