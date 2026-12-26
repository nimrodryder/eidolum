"""The scorer waits until the exit-day close is in price_bars (26 Dec 2026).

Before: a call became due at midnight UTC of its evaluation date, so a run on
that day scored it before the close and read another day's price.
"""
from datetime import date, datetime

from jobs.historical_evaluator import due_cutoff, exit_ready_at


def _due(eval_day, now):
    return datetime.combine(eval_day, datetime.min.time()) < due_cutoff(now)


def test_trading_day_waits_for_next_morning():
    assert exit_ready_at(date(2026, 12, 16)) == datetime(2026, 12, 17, 4, 0)
    assert not _due(date(2026, 12, 16), datetime(2026, 12, 16, 20, 15, 12))  # the old early score
    assert not _due(date(2026, 12, 16), datetime(2026, 12, 17, 3, 59))
    assert _due(date(2026, 12, 16), datetime(2026, 12, 17, 4, 0))


def test_weekend_and_holiday_use_next_trading_close():
    assert exit_ready_at(date(2026, 12, 19)) == datetime(2026, 12, 22, 4, 0)  # Sat -> Mon close
    assert exit_ready_at(date(2026, 12, 25)) == datetime(2026, 12, 29, 4, 0)  # Christmas -> Mon 28
    assert not _due(date(2026, 12, 19), datetime(2026, 12, 21, 23, 0))
    assert _due(date(2026, 12, 19), datetime(2026, 12, 22, 4, 0))


def test_old_calls_stay_due():
    assert _due(date(2026, 11, 2), datetime(2026, 12, 26, 1, 0))


def test_switch_off_restores_midnight_rule(monkeypatch):
    monkeypatch.setenv("SCORE_WAIT_FOR_CLOSE", "off")
    now = datetime(2026, 12, 16, 20, 15)
    assert due_cutoff(now) == now
    assert _due(date(2026, 12, 16), now)


from jobs.historical_evaluator import exit_bar_ok, not_ready  # noqa: E402


def test_exit_bar_must_be_the_exit_days_own_close_while_recent():
    now = datetime(2026, 12, 18, 6, 0)
    # Wed 16 Dec missing, Tue 15 present: wait (old rule took the 15th)
    assert not exit_bar_ok({"2026-12-15": 10.0}, datetime(2026, 12, 16), now)
    assert not exit_bar_ok({"_current": 10.0}, datetime(2026, 12, 16), now)
    assert exit_bar_ok({"2026-12-16": 10.0}, datetime(2026, 12, 16), now)
    # Saturday: Friday's or Monday's close is the exit day's own
    assert exit_bar_ok({"2026-12-18": 10.0}, datetime(2026, 12, 19), datetime(2026, 12, 22, 5, 0))
    # after the grace period the old nearest-bar rule applies again
    assert exit_bar_ok({"2026-12-15": 10.0}, datetime(2026, 12, 16), datetime(2026, 12, 23, 6, 0))


def test_conditional_and_regime_wait_for_close(monkeypatch):
    assert not_ready(datetime(2026, 12, 16), datetime(2026, 12, 16, 20, 15))
    assert not not_ready(datetime(2026, 12, 16), datetime(2026, 12, 17, 4, 0))
    monkeypatch.setenv("SCORE_WAIT_FOR_CLOSE", "off")
    assert not not_ready(datetime(2026, 12, 16), datetime(2026, 12, 16, 20, 15))
    assert exit_bar_ok({"2026-12-15": 10.0}, datetime(2026, 12, 16), datetime(2026, 12, 18))
