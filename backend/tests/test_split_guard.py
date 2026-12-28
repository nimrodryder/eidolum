"""Split guard for the scorers (services/split_guard, 28 Dec 2026).

Neither scorer knew about splits: a call whose window crosses a split was
scored on two share scales (ALIT 147709: 1-for-20 on 2026-06-30, stored
"right +200" for a stock that fell 73%)."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from services import split_guard as sg


def _bars(start, closes):
    """{date_str: close} on consecutive weekdays from start."""
    out, d = {}, start
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out[d.isoformat()] = c
        d += timedelta(days=1)
    return out


def _day(bars, i):
    return date.fromisoformat(sorted(bars)[i])


# ALIT-like: 10 -> 0.6 over the window, 1-for-20 on bar 30 (price x20 that day)
ALIT = _bars(date(2026, 6, 1), [10 - 0.3 * i for i in range(30)] + [(10 - 0.3 * 29) * 20 * 0.98] + [25.0] * 20)
SPLIT_DAY = _day(ALIT, 30)


def test_listed_raw_split_puts_the_exit_on_the_call_scale():
    g = sg.check(ALIT, _day(ALIT, 0), _day(ALIT, 50), [(SPLIT_DAY, 0.05)])
    assert g.action == "score"
    assert g.factor == pytest.approx(0.05)
    # 12.0 traded after the split = 0.60 at the call's scale: a 94% fall, not +20%
    assert (12.0 * g.factor - 10) / 10 * 100 == pytest.approx(-94.0)


def test_unlisted_split_sized_jump_holds_the_call():
    g = sg.check(ALIT, _day(ALIT, 0), _day(ALIT, 50), [])
    assert g.hold
    assert g.reason.startswith("rechecking_split:unlisted_jump:" + SPLIT_DAY.isoformat())


def test_a_cleared_jump_is_scored_as_it_stands():
    g = sg.check(ALIT, _day(ALIT, 0), _day(ALIT, 50), [], cleared=[SPLIT_DAY])
    assert g.action == "score" and g.factor == 1.0


def test_real_news_move_under_the_line_is_not_held():
    # XAIR 2026-01-13: about x2.5 on a sale, no split
    b = _bars(date(2026, 1, 2), [1.0] * 10 + [2.5] * 10)
    assert sg.check(b, _day(b, 0), _day(b, 19), []).action == "score"


def test_forward_split_unlisted_is_held_and_listed_is_scaled():
    b = _bars(date(2026, 3, 2), [100.0] * 10 + [50.5] * 10)      # 2-for-1
    assert sg.check(b, _day(b, 0), _day(b, 19), []).hold
    g = sg.check(b, _day(b, 0), _day(b, 19), [(_day(b, 10), 2.0)])
    assert g.action == "score" and g.factor == pytest.approx(2.0)


def test_listed_split_with_no_bar_after_it_yet_is_held_then_released():
    b = _bars(date(2026, 12, 1), [3.0] * 20)
    last = _day(b, 19)
    split = last + timedelta(days=1)
    # exit = split day, only a live quote: the bars cannot place the split
    g = sg.check(b, _day(b, 0), split, [(split, 1 / 6)], exit_price=17.5)
    assert g.hold and "listed_split_unclear" in g.reason
    # next day the bar is in (x6 on the split day): scored at the call scale
    b2 = dict(b)
    b2[split.isoformat()] = 17.5
    g2 = sg.check(b2, _day(b, 0), split, [(split, 1 / 6)])
    assert g2.action == "score" and g2.factor == pytest.approx(1 / 6)


def test_a_split_on_the_quote_day_is_seen_through_the_quote():
    b = _bars(date(2026, 12, 1), [3.0] * 20)
    exit_day = _day(b, 19) + timedelta(days=1)
    g = sg.check(b, _day(b, 0), exit_day, [], exit_price=18.0)       # x6 overnight
    assert g.hold and "(quote)" in g.reason
    assert sg.check(b, _day(b, 0), exit_day, [], exit_price=3.1).action == "score"


def test_listed_split_already_adjusted_in_the_bars_changes_nothing():
    b = _bars(date(2026, 3, 2), [50.0] * 20)
    g = sg.check(b, _day(b, 0), _day(b, 19), [(_day(b, 10), 2.0)])
    assert g.action == "score" and g.factor == 1.0


def test_splits_outside_the_window_are_ignored():
    g = sg.check(ALIT, _day(ALIT, 31), _day(ALIT, 50), [(SPLIT_DAY, 0.05)])
    assert g.action == "score" and g.factor == 1.0


def test_kill_switch(monkeypatch):
    monkeypatch.setenv("SPLIT_GUARD", "off")
    assert sg.guard("ALIT", ALIT, _day(ALIT, 0), _day(ALIT, 50)).action == "score"


def test_unreadable_split_table_scores_as_before(monkeypatch):
    monkeypatch.delenv("SPLIT_GUARD", raising=False)
    sg._cache.clear()

    def boom(_t):
        raise RuntimeError("db down")
    monkeypatch.setattr(sg, "_load", boom)
    assert sg.guard("ALIT", ALIT, _day(ALIT, 0), _day(ALIT, 50)).action == "score"


# ---------------------------------------------------------------- scorers

def _preload(monkeypatch, tk, listed=(), cleared=()):
    import time
    monkeypatch.delenv("SPLIT_GUARD", raising=False)
    sg._cache.clear()
    sg._cache[tk] = (time.time(), list(listed), set(cleared))


def _call(**kw):
    d = dict(id=1, ticker="ALIT", direction="bullish", target_price=None, entry_price=10.0,
             prediction_date=datetime.combine(_day(ALIT, 0), datetime.min.time()),
             evaluation_date=datetime.combine(_day(ALIT, 50), datetime.min.time()),
             window_days=70, outcome="pending", prediction_category="ticker_call", source_type="article",
             actual_return=None, alpha=None, sp500_return=None, evaluated_at=None, forecaster_id=7,
             evaluation_deferred=False, evaluation_deferred_reason=None)
    d.update(kw)
    return SimpleNamespace(**d)


@pytest.fixture
def ev_patched(monkeypatch):
    import jobs.evaluator as ev
    import jobs.historical_evaluator as he
    monkeypatch.setattr(he, "_fetch_history", lambda t, s, e, **k: dict(ALIT))
    monkeypatch.setattr(he, "_calc_spy_return", lambda a, b: 1.0)
    return ev


def test_evaluator_scores_across_a_listed_split_at_the_call_scale(monkeypatch, ev_patched):
    _preload(monkeypatch, "ALIT", listed=[(SPLIT_DAY, 0.05)])
    p = _call()
    exit_dt = p.evaluation_date
    assert ev_patched._evaluate_prediction(p, 12.0, datetime(2027, 1, 5), spy_end=exit_dt)
    assert p.outcome == "miss"
    assert p.actual_return == pytest.approx(-94.0)


def test_evaluator_holds_on_an_unlisted_jump(monkeypatch, ev_patched):
    _preload(monkeypatch, "ALIT")
    p = _call()
    assert ev_patched._evaluate_prediction(p, 12.0, datetime(2027, 1, 5), spy_end=p.evaluation_date) is False
    assert p.outcome == "pending"
    assert p.evaluation_deferred is True
    assert p.evaluation_deferred_reason.startswith("rechecking_split:unlisted_jump")


def test_evaluator_without_the_guard_would_store_a_hit(monkeypatch, ev_patched):
    """The fault the guard fixes, kept visible: switched off, the same call is 'hit'."""
    monkeypatch.setenv("SPLIT_GUARD", "off")
    p = _call()
    assert ev_patched._evaluate_prediction(p, 12.0, datetime(2027, 1, 5), spy_end=p.evaluation_date)
    assert p.outcome == "hit"


def test_the_hold_reason_reads_as_being_rechecked():
    # prediction_detail / prediction_visibility treat reasons starting with
    # "rechecking" as Being re-checked, counted nowhere
    assert sg.HOLD_PREFIX.startswith("rechecking")


class _FakeDB:
    def __init__(self, rows):
        self.rows, self.sql, self.commits = rows, [], 0

    def execute(self, stmt, params=None):
        self.sql.append((str(stmt), params))
        return SimpleNamespace(fetchall=lambda: self.rows)

    def commit(self):
        self.commits += 1


def test_release_lifts_holds_whose_cause_is_gone(monkeypatch):
    import time
    monkeypatch.delenv("SPLIT_GUARD", raising=False)
    rows = [(1, "ALIT", _day(ALIT, 0), _day(ALIT, 50), 70)]
    db = _FakeDB(rows)

    def load(tks):
        sg._cache["ALIT"] = (time.time(), [(SPLIT_DAY, 0.05)], set())     # the split row was added
    monkeypatch.setattr(sg, "_load", load)
    out = sg.release_held(db, fetch_history=lambda t, s, e: dict(ALIT))
    assert out == {"held_before": 1, "released": 1, "still_held": 0}
    assert any("evaluation_deferred = FALSE" in s for s, _ in db.sql) and db.commits == 1


def test_release_keeps_holds_whose_cause_is_still_there(monkeypatch):
    import time
    monkeypatch.delenv("SPLIT_GUARD", raising=False)
    db = _FakeDB([(1, "ALIT", _day(ALIT, 0), _day(ALIT, 50), 70)])
    monkeypatch.setattr(sg, "_load", lambda tks: sg._cache.__setitem__("ALIT", (time.time(), [], set())))
    out = sg.release_held(db, fetch_history=lambda t, s, e: dict(ALIT))
    assert out["released"] == 0 and out["still_held"] == 1 and db.commits == 0
