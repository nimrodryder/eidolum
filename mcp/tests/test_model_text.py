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

from eidolum_mcp import hosting, modeltext, shape, tight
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


def missing_from_text(out: dict[str, Any], text: str, links: bool | None = None) -> list[str]:
    """Every value of the answer that the text does not carry. With site
    links off (CR3) links to the website are left out on purpose."""
    links = hosting.site_links_on() if links is None else links
    gone = []
    for v in _leaves(out):
        if isinstance(v, str):
            if not links and modeltext._site_link(v):
                continue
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
    # CR3: with the site dark (switch off, the default) no link, no pattern.
    assert "www.eidolum.com" not in text and "links:" not in text


@pytest.mark.parametrize("tool,args", EVERY_TOOL)
async def test_with_site_links_on_the_text_keeps_every_link_as_id_and_pattern(tool, args, monkeypatch):
    monkeypatch.setenv("EIDOLUM_SITE_LINKS", "on")
    api = FakeAPI()
    api.routes["/api/forecaster/1106/on-ticker/WAL"] = (200, fx("on_ticker"))
    r = await call(api, tool, args)
    out, text = r.structured_content, r.content[0].text
    if tool == "eidolum_portfolio_check":
        assert text == shape.portfolio_text(out) and "Stock pages: https://www.eidolum.com/asset/" in text
        return
    assert text == modeltext.render(out, links=True)
    assert missing_from_text(out, text, links=True) == []


def test_with_site_links_off_a_column_kept_only_for_the_link_goes():
    out = {"calls": [
        {"ticker": "AAPL", "who": "A", "eidolum_url": "https://www.eidolum.com/prediction/781573"},
        {"ticker": "MSFT", "who": "B", "eidolum_url": "https://www.eidolum.com/prediction/781574"},
    ], "board": {"name": "x", "eidolum_url": "https://www.eidolum.com/leaderboard?sector=Tech"},
       "by": [{"name": "A", "eidolum_url": "https://www.eidolum.com/forecaster/7"},
              {"name": "B", "eidolum_url": "https://www.eidolum.com/forecaster/8"}]}
    text = modeltext.render(out, links=False)
    assert "781573" not in text and "eidolum" not in text
    assert "ticker | who\nAAPL | A\nMSFT | B" in text
    assert "board: name=x" in text
    # A forecaster id stays: tools take it.
    assert "name | forecaster_id\nA | 7\nB | 8" in text
    assert modeltext.is_short_form(out, text) and modeltext.is_short_form(out, modeltext.render(out, links=True))


def test_a_list_of_rows_is_one_line_per_row_with_the_names_once():
    out = {
        "rows": [
            {"id": 1, "name": "A Bank", "source": "Wall St", "eidolum_url": "https://www.eidolum.com/forecaster/1"},
            {"id": 2, "name": "B | C", "source": "Wall St", "eidolum_url": "https://www.eidolum.com/forecaster/2"},
        ]
    }
    text = modeltext.render(out, links=True)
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
    text = modeltext.render(out, links=True)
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


# ── CR4: the "tight" standing sentences, behind a switch ────────────────────


def _standing_hits(o: Any, hits: set[str]) -> None:
    for v in _leaves(o):
        if isinstance(v, str) and tight.short(v) is not None:
            hits.add(v)


@pytest.mark.parametrize("tool,args", EVERY_TOOL)
async def test_tight_text_keeps_every_value_but_the_standing_sentences_shorter(tool, args, monkeypatch):
    monkeypatch.setenv("EIDOLUM_STANDING_TEXT", "tight")
    api = FakeAPI()
    api.routes["/api/forecaster/1106/on-ticker/WAL"] = (200, fx("on_ticker"))
    r = await call(api, tool, args)
    out, text = r.structured_content, r.content[0].text
    if tool == "eidolum_portfolio_check":
        assert text == shape.portfolio_text(out)  # its own lines (D5), no switch
        return
    assert text == modeltext.render(out, standing="tight") == modeltext.render(tight.apply(out), standing="full")
    hits: set[str] = set()
    _standing_hits(out, hits)
    for full in hits:
        assert full not in text or tight.short(full) == full
        assert tight.short(full) in text
    assert missing_from_text(tight.apply(out), text) == []
    if "note" in out:
        assert shape.DISCLAIMER in text  # word for word
    assert modeltext.is_short_form(out, text)


def test_tight_sentences_are_about_half_and_keep_the_fixed_ones_word_for_word():
    fulls = list(tight.FIXED)
    full_len = sum(len(f) for f in fulls)
    tight_len = sum(len(tight.FIXED[f]) for f in fulls)
    assert tight_len <= 0.5 * full_len, (tight_len, full_len)
    # The close-call rule of accuracy stays as it is, wherever it is said.
    assert tight.FIXED[shape.HOW_TO_READ["accuracy"]] == shape.HOW_TO_READ["accuracy"]
    assert "Accuracy: right = 1, close = 1/2, wrong = 0 over calls checked in the period." in (
        tight.FIXED[shape.SHOWDOWN_HOW_TO_READ])
    assert shape.DISCLAIMER not in tight.FIXED
    for t in tight.FIXED.values():
        shape.assert_safe_text(t)
    # The guard sentences survive: not a forecast, no picks.
    assert "Not a forecast" in tight.FIXED[shape.DECIDED_SOON_HOW_TO_READ]
    assert "Not a forecast" in tight.FIXED[shape.PORTFOLIO_HOW_TO_READ]
    top = tight.short(shape.TOP_NOW_HOW_TO_READ.format(days=30))
    assert top and "not what to buy" in top and "last 30 days" in top
    assert len(top) <= 0.6 * len(shape.TOP_NOW_HOW_TO_READ)


def test_numbered_standing_sentences_keep_their_numbers():
    full = shape.TOP_NOW_HOW_CHOSEN.format(n=25, up=20, checked=30, days=90)
    t = tight.short(full)
    assert t and "25 highest" in t and "20+ up calls" in t and "30+ checked" in t and "last 90 days" in t
    assert tight.short(shape.TOP_RANKED_HOW_CHOSEN.format(up=20)).count("20+") == 1
    assert tight.short("Some other sentence.") is None


async def test_every_tight_sentence_is_one_some_answer_really_carries():
    """Catches a full sentence edited in shape.py but not here (the tight
    form would then silently never be used)."""
    hits: set[str] = set()
    api = FakeAPI()
    api.routes["/api/forecaster/1106/on-ticker/WAL"] = (200, fx("on_ticker"))
    for tool, args in EVERY_TOOL + [("eidolum_ticker_calls", {"ticker": "NVDA"})]:
        r = await call(api, tool, args)
        if not r.is_error:
            _standing_hits(r.structured_content, hits)
    for full in tight.FIXED:
        assert full in hits or full == shape.PROVEN_RECORD or any(full in h for h in hits), full[:60]
