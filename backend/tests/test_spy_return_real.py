"""The S&P 500 figure beside each call must come from real SPY closes.

Until 2026-12 jobs.historical_evaluator._calc_spy_return returned a fixed
~10%/year estimate for every window (0.038% a day), so every call's
"S&P 500 same period" and "beat the S&P 500 by" lines, the follow email and
forecasters.alpha compared calls with a made-up index. These tests fail if
the index return goes back to being a function of the number of days only.
"""
import json
import os
import re
from datetime import date, datetime

import pytest

import jobs.historical_evaluator as he


def _series(points):
    return {d: float(v) for d, v in points.items()}


@pytest.fixture
def fake_spy(monkeypatch):
    spy = _series({
        "2022-01-03": 477.7, "2022-06-30": 377.3, "2022-12-30": 382.4,
        "2023-01-03": 380.8, "2023-06-30": 443.3, "2023-12-29": 475.3,
    })
    calls = []

    def fake_fetch(ticker, start, end, force_equity=False):
        calls.append(ticker)
        return spy if ticker == "SPY" else {}

    monkeypatch.setattr(he, "_fetch_history", fake_fetch)
    return calls


def test_return_is_the_real_price_ratio(fake_spy):
    assert he._calc_spy_return(date(2022, 1, 3), date(2022, 6, 30)) == round((377.3 / 477.7 - 1) * 100, 2)
    assert fake_spy == ["SPY"]


def test_same_length_windows_differ_when_the_market_differs(fake_spy):
    """The bug in one line: a constant gives the same number for any two
    windows of the same length."""
    falling = he._calc_spy_return(date(2022, 1, 3), date(2022, 12, 30))
    rising = he._calc_spy_return(date(2023, 1, 3), date(2023, 12, 29))
    assert falling < 0 < rising
    assert falling != rising


def test_datetime_inputs_and_nearby_bar(fake_spy):
    # 2022-07-01 has no bar; the close of 2022-06-30 (1 day away) is used.
    got = he._calc_spy_return(datetime(2022, 1, 3, 15, 0), datetime(2022, 7, 1, 20, 0))
    assert got == round((377.3 / 477.7 - 1) * 100, 2)


def test_missing_prices_give_none_not_an_estimate(fake_spy):
    assert he._calc_spy_return(date(2019, 1, 2), date(2019, 6, 28)) is None
    assert he._calc_spy_return(None, date(2022, 6, 30)) is None


def test_zero_length_window(fake_spy):
    assert he._calc_spy_return(date(2022, 1, 3), date(2022, 1, 3)) == 0.0


_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# A fixed daily or yearly index growth written into live code.
_CONSTANT_INDEX = re.compile(r"0\.00038|(spy|sp500|s&p|index)[\w ]*=\s*0\.1\b", re.I)


def test_no_live_code_estimates_the_index_from_a_constant():
    offenders = []
    for root, dirs, files in os.walk(_BACKEND):
        dirs[:] = [d for d in dirs if d not in ("tests", "scripts", "venv", ".venv", "__pycache__", "evals")]
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            with open(path, encoding="utf-8", errors="ignore") as fh:
                for i, line in enumerate(fh, 1):
                    code = line.split("#", 1)[0]
                    if _CONSTANT_INDEX.search(code):
                        offenders.append(f"{os.path.relpath(path, _BACKEND)}:{i}: {line.strip()}")
    assert not offenders, "S&P 500 return estimated from a constant:\n" + "\n".join(offenders)


