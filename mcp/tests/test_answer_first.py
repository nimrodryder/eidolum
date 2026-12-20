"""G4: every person and stock answer starts with its result in one sentence.

"answer" is the first field; any accuracy % in it says once that a close call counts
half; a small sample says so; no advice words."""

from __future__ import annotations

import re

from eidolum_mcp import shape
from tests.test_tools import FakeAPI, _nvda_body, call, data

ADVICE = re.compile(r"\b(buy|sell|should|recommend|invest in)\b", re.I)


def _check(out: dict) -> str:
    assert list(out)[0] == "answer", list(out)[:3]
    line = out["answer"]
    assert isinstance(line, str) and line.endswith(".")
    if "% accuracy" in line:  # an accuracy %, not "% said up"
        assert line.count("counts half") == 1, line
    assert not ADVICE.search(line), line
    return line


async def test_profile_answer_first():
    out = data(await call(FakeAPI(), "eidolum_get_forecaster", {"forecaster": "1106"}))
    line = _check(out)
    assert line.startswith("Nathan Race: 81.4% accuracy on 51 checked calls (40 right, 3 close, 8 wrong; a close call counts half)")


async def test_check_call_answer_first():
    out = data(await call(FakeAPI(), "eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"}))
    line = _check(out)
    assert "12 checked calls" in line and "(70.8% accuracy; a close call counts half)" in line


async def test_ticker_answer_first_names_the_best_record():
    api = FakeAPI({"/api/asset/NVDA/consensus": (200, _nvda_body())})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "NVDA"}))
    line = _check(out)
    assert line.startswith("NVDA: ") and "best record on it:" in line


def test_small_sample_says_so():
    out = {
        "ticker": "ZZ", "call_counts": {"total": 12, "up_pct": 50.0},
        "most_accurate_on_this_ticker": [
            {"name": "A B", "firm": "F", "source": "Wall St", "scored_calls_on_this_ticker": 3,
             "right": 2, "accuracy_pct": 66.7},
        ],
    }
    line = shape.first_line(out)
    assert "not proven yet" in line


def test_half_note_goes_next_to_the_numbers():
    assert shape._pct_note("X has 4 calls: 3 right (75.0% accuracy)") == (
        "X has 4 calls: 3 right (75.0% accuracy; a close call counts half)."
    )
    assert shape._pct_note("No percent here.") == "No percent here."
    assert shape._pct_note("Accuracy: A 70%, B 60%") == "Accuracy: A 70%, B 60% (a close call counts half)."


def test_boards_and_overview_get_no_answer_field():
    for out in ({"leaderboard": [], "board": "x"}, {"forecasters_tracked": 1, "calls_tracked": 2}):
        assert "answer" not in shape.with_answer(out)
