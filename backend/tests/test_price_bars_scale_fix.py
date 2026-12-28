"""price_bars scale fix (scripts/price_bars_scale_fix_2026_12): which bars move, by what."""
from datetime import date, timedelta

from scripts.price_bars_scale_fix_2026_12 import classify, levels, missing_splits, plan_ticker, ratio_of, true_price


def _days(a, b):
    d = a
    while d <= b:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def _yahoo(true, splits):
    """Yahoo's split-adjusted closes for a traded-price series."""
    adj = {}
    for d, t in true.items():
        f = 1.0
        for sd, x in splits:
            if sd > d:
                f *= x
        adj[d] = t / f
    return adj, sorted(splits)


SPLIT = date(2026, 12, 7)
SEAM = date(2026, 8, 18)
TRUE = {d: 250.0 + i * 0.5 if d < SPLIT else (250.0 + i * 0.5) / 3
        for i, d in enumerate(_days(date(2026, 5, 1), date(2026, 12, 24)))}
YS = _yahoo(TRUE, [(SPLIT, 3.0)])


def test_true_price_and_levels():
    d = date(2026, 9, 1)
    assert abs(true_price(YS, d) - TRUE[d]) < 1e-9
    assert levels(YS, d) == [3.0]
    assert levels(YS, date(2026, 12, 10)) == []


def test_classify():
    assert classify(100.0, 100.0, [3.0]) == ("ok", 1.0)
    assert classify(33.4, 100.0, [3.0]) == ("fix", 3.0)
    assert classify(2000.0, 100.0, [0.05]) == ("fix", 0.05)
    assert classify(50.0, 100.0, [3.0]) == ("unknown", None)


def test_sitm_shape_late_stretch_is_repaired_bad_bar_left():
    bars = []
    for d, t in TRUE.items():
        v = t / 3 if SEAM <= d < SPLIT else t
        if d == date(2026, 9, 9):
            v = t * 100
        bars.append((d, v, "massive_grouped" if d >= SEAM else "live_eval"))
    fixes, c, dec = plan_ticker("SITM", SEAM, bars, YS)
    assert dec == "repair"
    assert all(f["k"] == "3" for f in fixes)
    assert len(fixes) == c["post_fix"] and c["post_unknown"] == 1
    assert {f["bar_date"] for f in fixes} == {d.isoformat() for d in TRUE if SEAM <= d < SPLIT} - {"2026-09-09"}


def test_other_instrument_is_left():
    bars = [(d, t * 10 if d < SEAM else t * 10 / 3, "x") for d, t in TRUE.items()]
    assert plan_ticker("OTHR", SEAM, bars, YS)[2].startswith("left: Yahoo does not match")


def test_bars_before_the_seam_are_never_touched():
    bars = [(d, t / 3, "fmp") for d, t in TRUE.items() if d < SEAM] + \
           [(d, t, "massive_grouped") for d, t in TRUE.items() if d >= SEAM]
    fixes, c, dec = plan_ticker("X", SEAM, bars, YS)
    assert fixes == [] and dec.startswith("left")


def test_missing_splits_only_unlisted_from_the_seam_on():
    assert missing_splits("SITM", SEAM, YS, [], date(2026, 12, 27)) == [
        {"ticker": "SITM", "date": "2026-12-07", "numerator": "3", "denominator": "1", "factor": "3"}]
    assert missing_splits("SITM", SEAM, YS, [(date(2026, 12, 8), 3.0)], date(2026, 12, 27)) == []
    assert missing_splits("SITM", date(2026, 12, 10), YS, [], date(2026, 12, 27)) == []
    assert ratio_of(0.05) == (1.0, 20.0) and ratio_of(3.0) == (3.0, 1.0)
