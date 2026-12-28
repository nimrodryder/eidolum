"""Rows labelled "being re-checked" say so on the single-call page too (12-27).

The list badge (PredictionBadge) shows "Being re-checked" for any reason that
starts with "rechecking", but the call page fell through to the generic
"NOT SCORED / could not be checked" card for outcome 'unresolved'. Found by the
full live re-check after the 81-row target/date write (16 rows).
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"


def test_call_page_has_a_rechecking_card_before_not_scored():
    src = (ROOT / "pages" / "PredictionView.jsx").read_text()
    assert re.search(r"evaluation_deferred_reason \|\| ''\)\.startsWith\('rechecking'\)", src)
    i_card = src.index("BEING RE-CHECKED")
    i_not = src.index("NOT SCORED")
    assert i_card < i_not
    # the generic card is skipped for rechecking rows
    assert "!KNOWN_OUTCOMES.has(data.outcome) && !isRechecking" in src


def test_badge_matches_every_rechecking_code():
    src = (ROOT / "components" / "PredictionBadge.jsx").read_text()
    assert "startsWith('rechecking')" in src
    assert "against the full video" not in src  # not only video re-checks now


def test_detail_api_sends_the_reason():
    api = (ROOT.parents[1] / "backend" / "routers" / "prediction_detail.py").read_text()
    assert '"evaluation_deferred_reason"' in api and '"evaluation_deferred"' in api