def test_refill_plan_uses_real_spy_and_the_shared_alpha():
    import importlib.util
    path = os.path.join(_BACKEND, "scripts", "spy_return_refill.py")
    spec = importlib.util.spec_from_file_location("spy_refill", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    spy = {"2022-01-03": 477.7, "2022-12-30": 382.4, "2023-01-03": 380.8, "2023-12-29": 475.3}
    rows = [
        # bull call made before 2022: stored with the fixed estimate, real SPY fell 19.95%
        {"id": 1, "forecaster_id": 7, "direction": "bullish", "prediction_date": date(2022, 1, 3),
         "evaluation_date": date(2022, 12, 30), "actual_return": -10.0, "sp500_return": 14.87, "alpha": -24.87},
        # already real: unchanged
        {"id": 2, "forecaster_id": 7, "direction": "bullish", "prediction_date": date(2023, 1, 3),
         "evaluation_date": date(2023, 12, 29), "actual_return": 30.0, "sp500_return": 24.82, "alpha": 5.18},
        # no SPY close near the dates: both become NULL, counted apart
        {"id": 3, "forecaster_id": 8, "direction": "bearish", "prediction_date": date(2019, 1, 2),
         "evaluation_date": date(2019, 6, 28), "actual_return": 5.0, "sp500_return": 6.97, "alpha": 11.97},
    ]
    rows[0]["sp500_return"] = mod.fixed_estimate(361)
    rows[0]["alpha"] = round(-10.0 - rows[0]["sp500_return"], 2)
    rows[2]["sp500_return"] = mod.fixed_estimate(177)
    changes, c = mod.plan_changes(rows, spy)
    by_id = {x["id"]: x for x in changes}
    assert set(by_id) == {1, 3}
    assert by_id[1]["after"]["sp500_return"] == round((382.4 / 477.7 - 1) * 100, 2)
    assert by_id[1]["after"]["alpha"] == round(-10.0 - by_id[1]["after"]["sp500_return"], 2)
    assert by_id[3]["after"] == {"sp500_return": None, "alpha": None} and by_id[3]["kind"] == "no_spy_price"
    assert c["beat_trail_flips"] == 1 and c["unchanged"] == 1 and c["stored_is_fixed_estimate"] == 2
    he._history_cache.pop("SPY", None)


def test_refill_dry_run_path_is_fast_enough_for_the_live_table():
    """The PC dry run reads ~475k rows. A set rebuilt for every row (2026-12-23)
    made it a ~15-hour job; this times the whole plan + summary path on 100k
    made-up rows and fails if it is anywhere near that slow."""
    import importlib.util
    import random
    import time
    from datetime import timedelta
    path = os.path.join(_BACKEND, "scripts", "spy_return_refill.py")
    spec = importlib.util.spec_from_file_location("spy_refill_t", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    d0 = date(2015, 1, 2)
    spy = {(d0 + timedelta(days=i)).strftime("%Y-%m-%d"): 200 + i * 0.05 for i in range(3650)}
    rnd = random.Random(1)
    rows = []
    for i in range(100_000):
        d1 = d0 + timedelta(days=rnd.randrange(3000))
        d2 = d1 + timedelta(days=rnd.choice((30, 90, 180, 365)))
        rows.append({"id": i, "forecaster_id": i % 900, "direction": "bullish", "prediction_date": d1,
                     "evaluation_date": d2, "actual_return": 5.0, "sp500_return": 1.0, "alpha": 4.0,
                     "source_type": rnd.choice(("benzinga", "fmp", "youtube", "x"))})
    t = time.perf_counter()
    try:
        changes, _ = mod.plan_changes(rows, spy)
        by_src = mod.changed_by_source(rows, changes)
    finally:
        he._history_cache.pop("SPY", None)
    took = time.perf_counter() - t
    assert len(changes) > 50_000 and sum(by_src.values()) == len(changes)
    assert took < 60, f"dry-run path took {took:.1f}s on 100k rows"


def test_hand_check_file_carries_the_dates_to_look_up(tmp_path):
    """The 20-row hand check must say which window to look up; the first prod
    run listed only before/after numbers, which nobody can check."""
    import csv
    import datetime as dt
    from scripts import spy_return_refill as sr
    rows = [{"id": 7, "ticker": "AAPL", "direction": "bullish", "prediction_date": dt.datetime(2024, 1, 2, 15, 0),
             "evaluation_date": dt.date(2024, 4, 2), "actual_return": 5.5}]
    sample = [{"id": 7, "kind": "refill", "before": {"sp500_return": 3.8, "alpha": 1.7},
               "after": {"sp500_return": 9.1, "alpha": -3.6}}]
    path = tmp_path / "h.csv"
    sr.write_hand_check(str(path), sample, rows)
    got = list(csv.DictReader(open(path)))
    assert got == [{"id": "7", "kind": "refill", "ticker": "AAPL", "direction": "bullish", "call_date": "2024-01-02",
                    "check_date": "2024-04-02", "actual_return": "5.5", "sp500_before": "3.8", "sp500_after": "9.1",
                    "alpha_before": "1.7", "alpha_after": "-3.6"}]


def test_change_log_is_written_in_the_shared_format_and_counts_come_from_it(tmp_path):
    """Before/after of every changed field, one JSON line each, in the
    project's change-log format; the owner's numbers are counted from it."""
    from scripts import spy_return_refill as sr
    changes = [{"id": 1, "kind": "refill", "before": {"sp500_return": 14.87, "alpha": 3.0},
                "after": {"sp500_return": 20.0, "alpha": -2.13}},
               {"id": 2, "kind": "no_spy_price", "before": {"sp500_return": 14.87, "alpha": 1.0},
                "after": {"sp500_return": None, "alpha": None}},
               {"id": 3, "kind": "refill", "before": {"sp500_return": 5.0, "alpha": 7.0},
                "after": {"sp500_return": 5.5, "alpha": 7.0}}]
    p = tmp_path / "2026-12-23_spy_return_refill.jsonl"
    sr.append_change_log(str(p), sr.change_log_lines(changes, commit="abc123"))
    lines = [json.loads(x) for x in open(p)]
    assert len(lines) == 5                                   # id 3's alpha did not change: no line
    assert set(lines[0]) == {"at", "fix", "table", "id", "field", "old", "new", "reason", "script", "commit",
                             "approved_by"}
    assert lines[0]["at"] is None and lines[0]["approved_by"] == "not applied" and lines[0]["table"] == "predictions"
    assert sr.count_change_log(str(p)) == {"calls_changed": 3, "fields_changed": {"sp500_return": 3, "alpha": 2},
                                           "beat_trail_flips": 1}
    # after an apply the same lines are appended with time + approval; the draft counts do not move
    sr.append_change_log(str(p), sr.change_log_lines(changes, at="2026-12-25T10:00:00Z", approved_by="cmsg_x"))
    assert sr.count_change_log(str(p))["calls_changed"] == 3 and len(open(p).readlines()) == 10


def test_apply_refuses_without_the_approval_id(tmp_path):
    import gzip
    from scripts import spy_return_refill as sr
    pp = tmp_path / "plan.json.gz"
    with gzip.open(pp, "wt") as fh:
        json.dump({"changes": []}, fh)
    sha = sr.sha256_file(str(pp))
    with pytest.raises(SystemExit, match="approved-by"):
        sr.apply(str(tmp_path), sha)
    with pytest.raises(SystemExit, match="change log"):
        sr.apply(str(tmp_path), sha, "cmsg_x")
