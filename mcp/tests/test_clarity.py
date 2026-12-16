"""Clearer words on the cards and answers (2026-12-16 clarity review).

Nimrod picked "wording + bug": no ranking rule changes, only what a reader
sees. Each test names the live case it comes from.
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from eidolum_mcp import shape
from eidolum_mcp.card import CARD_HTML
from tests.test_tools import FakeAPI, call, data


def test_accuracy_list_says_it_counts_all_years():
    # Live: the Energy accuracy list was topped by FirstEnergy Capital (last call 2015)
    # with nothing on the card saying the list spans every year.
    import asyncio

    out = data(asyncio.run(call(FakeAPI(), "eidolum_leaderboard", {"sector": "Energy", "sort": "accuracy"})))
    assert out["ranked_on"] == "accuracy"
    assert "all years on record" in out["covers"]
    # The card no longer says "All years" (Nimrod, 2026-12-16); each old row
    # says when that forecaster last called.
    assert 'bits.push("last call " + b.last_call_date.slice(0, 4))' in CARD_HTML


def test_return_board_has_no_all_years_note():
    import asyncio

    from tests.test_tools import _board_api

    out = data(asyncio.run(call(_board_api([]), "eidolum_leaderboard", {})))
    assert out["ranked_on"] != "accuracy" and "covers" not in out


def test_accuracy_instead_of_gain_says_why():
    # Live: "accuracy (the market-beating ranking was not available for this view)".
    rows = [{"accuracy_pct": 60.0}]
    assert "too few calls" in shape.leaderboard_ranking(rows, "default")
    fell = [{"accuracy_pct": 60.0, "ranked_by": "accuracy_fallback"}]
    assert "being rebuilt" in shape.leaderboard_ranking(fell, "default")
    assert "not available for this view" not in shape.leaderboard_ranking(rows, "default")


def test_stock_card_in_plain_words():
    # Live AAPL card: "(10+ checked calls each; who called it in the last year first)",
    # "1 from YouTube or X ranks above this list (names in the reply)."
    assert "Most right Wall St forecasters on" not in CARD_HTML
    assert "names in the reply" not in CARD_HTML
    assert "All small samples: under 30 checked calls each" not in CARD_HTML
    assert '"Wall St analysts most often right on " + t' in CARD_HTML


def test_error_tips_fit_the_error():
    # Live: a bad sector got "Try a full name or a ticker such as NVDA, or ask again."
    assert "Try a full name or a ticker such as NVDA, or ask again." not in CARD_HTML
    assert "function errorTip(why)" in CARD_HTML


def test_small_wording_bugs():
    # Live: "1 results", "Dec 15, 2026 to Dec 15, 2026", "too few calls to compare ahead",
    # "Checked Dec 16" under a period ending Dec 15.
    assert 'what.replace(/s\\b/, "")' in CARD_HTML
    assert "function fromTo(a, b)" in CARD_HTML and "span(" not in CARD_HTML
    assert "if (/too few|not available/i.test(v)) return what" in CARD_HTML
    assert "function recentEnd(per, d)" in CARD_HTML


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_card_helpers_behave():
    script = CARD_HTML[CARD_HTML.index("<script>") + 8:CARD_HTML.index("</script>")]
    helpers = "".join(
        script[script.index(f"function {name}("):].split("\n  }\n")[0] + "\n  }\n"
        if "\n" in script[script.index(f"function {name}("):].split(";\n")[0]
        else script[script.index(f"function {name}("):].split("\n")[0] + "\n"
        for name in ("fromTo", "errorTip")
    )
    js = helpers + """
    var out = [fromTo("Dec 15", "Dec 15"), fromTo("Dec 9", "Dec 15"),
      errorTip("Unknown sector 'x'. Use one of: Technology."),
      errorTip("Unknown sector 'x'."),
      errorTip("No forecaster 'nobody'."),
      errorTip("Eidolum has no calls on 'ZZZZQ'."),
      errorTip("Eidolum returned HTTP 504."),
      errorTip("This summary is still being built. Try again in a minute."),
      errorTip("Both names point to the same forecaster."),
      errorTip("The start date must not be after the end date.")];
    console.log(JSON.stringify(out));
    """
    got = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    import json

    assert json.loads(got) == [
        "Dec 15", "Dec 9 to Dec 15",
        None,
        "Try a sector such as Technology, Healthcare or Energy.",
        "Try the full name, or the firm’s name.",
        "Try a US ticker such as NVDA.",
        "Ask again in a minute.",
        None,
        "Ask about two different forecasters.",
        "Try a year such as 2025, or a start and an end date.",
    ]
