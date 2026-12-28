"""Pre-registered Yahoo check of the 504 rescore plan (rules fixed in
PREREG_rescore_504_yahoo.md): check A per verdict change, check B seeded
sample of 40 return-only rows with a 95% bar."""
import csv
import importlib.util
import json
import os
import random
import tempfile

_P = os.path.join(os.path.dirname(__file__), "..", "scripts", "rescore_504_yahoo_check_2026_12_27.py")
_spec = importlib.util.spec_from_file_location("ych", _P)
ych = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ych)

COLS = ["id", "ticker", "direction", "bar_day", "bar_close", "entry", "target", "stored_outcome",
        "bar_day_outcome", "kept"]


def _row(i, stored, plan, close=100.0, entry=90.0, target=None, kept="True", direction="bullish"):
    return {"id": i, "ticker": "AAA", "direction": direction, "bar_day": "2026-12-11", "bar_close": close,
            "entry": entry, "target": target, "stored_outcome": stored, "bar_day_outcome": plan, "kept": kept}


def _files(rows):
    d = tempfile.mkdtemp()
    rp, dp = os.path.join(d, "rows.csv"), os.path.join(d, "differs.csv")
    with open(rp, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    with open(dp, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "window_days"])
        for r in rows:
            w.writerow([r["id"], 90])
    return rp, dp, os.path.join(d, "out")


def test_check_a_needs_both_the_price_and_the_verdict():
    r = _row(1, "miss", "hit")          # bullish, no target: hit when the close is above the entry
    assert ych.check_a(r, 90, 100.5)[0]
    assert not ych.check_a(r, 90, 102.0)[0]                  # 1.96% away
    assert not ych.check_a(r, 90, None)[0]                   # no Yahoo value = fail
    r2 = _row(2, "hit", "miss", close=90.5, entry=90.6)
    assert not ych.check_a(r2, 90, 90.7)[0]                  # within 1%, but Yahoo gives hit


def test_sample_is_the_prereg_seed_over_sorted_ids():
    ids = list(range(1000, 1100))
    assert ych.sample_ids(list(reversed(ids))) == sorted(random.Random(20261227).sample(ids, 40))
    assert ych.sample_ids([5, 3]) == [3, 5]


def test_run_bar_and_write_list():
    rows = [_row(1, "miss", "hit")] + [_row(100 + k, "hit", "hit") for k in range(50)] + \
           [_row(999, "hit", "miss", kept="False")]
    rp, dp, out = _files(rows)
    sampled = ych.sample_ids([100 + k for k in range(50)])
    bad = set(sampled[:2])                                    # 38 of 40 pass: bar holds
    # fetch is called for the A row first, then for the sample in id order
    vals = iter([100.0] + [150.0 if i in bad else 100.0 for i in sampled])
    s = ych.run(rp, dp, out, fetch=lambda t, d: next(vals))
    assert (s["A_rows"], s["A_pass"], s["B_sample"], s["B_pass"], s["B_bar_passed"]) == (1, 1, 40, 38, True)
    write = [int(x) for x in open(os.path.join(out, "write_ids.txt")).read().split()]
    assert 1 in write and 999 not in write and not (bad & set(write)) and len(write) == 1 + 50 - 2
    assert "pct" in json.load(open(os.path.join(out, "results.json")))[0]
    # three fails: bar fails, no return-only row is written
    vals = iter([100.0] + [150.0 if i in set(sampled[:3]) else 100.0 for i in sampled])
    s = ych.run(rp, dp, out + "2", fetch=lambda t, d: next(vals))
    assert not s["B_bar_passed"] and s["write_list_count"] == 1


def test_class_share_symbol():
    assert ych.yahoo_symbol("BRK.B") == "BRK-B" and ych.yahoo_symbol("TSLA") == "TSLA"


def test_all_mode_judges_every_row_and_honours_the_hand_exclusion():
    rows = [_row(1, "miss", "hit"), _row(2, "miss", "hit")] + [_row(100 + k, "hit", "hit") for k in range(50)]
    rp, dp, out = _files(rows)
    # A rows first (ids 1, 2), then every B row in id order; 3 B rows lack a Yahoo value
    vals = iter([100.0, 100.0] + [None if k in (0, 7, 30) else 100.0 for k in range(50)])
    s = ych.run(rp, dp, out, fetch=lambda t, d: next(vals), all_b=True, exclude=[2])
    assert (s["mode"], s["B_sample"], s["B_pass"], s["B_bar_passed"]) == ("all", 50, 47, None)
    write = [int(x) for x in open(os.path.join(out, "write_ids.txt")).read().split()]
    assert 2 not in write and 1 in write and len(write) == 1 + 47
    assert not {100, 107, 130} & set(write)
