"""Rebuilding verdicts at the call's price scale (services/verdict_rule.py, 2026-12-23).

The two cases are the wrong live verdicts of the 2026-12-23 outcome check
(project folder outcome-check/): MNST 225166 shown "miss" (right: hit) and
ISRG 248534 shown "hit" (right: miss). Prices are built so that the as-traded
closes match Yahoo's (MNST 155.81 -> 159.30 at call scale, ISRG 373.93 ->
512.77), stored the way price_bars stores them: adjusted for every split up to
the May 2026 harvest, as traded after it.
"""
from datetime import date, timedelta

from services import verdict_rule as vr

HARVEST = date(2026, 5, 27)


def stored_series(nominal_points, splits):
    """Daily bars from as-traded anchor prices: splits up to HARVEST are
    adjusted in (old bars divided), later splits show as a jump."""
    bars = {}
    pts = sorted(nominal_points.items())
    for (d0, p0), (d1, p1) in zip(pts, pts[1:]):
        n = (d1 - d0).days
        for k in range(n):
            d = d0 + timedelta(days=k)
            bars[d] = p0 + (p1 - p0) * k / n
    bars[pts[-1][0]] = pts[-1][1]
    out = {}
    for d, p in bars.items():
        adj = 1.0
        for ex, r in splits.items():
            if ex <= HARVEST and d < ex:
                adj *= r          # adjusted-in: old bars divided by later splits
        out[d] = p / adj
    return out


def mnst():
    splits = {date(2016, 11, 10): 3.0, date(2023, 3, 28): 2.0, date(2026, 8, 11): 2.0}
    # as-traded prices (post-split levels after each split day)
    nominal = {date(2015, 7, 20): 155.0, date(2015, 8, 3): 155.81, date(2016, 8, 2): 159.30,
               date(2016, 8, 20): 160.0, date(2016, 11, 9): 150.0, date(2016, 11, 10): 50.0,
               date(2023, 3, 27): 105.0, date(2023, 3, 28): 52.5, date(2026, 8, 10): 120.0,
               date(2026, 8, 11): 60.0, date(2026, 9, 1): 61.0}
    return vr.Series(stored_series(nominal, splits)), splits


def test_rule_matches_the_evaluator_tables():
    assert vr.verdict("bullish", 100, 104, 105, 365)[0] == "hit"      # within 10% tolerance, moved up
    assert vr.verdict("bullish", 100, 106, 130, 365)[0] == "near"     # moved 6%, over the 4% min move
    assert vr.verdict("bullish", 100, 101, 130, 365)[0] == "miss"     # under the 4% min move
    assert vr.verdict("neutral", 100, 105, None, 90)[0] == "hit"
    assert vr.verdict("neutral", 100, 110.5, None, 90)[0] == "miss"


def test_split_kinds_are_read_from_the_bars():
    s, splits = mnst()
    assert vr.classify_split(s, date(2016, 11, 10), 3.0) == "adjusted"
    assert vr.classify_split(s, date(2023, 3, 28), 2.0) == "adjusted"
    assert vr.classify_split(s, date(2026, 8, 11), 2.0) == "raw"


def test_a_small_split_that_fits_both_readings_is_unclear():
    # GGB 2024-04-18 6:5: stored closes 3.58 -> 3.57 (move 0.997). Already
    # adjusted, but 0.997 * 1.2 is also within the raw tolerance, so the old
    # code called it raw and changed a right verdict (run 4, 25 rows like it).
    ggb = vr.Series({date(2024, 4, 17): 3.58, date(2024, 4, 18): 3.57})
    assert vr.classify_split(ggb, date(2024, 4, 18), 1.2) == "unclear"
    # FDX 2026-06-01, ratio 1.241, move 0.822: only the raw reading fits.
    fdx = vr.Series({date(2026, 5, 29): 100.0, date(2026, 6, 1): 82.2})
    assert vr.classify_split(fdx, date(2026, 6, 1), 1.241) == "raw"
    # the same small split with no jump and a ratio outside the raw band
    assert vr.classify_split(vr.Series({date(2024, 4, 17): 3.58, date(2024, 4, 18): 3.57}),
                             date(2024, 4, 18), 2.0) == "adjusted"


