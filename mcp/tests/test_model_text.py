"""Part C: the text the model reads is short and loses nothing.

Every tool answers with the full data (structuredContent, which the card and
programs read) and a text written by modeltext.py. The text must carry every
value of the answer: each sentence word for word, each number, each Eidolum
link (as its id plus the link pattern said once)."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from eidolum_mcp import modeltext, shape
from tests.test_tools import FakeAPI, call, fx

# Every tool once, with the arguments of its plainest question.
EVERY_TOOL = [
    ("eidolum_get_forecaster", {"forecaster": "1106"}),
    ("eidolum_ticker_calls", {"ticker": "AAPL"}),
    ("eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"}),
    ("eidolum_recently_scored", {}),
    ("eidolum_watchlist", {"forecasters": ["1106"]}),
    ("eidolum_portfolio_check", {"tickers": ["AAPL"]}),
    ("eidolum_portfolio_check", {"tickers": ["NVDA", "SOFI"], "days": 7}),
    ("eidolum_search_forecasters", {"query": "miller"}),
    ("eidolum_leaderboard", {}),
    ("eidolum_overview", {}),
    ("eidolum_source_showdown", {}),
    ("eidolum_top_calls_now", {}),
    ("eidolum_decided_soon", {}),
    ("eidolum_compare", {"first": "1106", "second": "8188"}),
    ("eidolum_video_check", {"url": "https://youtu.be/dQw4w9WgXcQ"}),
]

_LINK = re.compile(r"^https://www\.eidolum\.com/([a-z][a-z-]*)/([A-Za-z0-9._-]+)$")


def _leaves(o: Any):
    if isinstance(o, dict):
        for v in o.values():
            yield from _leaves(v)
    elif isinstance(o, list):
        for v in o:
            yield from _leaves(v)
    elif o is not None and not isinstance(o, bool):
        yield o


def missing_from_text(out: dict[str, Any], text: str) -> list[str]:
    """Every value of the answer that the text does not carry."""
    gone = []
    for v in _leaves(out):
        if isinstance(v, str):
            m = _LINK.match(v)
            if m and (v in text or (m.group(2) in text and f"/{m.group(1)}/{{" in text)):
                continue
            if modeltext._cell(v) in text or v in text:
                continue
            gone.append(v)
        elif json.dumps(v) not in text:
            gone.append(repr(v))
    return gone


@pytest.mark.parametrize("tool,args", EVERY_TOOL)
async def test_every_answer_text_is_written_from_the_answer_and_loses_nothing(tool, args):
    api = FakeAPI()
    api.routes["/api/forecaster/1106/on-ticker/WAL"] = (200, fx("on_ticker"))
    r = await call(api, tool, args)
    out, text = r.structured_content, r.content[0].text
    if tool == "eidolum_portfolio_check":
        assert text == shape.portfolio_text(out)  # its own short lines (D5)
        return
    assert text == modeltext.render(out)
    assert missing_from_text(out, text) == []
    shape.assert_safe_text(text)
    # Never the SDK's indented JSON again.
    assert not text.lstrip().startswith("{") and '\n  "' not in text
    assert len(text.encode()) < len(json.dumps(out, indent=2).encode())


def test_a_list_of_rows_is_one_line_per_row_with_the_names_once():
    out = {
        "rows": [
            {"id": 1, "name": "A Bank", "source": "Wall St", "eidolum_url": "https://www.eidolum.com/forecaster/1"},
            {"id": 2, "name": "B | C", "source": "Wall St", "eidolum_url": "https://www.eidolum.com/forecaster/2"},
        ]
    }
    text = modeltext.render(out)
    assert text.split("\n") == [
        "rows (2 rows; every row: source=Wall St; links: eidolum_url: https://www.eidolum.com/forecaster/{id})",
        "id | name",
        "1 | A Bank",
        "2 | B / C",
    ]


def test_a_link_whose_id_is_not_a_column_becomes_the_id_with_the_pattern_once():
    out = {"calls": [
        {"ticker": "AAPL", "eidolum_url": "https://www.eidolum.com/prediction/781573"},
        {"ticker": "MSFT", "eidolum_url": "https://www.eidolum.com/prediction/781574"},
    ]}
    text = modeltext.render(out)
    assert "links: eidolum_url: https://www.eidolum.com/prediction/{call_id}" in text
    assert "ticker | call_id\nAAPL | 781573\nMSFT | 781574" in text


def test_a_sentence_several_rows_share_is_written_once_as_a_note():
    warn = "Only 7 up/down calls: not proven yet (a record needs 30)."
    out = {"rows": [{"n": 1, "w": warn}, {"n": 2, "w": None}, {"n": 3, "w": warn}]}
    text = modeltext.render(out)
    assert text.count(warn) == 1
    assert "[1] " + warn in text and "1 | [1]" in text and "3 | [1]" in text


def test_periods_read_as_one_table():
    out = {"accuracy": {
        "career": {"scored_calls": 74, "accuracy_pct": 70.9},
        "last_2_years": {"scored_calls": 65, "accuracy_pct": 76.2},
    }}
    assert modeltext.render(out).split("\n") == [
        "accuracy (2 rows)",
        "of | scored_calls | accuracy_pct",
        "career | 74 | 70.9",
        "last_2_years | 65 | 76.2",
    ]


def test_rows_inside_a_row_follow_it_indented():
    out = {"stocks": [{"ticker": "NVDA", "calls": [{"who": "A", "d": "up"}, {"who": "B", "d": "up"}]}]}
    text = modeltext.render(out)
    assert text.split("\n") == [
        "stocks (1 row)",
        "ticker",
        "NVDA",
        "  calls (2 rows; every row: d=up)",
        "  who",
        "  A",
        "  B",
    ]


def test_an_answer_over_20_kb_is_cut_evenly_and_says_how_to_get_the_rest():
    def row(i: int, j: int) -> dict:
        return {"ticker": f"T{i}{j}", "company": f"Company number {j} of bank {i}, a long enough name",
                "call_date": f"2026-12-{1 + j % 28:02d}"}

    out = {"forecasters": [{"name": f"Bank {i}", "calls": [row(i, j) for j in range(40)]} for i in range(10)]}
    full = modeltext.render(out, budget=10**9)
    assert len(full.encode()) > modeltext.MAX_TEXT_BYTES
    text = modeltext.render(out, "Ask about fewer forecasters.")
    assert len(text.encode()) <= modeltext.MAX_TEXT_BYTES
    cut = [line for line in text.split("\n") if "(first " in line]
    assert len(cut) == 10 and all(" of 40 rows" in line for line in cut)
    assert text.endswith("Ask about fewer forecasters.") and "Cut to fit: lists above show their first" in text
    # The sweep's check knows a cut text is still the answer's own text.
    assert modeltext.is_short_form(out, text) and not modeltext.is_short_form(out, text.replace("Bank 3", "Bank X"))
