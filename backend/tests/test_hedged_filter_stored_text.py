"""The board filter (hedged_filter_sql) must treat a YouTube call with no
second the same way as yt_visible_filter: hidden, unless it was read from a
stored transcript (source_timestamp_method 'stored_text')."""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import _prediction_filters as pf  # noqa: E402
from services.prediction_visibility import yt_visible_filter  # noqa: E402


def test_board_filter_uses_the_visible_rule():
    if not pf.HIDE_YT_NO_TIMESTAMP:
        return
    clause = pf.hedged_filter_sql("p")
    assert yt_visible_filter("p") in clause
    assert "'stored_text'" in clause


def test_stored_text_row_passes_plain_null_second_row_does_not():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE p (id INT, source_type TEXT, "
                "source_timestamp_seconds INT, source_timestamp_method TEXT)")
    con.executemany("INSERT INTO p VALUES (?,?,?,?)", [
        (1, "youtube", None, "stored_text"),   # stored-transcript call: shown
        (2, "youtube", None, None),            # legacy row, no second: hidden
        (3, "youtube", 125, "direct"),         # has a second: shown
        (4, "x", None, None),                  # not YouTube: shown
    ])
    ids = [r[0] for r in con.execute(
        "SELECT id FROM p WHERE " + yt_visible_filter("p") + " ORDER BY id")]
    assert ids == [1, 3, 4]
