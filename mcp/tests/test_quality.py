"""The fixed rules of quality/invariants.py: they hold on every tool answer,
and they do catch a broken answer."""

from __future__ import annotations

import pathlib
import subprocess
import sys

from quality.invariants import problems
from scripts import live_check
from tests.test_tools import FakeAPI, fx

ROOT = pathlib.Path(__file__).resolve().parent.parent


async def test_every_tool_answer_passes_the_rules_offline():
    crowd = dict(fx("consensus"), ticker="WAL")
    api = FakeAPI({"/api/asset/WAL/consensus": (200, crowd)})
    rows, freshness = await live_check.run(api.client, ticker="WAL")
    assert {r["tool"] for r in rows} == {
        "eidolum_overview", "eidolum_leaderboard", "eidolum_get_forecaster",
        "eidolum_check_call", "eidolum_search_forecasters", "eidolum_ticker_calls",
        "eidolum_recently_scored", "eidolum_compare", "eidolum_watchlist",
        "eidolum_portfolio_check", "eidolum_video_check", "eidolum_decided_soon",
        "eidolum_source_showdown", "eidolum_top_calls_now",
    }
    assert [(r["tool"], r["problems"]) for r in rows if r["problems"]] == []
    assert [f["source"] for f in freshness] == ["Wall St", "YouTube", "X"]
    text = live_check.report(rows, freshness, "test fixtures")
    assert "17 of 17 tool answers passed" in text and "Wall St: 2026-12-08" in text
    assert all(r.method == "GET" for r in api.requests)  # no usage pings from the check


def test_rules_catch_a_broken_answer():
    good = {"scored_calls": 40, "right": 30, "close": 4, "wrong": 6, "accuracy_pct": 80.0}
    assert problems(good) == []
    cases = {
        "right + close + wrong": {**good, "wrong": 7},
        "does not match its counts": {**good, "accuracy_pct": 91.0},
        "no small-sample warning": {"scored_calls": 4, "right": 4, "close": 0, "wrong": 0, "accuracy_pct": 100.0},
        "not a percentage": {"up_pct": 140},
        "not a plain date": {"last_call_date": "2026-12-08T00:00:00"},
        "reads like advice": {"summary": "You should buy this stock."},
        "must not": {"rows": [{"target_price": 12}]},
        "Shares something": {"eidolum_url": "https://example.com/x"},
    }
    for expected, answer in cases.items():
        found = problems({"x": answer})
        assert any(expected in p for p in found), (expected, found)


def test_a_verdict_stands_in_for_the_small_sample_note():
    """Live sweep 2026-12-17: every board row with under 30 calls failed the
    small-sample rule, though each carried its whole-record verdict, which
    replaced those notes on his word (PR 142). A row without one still needs
    the note."""
    short = {"scored_calls": 13, "right": 9, "close": 0, "wrong": 4, "accuracy_pct": 69.2}
    for verdict in ("proven", "not_proven", "weak"):
        assert problems({"rows": [{**short, "record": verdict}]}) == []
    assert any("no small-sample warning" in p for p in problems({"rows": [short]}))
    assert any("no small-sample warning" in p for p in problems({"rows": [{**short, "record": "maybe"}]}))


def test_a_failing_tool_is_reported_not_hidden():
    api = FakeAPI({"/api/leaderboard": (500, {"detail": "boom"})})
    import asyncio

    rows, _ = asyncio.run(live_check.run(api.client, ticker="AAPL"))
    board = next(r for r in rows if r["tool"] == "eidolum_leaderboard")
    assert board["problems"] and "error" in board["problems"][0].lower()


def test_committed_quality_report_is_current():
    # QUALITY.md and quality/badge.json are generated; this fails if someone
    # changed the claims or the tests without regenerating them.
    r = subprocess.run(
        [sys.executable, "scripts/quality_report.py", "--check", "--no-run"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