def test_mnst_pre_split_call_is_a_hit_at_call_scale():
    s, splits = mnst()
    res = vr.rescore_from_bars(direction="bullish", call_date=date(2015, 8, 3), eval_date=date(2016, 8, 2),
                               target=170.0, window_days=365, series=s, splits=splits)
    assert res["status"] == "ok" and res["outcome"] == "hit"
    assert abs(res["entry"] - 155.81) < 0.05 and abs(res["exit"] - 159.30) < 0.05


def test_isrg_bearish_target_already_passed_only_on_the_adjusted_scale():
    splits = {date(2017, 10, 6): 3.0, date(2021, 10, 5): 3.0}
    nominal = {date(2014, 4, 1): 380.0, date(2014, 4, 23): 373.93, date(2015, 4, 23): 512.77,
               date(2015, 5, 10): 515.0, date(2017, 10, 5): 1050.0, date(2017, 10, 6): 350.0,
               date(2021, 10, 4): 1020.0, date(2021, 10, 5): 340.0, date(2021, 11, 1): 345.0}
    s = vr.Series(stored_series(nominal, splits))
    res = vr.rescore_from_bars(direction="bearish", call_date=date(2014, 4, 23), eval_date=date(2015, 4, 23),
                               target=500.0, window_days=365, series=s, splits=splits)
    assert res["status"] == "ok" and res["outcome"] == "miss"
    # the old (Phase 5) way compared the adjusted exit with the nominal target
    # and skipped target_sanity: 512.77 / 9 = 56.97 <= 500 -> the false "hit"
    assert 512.77 / 9 <= 500.0


def test_a_jump_no_split_explains_goes_to_a_person():
    bars = {date(2020, 1, 1) + timedelta(days=k): (100.0 if k < 50 else 30.0) for k in range(120)}
    res = vr.rescore_from_bars(direction="bullish", call_date=date(2020, 1, 5), eval_date=date(2020, 4, 1),
                               target=None, window_days=90, series=vr.Series(bars), splits={})
    assert res["status"] == "needs_review" and res["reason"].startswith("unexplained_jump")


def test_an_unclear_split_goes_to_a_person():
    bars = {date(2020, 1, 1) + timedelta(days=k): (100.0 if k < 50 else 70.0) for k in range(120)}
    res = vr.rescore_from_bars(direction="bullish", call_date=date(2020, 1, 5), eval_date=date(2020, 4, 1),
                               target=None, window_days=90, series=vr.Series(bars),
                               splits={date(2020, 2, 20): 2.0})
    assert res["status"] == "needs_review" and res["reason"].startswith("split_unclear")


def test_replay_from_stored_finds_a_stale_neutral_verdict():
    # HD 605983: stored neutral/hit, stock fell 8%, return stored as if bearish (+8.15)
    assert vr.replay_from_stored("neutral", 278.0, 8.15, None, 365) == "near"


def test_split_tables_are_checked_against_each_other():
    a = {"AAA": {date(2020, 1, 10): 2.0}, "BBB": {date(2020, 1, 10): 3.0}}
    b = {"AAA": {date(2020, 1, 12): 2.0}, "BBB": {date(2020, 1, 10): 15.0}}
    agreed, disputed = vr.merge_split_tables(a, b)
    assert agreed == {"AAA": {date(2020, 1, 10): 2.0}}
    assert set(disputed) == {"BBB"}


