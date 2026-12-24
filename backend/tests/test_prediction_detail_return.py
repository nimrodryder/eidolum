"""A forecaster call's page shows the call's own return (signed by direction,
from services.return_display) and never the raw actual_return field, whose
meaning depends on the call type. Live re-check 2026-12-23: call pages showed
no result at all.

Run with:
    cd backend
    python -m unittest tests.test_prediction_detail_return -v
"""
import os
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from routers import prediction_detail  # noqa: E402


def _pred(outcome="hit", direction="bullish"):
    return SimpleNamespace(
        id=102043, forecaster_id=7, ticker="PANW", direction=direction,
        target_price=380, entry_price=166.07, actual_return=999.0,
        window_days=90, context="", outcome=outcome,
        prediction_date=datetime(2024, 6, 21), evaluation_date=datetime(2024, 9, 19),
        source_url=None, source_type=None, source_timestamp_seconds=None,
        video_timestamp_sec=None, exact_quote=None, source_verbatim_quote=None,
        archive_url=None,
    )


class _Q:
    def __init__(self, obj):
        self.obj = obj

    def filter(self, *a, **k):
        return self

    def first(self):
        return self.obj

    def all(self):
        return []

    def scalar(self):
        return 0

    def __getattr__(self, name):  # order_by, limit, ... keep chaining
        return lambda *a, **k: self


class _DB:
    def __init__(self, pred):
        self.pred = pred

    def query(self, model, *a):
        name = getattr(model, "__name__", "")
        if name == "Prediction":
            return _Q(self.pred)
        if name == "Forecaster":
            return _Q(SimpleNamespace(name="A. Analyst", accuracy_score=50.0, total_predictions=40))
        return _Q(None)


def _call(pred):
    fn = getattr(prediction_detail.get_prediction_detail, "__wrapped__", prediction_detail.get_prediction_detail)
    return fn(request=None, prediction_id=pred.id, source="analyst", credentials=None, db=_DB(pred))


class CallReturnTest(unittest.TestCase):
    def test_scored_call_uses_display_helper_not_actual_return(self):
        with mock.patch("services.return_display.verified_true_return", return_value=18.19) as v:
            out = _call(_pred())
        self.assertEqual(out["call_return"], 18.19)
        self.assertIsNone(out["pct_change"])
        self.assertEqual(v.call_args.args[1:4], ("PANW", "bullish", 166.07))

    def test_open_call_has_no_return(self):
        with mock.patch("services.return_display.verified_true_return", return_value=5.0) as v:
            out = _call(_pred(outcome="pending"))
        self.assertIsNone(out["call_return"])
        v.assert_not_called()

    def test_unconfirmed_entry_shows_nothing(self):
        with mock.patch("services.return_display.verified_true_return", return_value=None):
            out = _call(_pred())
        self.assertIsNone(out["call_return"])
        self.assertIsNone(out["pct_change"])


class _SeqDB(_DB):
    """First Prediction query finds nothing (the copy is hidden), the next
    one returns the kept row."""
    def __init__(self, preds):
        self.preds = list(preds)

    def query(self, model, *a):
        if getattr(model, "__name__", "") == "Prediction":
            return _Q(self.preds.pop(0) if self.preds else None)
        return super().query(model, *a)


def _call_db(db, pid):
    fn = getattr(prediction_detail.get_prediction_detail, "__wrapped__", prediction_detail.get_prediction_detail)
    return fn(request=None, prediction_id=pid, source="analyst", credentials=None, db=db)


class HiddenCopyTest(unittest.TestCase):
    def test_hidden_copy_opens_the_kept_row(self):
        kept = _pred()
        with mock.patch.object(prediction_detail, "_kept_row_of_copy", return_value=kept.id), \
             mock.patch("services.return_display.verified_true_return", return_value=1.0):
            out = _call_db(_SeqDB([None, kept]), 555)
        self.assertEqual(out["id"], kept.id)
        self.assertEqual(out["shown_instead_of"], 555)

    def test_hidden_row_that_is_not_a_copy_stays_not_found(self):
        from fastapi import HTTPException
        with mock.patch.object(prediction_detail, "_kept_row_of_copy", return_value=None):
            with self.assertRaises(HTTPException):
                _call_db(_SeqDB([None]), 555)

    def test_kept_row_hidden_too_stays_not_found(self):
        from fastapi import HTTPException
        with mock.patch.object(prediction_detail, "_kept_row_of_copy", return_value=9):
            with self.assertRaises(HTTPException):
                _call_db(_SeqDB([None, None]), 555)

    def test_lookup_off_until_switch_is_on(self):
        from routers import _prediction_filters as pf
        with mock.patch.object(pf, "HIDE_DUPLICATE_COPIES", False):
            self.assertIsNone(prediction_detail._kept_row_of_copy(object(), 555))

    def test_visible_row_has_no_note(self):
        with mock.patch("services.return_display.verified_true_return", return_value=1.0):
            out = _call(_pred())
        self.assertIsNone(out["shown_instead_of"])


if __name__ == "__main__":
    unittest.main()
