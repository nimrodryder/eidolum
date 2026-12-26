"""The daily sweep (jobs/evaluator.sweep_stuck_predictions) scores calls that
are 7+ days past their date. It must price them at the close of the exit day
from the stored history, never at today's live quote (bug found 2026-12-26)."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import jobs.evaluator as ev
import jobs.historical_evaluator as he


class _Q:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *a, **k):
        return self

    def all(self):
        return self.rows


class _DB:
    def __init__(self, rows):
        self.rows = rows
        self.commits = 0

    def query(self, *a, **k):
        return _Q(self.rows)

    def commit(self):
        self.commits += 1

    def execute(self, *a, **k):
        raise AssertionError("no SQL expected")


def _call(**kw):
    now = datetime.utcnow()
    d = dict(id=1, ticker="ABC", direction="bullish", target_price=120.0, entry_price=100.0,
             prediction_date=now - timedelta(days=60), evaluation_date=now - timedelta(days=20),
             window_days=30, outcome="pending", prediction_category="ticker_call", source_type="article",
             actual_return=None, alpha=None, sp500_return=None, evaluated_at=None, forecaster_id=7,
             evaluation_deferred=False)
    d.update(kw)
    return SimpleNamespace(**d)


@pytest.fixture
def patched(monkeypatch):
    seen = {"spy": []}
    monkeypatch.setattr("feature_flags.is_x_evaluation_enabled", lambda db: True)
    monkeypatch.setattr("utils.recalculate_forecaster_stats", lambda fid, db: None)

    def spy(start, end):
        seen["spy"].append((start, end))
        return 1.0
    monkeypatch.setattr(he, "_calc_spy_return", spy)

    def live(_t):
        raise AssertionError("live quote used by the sweep")
    monkeypatch.setattr(ev, "get_current_price", live)
    return seen


def _history(p, exit_close, extra=None):
    d = {str(p.prediction_date.date()): 100.0, str(p.evaluation_date.date()): exit_close}
    d.update(extra or {})
    return d


def test_exit_is_the_exit_day_close_not_today(monkeypatch, patched):
    monkeypatch.delenv("SWEEP_EXIT_FROM_BARS", raising=False)
    p = _call()
    # exit day close 121 (hit); today's price would be 90 (miss)
    monkeypatch.setattr(he, "_fetch_history", lambda t, s, e, **k: _history(p, 121.0, {"_current": 90.0}))
    ev.sweep_stuck_predictions(_DB([p]))
    assert p.outcome == "hit"
    assert p.actual_return == pytest.approx(21.0)
    # S&P compared over the call's own window, not up to today
    assert patched["spy"][-1] == (p.prediction_date, p.evaluation_date)


def test_no_bar_near_exit_day_goes_no_data_not_live(monkeypatch, patched):
    monkeypatch.delenv("SWEEP_EXIT_FROM_BARS", raising=False)
    p = _call()
    far = str((p.evaluation_date + timedelta(days=12)).date())
    monkeypatch.setattr(he, "_fetch_history", lambda t, s, e, **k: {str(p.prediction_date.date()): 100.0,
                                                                     far: 130.0, "_current": 131.0})
    ev.sweep_stuck_predictions(_DB([p]))
    assert p.outcome == "no_data"


def test_nearest_bar_within_five_days_is_used(monkeypatch, patched):
    monkeypatch.delenv("SWEEP_EXIT_FROM_BARS", raising=False)
    p = _call(direction="bearish", target_price=80.0)
    near = str((p.evaluation_date - timedelta(days=2)).date())
    monkeypatch.setattr(he, "_fetch_history", lambda t, s, e, **k: {str(p.prediction_date.date()): 100.0,
                                                                     near: 79.0})
    ev.sweep_stuck_predictions(_DB([p]))
    assert p.outcome == "hit"
    assert p.actual_return == pytest.approx(21.0)


def test_switch_off_restores_live_quote(monkeypatch, patched):
    monkeypatch.setenv("SWEEP_EXIT_FROM_BARS", "off")
    p = _call()
    monkeypatch.setattr(he, "_fetch_history", lambda t, s, e, **k: _history(p, 121.0))
    monkeypatch.setattr(ev, "get_current_price", lambda t: 90.0)
    ev.sweep_stuck_predictions(_DB([p]))
    assert p.outcome == "miss"
    assert patched["spy"][-1][1] != p.evaluation_date