def test_fix_script_guard_holds_suspect_changes():
    import importlib.util, os
    spec = importlib.util.spec_from_file_location(
        "fix", os.path.join(os.path.dirname(__file__), "..", "scripts", "wallst_fix_2026_12_25.py"))
    fix = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fix)
    base = {"is_wallst": True, "window_days": 365, "target_price": 24.0,
            "context": "Firm: Bullish \u2014 Upgraded to Buy on GE. Target: $24.00"}
    # GE 270653: stored bearish, text bullish
    r = dict(base, direction="bearish")
    res = {"outcome": "hit", "raw_move": 35.0, "entry": 16.06, "exit": 21.7, "target_used": 24.0}
    assert fix.guard(r, res, "split", {}, None) == "direction_contradicts_text"
    # same numbers, no text: a bearish "hit" while the stock rose 35%
    r = dict(base, direction="bearish", is_wallst=False)
    assert fix.guard(r, res, "split", {}, None) == "hit_against_move"
    # fragile: hit only because the target sits just under the exit
    r = dict(base, direction="bullish", is_wallst=False, target_price=100.0)
    res = {"outcome": "miss", "raw_move": 1.0, "entry": 90.0, "exit": 90.9, "target_used": 100.0}
    assert fix.guard(r, res, "split", {}, None) == "fragile_to_unseen_spinoff"
    res = {"outcome": "hit", "raw_move": 12.0, "entry": 90.0, "exit": 100.8, "target_used": 100.0}
    assert fix.guard(r, res, "split", {}, None) is None


# ---- Massive split paging (dry run 2 looped on page 2: httpx 0.28 params= dropped the cursor)

def _massive_client(pages):
    import httpx
    seen = []

    def handler(req):
        seen.append(str(req.url))
        cur = req.url.params.get("cursor", "")
        assert req.url.params.get("apiKey") == "k"
        res, nxt = pages[cur]
        body = {"results": res}
        if nxt is not None:
            body["next_url"] = f"https://api.massive.com/v3/reference/splits?cursor={nxt}"
        return httpx.Response(200, json=body)
    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_massive_paging_follows_cursor(monkeypatch):
    fix = _load_fix()
    monkeypatch.setenv("MASSIVE_API_KEY", "k")
    s = lambda t, d: {"ticker": t, "execution_date": d, "split_from": 1, "split_to": 2}  # noqa: E731
    client, seen = _massive_client({"": ([s("AAA", "2020-01-02")], "p2"),
                                    "p2": ([s("BBB", "2021-01-04")], "p3"),
                                    "p3": ([s("aaa", "2022-01-03")], None)})
    sp = fix.load_massive_splits(client=client, sleep_s=0)
    assert len(seen) == 3 and "cursor=p2" in seen[1] and "cursor=p3" in seen[2]
    assert set(sp) == {"AAA", "BBB"} and len(sp["AAA"]) == 2


def test_massive_paging_stops_on_repeat(monkeypatch):
    import pytest
    fix = _load_fix()
    monkeypatch.setenv("MASSIVE_API_KEY", "k")
    client, _ = _massive_client({"": ([], "p2"), "p2": ([], "p2")})
    with pytest.raises(RuntimeError, match="repeated"):
        fix.load_massive_splits(client=client, sleep_s=0)


def test_massive_paging_page_cap(monkeypatch):
    import pytest
    fix = _load_fix()
    monkeypatch.setenv("MASSIVE_API_KEY", "k")
    client, _ = _massive_client({"": ([], "1"), **{str(i): ([], str(i + 1)) for i in range(1, 10)}})
    with pytest.raises(RuntimeError, match="passed 3 pages"):
        fix.load_massive_splits(client=client, sleep_s=0, max_pages=3)


def _load_fix():
    import importlib.util, os
    spec = importlib.util.spec_from_file_location(
        "fix", os.path.join(os.path.dirname(__file__), "..", "scripts", "wallst_fix_2026_12_25.py"))
    fix = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fix)
    return fix


def test_guard_holds_a_dropped_target_for_stale_rows_too():
    # BBBY 281392 (2012): target 78 on a stored price of 5.25, the symbol later
    # belonged to another company; target_sanity drops the target and the
    # no-target rule would turn the call into a "hit" of +141%
    fix = _load_fix()
    r = {"is_wallst": True, "direction": "bullish", "window_days": 365, "target_price": 78.0,
         "context": "Firm: Bullish \u2014 Maintains Buy on BBBY. Target: $78.00"}
    res = {"outcome": "hit", "raw_move": 140.95, "entry": 5.25, "exit": 12.65, "target_used": None}
    assert fix.guard(r, res, "stale", {}, None) == "target_dropped"
    assert fix.guard(r, res, "split", {}, None) == "target_dropped_after_scale"


