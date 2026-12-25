"""scripts/fix_youtube_call_dates_2026_12_24.py: rule, groups, id-list lock."""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts import fix_youtube_call_dates_2026_12_24 as fx  # noqa: E402

PUB = datetime(2026, 11, 24, 14, 0)


def test_classify():
    assert fx.classify(datetime(2026, 12, 21, 9), PUB) == "later"      # 784071's shape
    assert fx.classify(datetime(2026, 11, 25, 20), PUB) is None        # within 36 h
    assert fx.classify(datetime(2026, 11, 1), PUB) == "earlier"        # held, not fixed
    assert fx.classify(None, PUB) is None
    assert fx.classify(datetime(2026, 12, 21), None) is None


def test_id_sha_ignores_order():
    assert fx.id_sha([3, 1, 2]) == fx.id_sha([1, 2, 3])
    assert fx.id_sha([1, 2]) != fx.id_sha([1, 2, 3])


def _row(i, kind, outcome="hit", visible=True, created=datetime(2026, 12, 22), has_13w=True):
    return {"id": i, "kind": kind, "outcome": outcome, "visible": visible, "has_13w": has_13w,
            "created_at": created, "stored_date": datetime(2026, 12, 22), "days_off": 27.0,
            "generating_model": None, "forecaster_id": 1, "forecaster": "A"}


def test_summarize_counts():
    rows = [_row(1, "later"), _row(2, "later", outcome="pending", visible=False, has_13w=False),
            _row(3, "later", created=datetime(2026, 6, 10)), _row(4, "earlier")]
    s = fx.summarize(rows, prev_ids={3})
    assert s["to_fix_later_than_video"] == 3
    assert s["held_earlier_than_video"] == 1
    assert s["scored"] == 2
    assert s["visible"] == 2 and s["visible_and_scored"] == 2
    assert s["with_13w_row"] == 2
    assert s["written_after_12_21_fix"] == 2
    assert s["written_in_june_2026"] == 1
    assert s["also_redated_on_12_21"] == 1