def test_guard_holds_rows_the_boot_reclassify_would_flip():
    # API boot block phase 3: Maintains/Reaffirms + target within 3% of entry
    # -> direction neutral on every boot (direction is sealed)
    fix = _load_fix()
    r = {"is_wallst": True, "direction": "bullish", "window_days": 365, "target_price": 100.0,
         "context": "Firm: Bullish \u2014 Maintains Buy on XYZ. Target: $100.00"}
    res = {"outcome": "hit", "raw_move": 5.0, "entry": 98.5, "exit": 103.4, "target_used": 100.0}
    assert fix.guard(r, res, "split", {}, None) == "boot_reclassify_would_flip"
    res2 = dict(res, entry=80.0, exit=84.0)
    assert fix.guard(r, res2, "split", {}, None) != "boot_reclassify_would_flip"


def test_change_log_has_one_line_per_changed_field(tmp_path):
    import gzip as _gz
    import json as _json
    fix = _load_fix()
    plan = {"changes": [
        {"id": 1, "kind": "verdict_split", "reasons": ["split"],
         "before": {"outcome": "near", "entry_price": 12.41, "actual_return": 13.22, "alpha": 1.0},
         "after": {"outcome": "hit", "entry_price": 248.2, "actual_return": 13.22, "alpha": 1.0}},
        {"id": 2, "kind": "x_wrong_instrument", "note": "coin",
         "before": {"outcome": "hit", "is_ambiguous_symbol": False},
         "after": {"outcome": "unresolved", "is_ambiguous_symbol": True}},
    ]}
    with _gz.open(tmp_path / "plan_stage_a.json.gz", "wt") as fh:
        _json.dump(plan, fh)
    path = fix.write_change_log(str(tmp_path), "plan_stage_a.json.gz")
    allx = [_json.loads(x) for x in open(path, encoding="utf-8")]
    head, lines = allx[0], allx[1:]
    assert head["header"] is True and head["rows"] == 2 and head["lines"] == 4
    assert head["backup_file"] is None and len(head["plan_sha"]) == 64 and head["stage"] == "before apply"
    # unchanged return and alpha are not logged; every line carries the format's keys
    assert [(x["id"], x["field"], x["old"], x["new"]) for x in lines] == [
        (1, "outcome", "near", "hit"), (1, "entry_price", 12.41, 248.2),
        (2, "outcome", "hit", "unresolved"), (2, "is_ambiguous_symbol", False, True)]
    assert all(x["at"] is None and x["approved_by"] == "not applied" and x["fix"] == "wallst-stage-a"
               and x["table"] == "predictions" and x["reason"] and x["commit"] for x in lines)
    # append-only: a second pre-apply write refuses instead of overwriting
    import pytest
    with pytest.raises(SystemExit):
        fix.write_change_log(str(tmp_path), "plan_stage_a.json.gz")


def test_partial_undo_keeps_only_named_fields():
    # 2026-12-23: stage A moved entry_price to the call's price scale, which
    # return_display rejects; the entry-only undo must put back entry_price
    # and leave the corrected outcome alone.
    from scripts.wallst_fix_2026_12_25 import _only_fields
    changes = [
        {"id": 1, "before": {"outcome": "miss", "entry_price": 25.97}, "after": {"outcome": "hit", "entry_price": 155.81}},
        {"id": 2, "before": {"outcome": "near"}, "after": {"outcome": "hit"}},
        # entry unchanged by the plan (only the outcome moved): not an entry change
        {"id": 3, "before": {"outcome": "miss", "entry_price": 40.0}, "after": {"outcome": "hit", "entry_price": 40.0}},
    ]
    got = _only_fields(changes, {"entry_price"})
    assert got == [{"id": 1, "before": {"entry_price": 25.97}, "after": {"entry_price": 155.81}}]
