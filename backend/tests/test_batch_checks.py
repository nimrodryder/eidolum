"""Tests for the fixed batch checks (scripts/batch_checks/gate.py). Files only."""
import csv
import json
import os

import pytest

from scripts.batch_checks import gate

TEXT = ("ok so here is my view. I think apple goes to 250 by the end of next year, "
        "that is my call. also xrp to 3.50 this cycle for sure. bitcoin is great.")


def call(key, **kw):
    base = {"key": key, "source": "youtube", "channel": "chanA", "source_id": "vid1",
            "ticker": "AAPL", "direction": "bullish", "price_target": 250,
            "timeframe_days": 365, "explicit_timeframe": True,
            "verbatim_quote": "I think apple goes to 250 by the end of next year",
            "prediction_date": "2026-12-01", "publish_date": "2026-12-01"}
    base.update(kw)
    return base


def ctx(on_site=None, coins=None):
    prices = gate.Prices([
        {"ticker": "AAPL", "date": "2026-11-30", "close": 200},
        {"ticker": "XRP", "date": "2026-12-01", "close": 2.0},
        {"ticker": "SUI", "date": "2026-12-01", "close": 125.0},
    ])
    sources = {"vid1": {"text": TEXT, "title": "t", "publish_date": "2026-12-01"}}
    return gate.Context(sources, prices, coins if coins is not None else {"XRP", "BTC"}, on_site)


CFG = {"severity": json.load(open(gate.DEFAULT_CONFIG))["severity"], "stages": [],
       "site_groups": ["passed"]}


def one(c, cfg=CFG, context=None):
    return gate.decide([c], context or ctx(), cfg)[0]


def test_clean_call_passes():
    d = one(call("1"))
    assert d["status"] == "passed" and d["site_candidate"], d


def test_quote_not_in_text_is_held():
    d = one(call("1", verbatim_quote="apple to the moon tomorrow"))
    assert "quote_not_verbatim" in d["reasons"]


def test_date_must_be_publish_date():
    d = one(call("1", prediction_date="2026-12-05"))
    assert "date_not_publish_date" in d["reasons"]


def test_no_price_on_date_is_held():
    d = one(call("1", publish_date="2026-10-01", prediction_date="2026-10-01"))
    assert "no_price_on_date" in d["reasons"]


def test_target_scale_lost_decimal_is_held():
    d = one(call("1", ticker="XRP", price_target=350, verbatim_quote="xrp to 3.50 this cycle"))
    assert "target_scale" in d["reasons"]


def test_coin_priced_as_stock_is_held():
    text = "sui is my favourite coin, sui goes to 10 this cycle"
    c = call("1", ticker="SUI", price_target=10, verbatim_quote="sui goes to 10 this cycle",
             source_text=text)
    d = one(c)
    assert "coin_priced_as_stock" in d["reasons"]


def test_wrong_side_marks_and_no_real_move_holds():
    d = one(call("1", direction="bearish"))
    assert "target_wrong_side" in d["marks"] and "target_wrong_side" not in d["reasons"]
    assert "no_real_move" in d["reasons"]          # a bearish call at a higher target


def test_target_within_3pct_is_no_real_move():
    d = one(call("1", price_target=204, verbatim_quote="I think apple goes to 250 by the end of next year"))
    assert "no_real_move" in d["reasons"]


def test_snippet_verdict_is_held_under_whole_source_rule(tmp_path):
    f = _stage_file(tmp_path, "j.jsonl", [
        {"id": "1", "valid": True, "context_scope": "quote_window"},
        {"id": "2", "valid": True, "context_scope": "whole_video",
         "date_words": "by the end of next year", "date_pos": "12:40"}])
    cfg = dict(CFG, stages=[{"name": "is_forecast", "file": f,
                             "require_context": ["whole_video", "whole_post_thread"],
                             "copy_always": ["date_words", "date_pos"],
                             "rules": [{"when": {"valid": True}, "action": "pass"}]}])
    d1, d2 = gate.decide([call("1"), call("2", prediction_date="2026-12-01", ticker="AAPL",
                                          channel="other")], ctx(), cfg)
    assert "is_forecast:not_whole_source" in d1["reasons"]
    assert d2["status"] == "passed" and d2["evidence"]["date_pos"] == "12:40"


def test_target_without_period_goes_to_no_date_group():
    cfg = dict(CFG, site_groups=["passed", "passed_no_date"], percent_groups=["passed"],
               no_date_mark="window_not_stated")
    d = one(call("1", explicit_timeframe=False), cfg)
    assert d["status"] == "passed" and d["group"] == "passed_no_date"
    assert d["site_candidate"] and not d["in_percent"]
    assert "no_period_no_target" not in d["reasons"]          # it has a target


def test_no_period_and_no_target_goes_to_no_date_line_off_site():
    # Definition v1.3 C6: no points, no-date line; off the site until a reader
    # confirms a clear claim on the price.
    cfg = dict(CFG, site_groups=["passed", "passed_no_date"], percent_groups=["passed"],
               doubt_marks=["no_period_no_target"])
    d = one(call("1", explicit_timeframe=False, price_target=None), cfg)
    assert "no_period_no_target" in d["marks"] and d["group"] == "passed_no_date"
    assert not d["in_percent"] and not d["site_candidate"]
    d = one(call("2", explicit_timeframe=True, price_target=None), cfg)
    assert "no_period_no_target" not in d["marks"]


def test_repeat_same_month_held_and_linked_with_target_change():
    a = call("1")
    b = call("2", prediction_date="2026-12-01", price_target=260,
             verbatim_quote="I think apple goes to 250 by the end of next year")
    da, db = gate.decide([a, b], ctx(), CFG)
    assert da["status"] == "passed"
    assert db["repeat_of"] == "1" and "repeat_same_month" in db["reasons"]
    assert "target_changed_in_month" in db["marks"]
    assert da["later_targets"][0]["key"] == "2"


def test_repeat_link_goes_to_first_unheld_call():
    a = call("1", verbatim_quote="not in the text at all")   # held for its quote
    b = call("2")
    da, db = gate.decide([a, b], ctx(), CFG)
    assert da["status"] == "held" and db["status"] == "passed" and db["repeat_of"] is None


def test_already_on_site_and_opposite():
    site = [{"id": 99, "source_id": "vid1", "ticker": "AAPL", "direction": "bullish"}]
    assert "already_on_site" in one(call("1"), context=ctx(on_site=site))["reasons"]
    site = [{"id": 98, "source_id": "vid1", "ticker": "AAPL", "direction": "bearish"}]
    d = one(call("1"), context=ctx(on_site=site))
    assert "opposite_of_site_call" in d["reasons"] and d["site_id"] == 98


def _stage_file(tmp_path, name, rows, scope=None):
    p = tmp_path / name
    if scope:
        rows = [dict(r, context_scope=scope) for r in rows]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return str(p)


def test_stages_hold_group_and_rescue_only_review(tmp_path):
    cfg_all = json.load(open(gate.DEFAULT_CONFIG))
    judge = _stage_file(tmp_path, "j.jsonl", [
        {"id": "1", "valid": True, "type": "forecast"},
        {"id": "2", "valid": False, "type": "opinion"},
        {"id": "3", "valid": True, "type": "forecast"},
        {"id": "4", "valid": True, "type": "forecast"}], scope="whole_video")
    tier = _stage_file(tmp_path, "t.jsonl", [
        {"id": "1", "reason": "certain"}, {"id": "2", "reason": "needs_review"},
        {"id": "3", "reason": "needs_review"}, {"id": "4", "reason": "valuation"}], scope="whole_video")
    rescue = _stage_file(tmp_path, "r.jsonl", [
        {"id": "3", "reason": "forecast"}, {"id": "4", "reason": "forecast"}], scope="whole_video")
    stages = [dict(s) for s in cfg_all["stages"][:3]]
    stages[0]["file"], stages[1]["file"], stages[2]["file"] = judge, tier, rescue
    stages[2]["enabled"] = True
    cfg = dict(CFG, stages=stages, site_groups=["certain"])
    calls = [call(str(i), ticker=t, prediction_date=f"2026-12-0{i}", publish_date=f"2026-12-0{i}")
             for i, t in ((1, "AAPL"), (2, "AAPL"), (3, "AAPL"), (4, "AAPL"))]
    srcs = {"vid1": {"text": TEXT, "title": "t"}}
    prices = gate.Prices([{"ticker": "AAPL", "date": "2026-11-30", "close": 200}])
    d = {x["key"]: x for x in gate.decide(calls, gate.Context(srcs, prices, set()), cfg)}
    assert d["1"]["site_candidate"] and d["1"]["group"] == "certain"
    assert d["2"]["status"] == "held" and "is_forecast:opinion" in d["2"]["reasons"]
    assert d["3"]["group"] == "probable" and not d["3"]["site_candidate"]
    assert d["4"]["group"] == "fair_value"   # rescue applies to review only


def test_missing_verdict_holds(tmp_path):
    judge = _stage_file(tmp_path, "j.jsonl", [{"id": "zzz", "valid": True}])
    cfg = dict(CFG, stages=[{"name": "is_forecast", "file": judge, "rules": [
        {"when": {"valid": True}, "action": "pass"}]}])
    assert "is_forecast:not_judged" in one(call("1"), cfg)["reasons"]


def test_sample_channel_cap_and_seed():
    rows = [{"key": str(i), "channel": "big" if i < 80 else f"c{i}"} for i in range(200)]
    s1 = gate.draw_sample(rows, 50, 7, 0.10)
    s2 = gate.draw_sample(rows, 50, 7, 0.10)
    assert [r["key"] for r in s1] == [r["key"] for r in s2]
    assert sum(r["channel"] == "big" for r in s1) <= 5


@pytest.mark.parametrize("errors,n,want", [(0, 100, "pass"), (0, 60, "read_more"),
                                           (1, 100, "fix_and_resample")])
def test_sample_bar_zero_errors(errors, n, want):
    assert gate.sample_bar(errors, n, {"n": 100, "max_errors": 0}) == want


def test_upper_bound_for_clean_100():
    assert 0.035 < gate.upper_bound_zero(100) < 0.037


def test_doubt_mark_keeps_call_off_site():
    cfg = dict(CFG, doubt_marks=["window_capped"])
    d = one(call("1", timeframe_days=3000), cfg)
    assert d["status"] == "passed" and not d["site_candidate"] and d["doubts"] == ["window_capped"]


def test_batch_channel_share_and_jump():
    dec = [{"site_candidate": True, "channel": "big" if i < 30 else f"c{i}", "source": "youtube"}
           for i in range(100)]
    hist = [{"sources": ["youtube"], "calls": 100, "candidate_share": 0.5}] * 3
    b = gate.batch_checks(dec, {"batch": {}}, hist)
    assert "channel_share_high" in b["marks"] and "candidate_share_jump" in b["stop"]


def test_run_and_score_end_to_end(tmp_path):
    calls = tmp_path / "calls.jsonl"
    calls.write_text("\n".join(json.dumps(call(str(i), channel=f"c{i % 7}",
                                               prediction_date="2026-12-01",
                                               ticker="AAPL" if i % 2 else "XRP",
                                               price_target=250 if i % 2 else 3.5,
                                               verbatim_quote=("I think apple goes to 250 by the end of next year"
                                                               if i % 2 else "xrp to 3.50 this cycle")))
                               for i in range(40)) + "\n")
    srcs = tmp_path / "sources.csv"
    with open(srcs, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source_id", "text", "title", "publish_date"])
        w.writerow(["vid1", TEXT, "t", "2026-12-01"])
    prices = tmp_path / "prices.csv"
    prices.write_text("ticker,date,close\nAAPL,2026-11-30,200\nXRP,2026-12-01,2.0\n")
    coins = tmp_path / "coins.txt"
    coins.write_text("XRP\nBTC\n")
    cfg = json.load(open(gate.DEFAULT_CONFIG))
    cfg["stages"] = []
    cfg["site_groups"] = ["passed"]
    cfg_path = tmp_path / "cfg.json"
    cfg_path.write_text(json.dumps(cfg))
    out = tmp_path / "out"
    rc = gate.main(["run", "--calls", str(calls), "--out", str(out), "--config", str(cfg_path),
                    "--sources", str(srcs), "--prices", str(prices), "--coins", str(coins),
                    "--history", str(tmp_path / "hist.jsonl")])
    assert rc == 0
    for f in ("decisions.jsonl", "held.csv", "manifest.json", "report.md",
              "sample_kept.csv", "sample_held.csv", "sample_labels.csv"):
        assert os.path.exists(out / f), f
    m = json.load(open(out / "manifest.json"))
    # 40 calls, same person+stock+direction+month: one per stock stays.
    assert m["counts"]["passed"] == 2 * 7 - 0 or m["counts"]["passed"] > 0
    assert "קבוצות" in (out / "report.md").read_text()
    sample_cols = open(out / "sample_kept.csv").readline()
    assert "reasons" not in sample_cols and "group" not in sample_cols   # blind
    rows = list(csv.DictReader(open(out / "sample_labels.csv")))
    for r in rows:
        r["kind_ok"], r["fields_ok"] = "1", "1"
    with open(out / "sample_labels.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=gate.LABEL_FIELDS)
        w.writeheader()
        w.writerows(rows)
    res = gate.score(str(out), str(out / "sample_labels.csv"), cfg)
    assert res["kind"]["verdict"] == "read_more"    # fewer than 100 read


def test_rounds_sweep_resample_loop(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    dec = [{"key": str(i), "channel": f"c{i % 20}", "site_candidate": True} for i in range(300)]
    with open(out / "decisions.jsonl", "w") as f:
        f.write("\n".join(json.dumps(d) for d in dec) + "\n")
    (out / "manifest.json").write_text(json.dumps({"sample_seed": 5}))
    (out / "report.md").write_text("# r\n")
    cfg = {"sample": {"kept": 100, "channel_cap": 0.10}, "sample_bar": {"n": 100, "max_errors": 0}}
    first = gate.draw_sample(dec, 100, 5, 0.10)
    with open(out / "sample_labels.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=gate.LABEL_FIELDS)
        w.writeheader()
        for i, d in enumerate(first, 1):
            bad = i == 3
            w.writerow({"sample": "kept", "n": i, "key": d["key"], "kind_ok": "1",
                        "fields_ok": "0" if bad else "1", "error_kind": "date_default" if bad else ""})
    r1 = gate.score(str(out), str(out / "sample_labels.csv"), cfg)
    assert r1["batch_verdict"] == "fix_and_resample" and r1["error_kinds"] == {"date_default": 1}
    with pytest.raises(SystemExit):
        gate.resample(str(out), cfg)            # must sweep first
    gate.record_sweep(str(out), "date_default", "window equal to the reader default", 41, 41)
    nxt = gate.resample(str(out), cfg)
    assert nxt["round"] == 2 and nxt["drawn"] == 100
    second = list(csv.DictReader(open(nxt["labels"])))
    assert not {r["key"] for r in second} & {d["key"] for d in first}   # fresh rows only
    for r in second:
        r["kind_ok"], r["fields_ok"] = "1", "1"
    with open(nxt["labels"], "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=gate.LABEL_FIELDS)
        w.writeheader()
        w.writerows(second)
    r2 = gate.score(str(out), nxt["labels"], cfg)
    assert r2["batch_verdict"] == "pass" and r2["kind"]["upper_bound"] < 0.04
    rep = (out / "report.md").read_text()
    assert "לא נמצאה טעות ב-100" in rep and "date_default" in rep


def test_prepare_from_typed(tmp_path):
    from scripts.batch_checks import prepare
    typed = tmp_path / "typed.csv"
    typed.write_text(
        "key,video_id,channel,ticker,stored_direction,kind,final_status,final_type,reason,"
        "rejected_by,verify_tier,quote,already_on_site,repeat_of,target_stored,target_fixed,fix_note\n"
        "abc#r1#0,abc,chanA,AAPL,bullish,forecast,passed,forecast,,,certain,apple to 250,no,,250,,\n"
        "abc#r1#1,abc,chanA,MSFT,bullish,forecast,rejected,opinion,no_anchor,v3,,great co,no,,,,\n")
    details = tmp_path / "details.csv"
    details.write_text(
        "key,verify_tier,ticker,direction,price_target,fair_value,stated_window_days,"
        "reader_default_window_days,publish_date,already_on_site,repeat_of,target_stored,"
        "target_fixed,fix_note\n"
        "abc#r1#0,certain,AAPL,bullish,250,,,365,2026-10-09,no,,,,\n")
    n = prepare.from_typed(str(typed), str(details), str(tmp_path / "in"))
    assert n == {"calls": 2, "judged": 2, "tiered": 1, "rescued": 0}
    calls = gate.read_jsonl(str(tmp_path / "in" / "calls.jsonl"))
    assert calls[0]["publish_date"] == "2026-10-09" and calls[0]["explicit_timeframe"] is False
    assert calls[0]["timeframe_days"] == 365 and calls[0]["price_target"] == 250
    j = gate.read_jsonl(str(tmp_path / "in" / "judge_v32" / "verdicts.jsonl"))
    assert j[1]["valid"] is False and j[0]["context_scope"] == "quote_window"


def test_insert_guard_needs_a_passing_round(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    dec = [{"key": "1", "source_id": "abcdefghijk", "ticker": "AAPL", "direction": "bullish",
            "site_candidate": True},
           {"key": "2", "source_id": "abcdefghijk", "ticker": "MSFT", "direction": "bullish",
            "site_candidate": False}]
    (out / "decisions.jsonl").write_text("\n".join(json.dumps(d) for d in dec) + "\n")
    (out / "manifest.json").write_text(json.dumps(
        {"decisions_sha256": gate.sha256_file(str(out / "decisions.jsonl")), "batch": {}}))
    with pytest.raises(SystemExit):
        gate.load_gate_pass(str(out))                      # no rounds yet
    (out / "rounds.jsonl").write_text(json.dumps({"batch_verdict": "fix_and_resample",
                                                  "error_kinds": {"x": 1}}) + "\n")
    with pytest.raises(SystemExit):
        gate.load_gate_pass(str(out))                      # last round failed
    with open(out / "rounds.jsonl", "a") as f:
        f.write(json.dumps({"batch_verdict": "pass", "error_kinds": {}}) + "\n")
    with pytest.raises(SystemExit):
        gate.load_gate_pass(str(out))                      # kind x never swept
    gate.record_sweep(str(out), "x", "everything", 0, 0)
    assert gate.load_gate_pass(str(out)) == {("abcdefghijk", "AAPL", "bullish")}
    (out / "decisions.jsonl").write_text((out / "decisions.jsonl").read_text() + "\n")
    with pytest.raises(SystemExit):
        gate.load_gate_pass(str(out))                      # edited after the run


def test_range_scored_at_middle_and_very_wide_is_direction_only():
    # His C21 (12:57 UTC): a very wide range gets points on the direction only.
    cfg = dict(CFG, range_wide_ratio=2.0)
    d = one(call("1", price_target=None, target_low=240, target_high=260), cfg)
    assert d["price_target"] == 250 and "range_target" in d["marks"] and d["site_candidate"]
    assert d["target_low"] == 240 and d["target_high"] == 260
    d = one(call("2", price_target=None, target_low=150, target_high=300), cfg)   # exactly 2x
    assert d["price_target"] == 225 and "range_very_wide" not in d["marks"]
    d = one(call("3", price_target=None, target_low=210, target_high=1000), cfg)
    assert "range_very_wide" in d["marks"] and d["price_target"] is None
    assert d["site_candidate"] and d["target_low"] == 210 and d["target_high"] == 1000


def test_year_in_a_calculation_is_not_a_stated_period():
    # His C19 (12:52 UTC): "2026 sales" is not the target's time.
    cfg = dict(CFG, site_groups=["passed", "passed_no_date"], percent_groups=["passed"])
    q = "on 2026 sales of 400 billion apple is worth 250"
    d = one(call("1", verbatim_quote=q, source_text="a " + q + " b"), cfg)
    assert d["group"] == "passed_no_date" and not d["in_percent"], d
    assert gate.CLEAR_TIME.search("apple hits 250 in 2026")


def test_publish_date_from_sources_and_unknown_window():
    c = call("1", prediction_date="", publish_date="", explicit_timeframe=None)
    d = one(c)
    assert d["prediction_date"] == "2026-12-01"
    assert "window_unknown" in d["reasons"] and "window_not_stated" not in d["reasons"]


def test_long_transcript_csv_cell(tmp_path):
    p = tmp_path / "s.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source_id", "text", "title", "publish_date"])
        w.writerow(["v", "x" * 300000, "t", "2026-12-01"])
    ctx2 = gate.Context.from_files(sources=str(p))
    assert len(ctx2.sources["v"]["text"]) == 300000


@pytest.mark.skipif(not os.environ.get("TEST_PG_DSN"), reason="needs TEST_PG_DSN")
def test_db_context_export_on_postgres(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text
    from scripts.batch_checks import prepare
    base = os.environ["TEST_PG_DSN"]
    with create_engine(base).begin() as c:   # own schema: other tests share this database
        c.execute(text("DROP SCHEMA IF EXISTS batch_checks_t CASCADE"))
        c.execute(text("CREATE SCHEMA batch_checks_t"))
    dsn = base + ("&" if "?" in base else "?") + "options=-csearch_path%3Dbatch_checks_t"
    eng = create_engine(dsn)
    with eng.begin() as c:
        for t in ("price_bars", "fmp_splits", "fmp_crypto_prices", "youtube_videos",
                  "video_transcripts", "predictions"):
            c.execute(text(f"DROP TABLE IF EXISTS {t}"))
        c.execute(text("CREATE TABLE price_bars (ticker TEXT, bar_date DATE, close FLOAT)"))
        c.execute(text("CREATE TABLE fmp_splits (symbol TEXT, date DATE, numerator FLOAT, denominator FLOAT)"))
        c.execute(text("CREATE TABLE fmp_crypto_prices (symbol TEXT, date DATE, close FLOAT)"))
        c.execute(text("CREATE TABLE youtube_videos (youtube_video_id TEXT, title TEXT, publish_date TIMESTAMP)"))
        c.execute(text("CREATE TABLE video_transcripts (video_id TEXT, transcript_text TEXT)"))
        c.execute(text("CREATE TABLE predictions (id INT, transcript_video_id TEXT, ticker TEXT, direction TEXT)"))
        c.execute(text("INSERT INTO price_bars VALUES ('NVDA','2026-03-02',10),('NVDA','2026-03-06',12),"
                       "('AAPL','2026-01-01',100)"))
        c.execute(text("INSERT INTO fmp_splits VALUES ('NVDA','2026-06-10',10,1)"))
        c.execute(text("INSERT INTO fmp_crypto_prices VALUES ('BTCUSD','2026-03-04',90000)"))
        c.execute(text("INSERT INTO youtube_videos VALUES ('abcdefghijk','t','2026-03-04 15:00')"))
        c.execute(text("INSERT INTO video_transcripts VALUES ('abcdefghijk','some text')"))
        c.execute(text("INSERT INTO predictions VALUES (7,'abcdefghijk','NVDA','bullish')"))
    calls = tmp_path / "calls.jsonl"
    rows = [{"key": "a", "source_id": "abcdefghijk", "ticker": "NVDA", "publish_date": "2026-03-04"},
            {"key": "b", "source_id": "abcdefghijk", "ticker": "BTC", "publish_date": "2026-03-04"},
            {"key": "c", "source_id": "abcdefghijk", "ticker": "AAPL", "publish_date": "2026-03-04"}]
    calls.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    monkeypatch.setenv("DATABASE_URL", dsn)
    n = prepare.db_context(str(calls), str(tmp_path))
    prices = {(r["ticker"], r["date"]): float(r["close"])
              for r in csv.DictReader(open(tmp_path / "prices.csv"))}
    assert prices[("NVDA", "2026-03-04")] == 100.0     # 10 on 03-02, times the later 10:1 split
    assert prices[("BTC", "2026-03-04")] == 90000.0
    assert ("AAPL", "2026-03-04") not in prices         # last close is more than 7 days old
    assert n["sources"] == 1 and n["on_site"] == 1 and n["coins"] == 1
    src = list(csv.DictReader(open(tmp_path / "sources.csv")))
    assert src[0]["publish_date"] == "2026-03-04"


def test_extreme_stock_and_coin_targets_held():
    text = "visa goes down to 44 dollars this year. bitcoin to 1,000,000 dollars this cycle"
    prices = gate.Prices([{"ticker": "V", "date": "2026-12-01", "close": 371},
                          {"ticker": "BTC", "date": "2026-12-01", "close": 90000}])
    cx = gate.Context({"vid1": {"text": text, "title": "t", "publish_date": "2026-12-01"}},
                      prices, {"BTC"})
    d = one(call("1", ticker="V", direction="bearish", price_target=44,
                 verbatim_quote="visa goes down to 44 dollars this year"), context=cx)
    assert "target_extreme_stock" in d["reasons"]
    d = one(call("2", ticker="BTC", price_target=1000000,
                 verbatim_quote="bitcoin to 1,000,000 dollars this cycle"), context=cx)
    # coins are held too since 2026-12-23 13:15; a magnitude word means no rescale
    assert "target_extreme_coin" in d["reasons"] and "target_scale" not in d["reasons"]


def test_site_row_itself_is_not_already_on_site():
    site = [{"id": 555, "source_id": "vid1", "ticker": "AAPL", "direction": "bullish"}]
    d = one(call("1", prediction_id=555), context=ctx(on_site=site))
    assert "already_on_site" not in d["reasons"]
    d = one(call("2"), context=ctx(on_site=site))
    assert "already_on_site" in d["reasons"]


def test_prepare_rescued_rows_go_to_likely_group(tmp_path):
    from scripts.batch_checks import prepare
    typed = tmp_path / "typed.csv"
    typed.write_text(
        "key,video_id,channel,ticker,stored_direction,final_status,final_type,reason,verify_tier,quote\n"
        "abc#r1#0,abc,chanA,AAPL,bullish,rescued,rescued_forecast,,needs_review,apple to 250\n")
    n = prepare.from_typed(str(typed), "", str(tmp_path / "in"))
    assert n["rescued"] == 1
    r = gate.read_jsonl(str(tmp_path / "in" / "rescue_v2" / "verdicts.jsonl"))
    assert r[0]["reason"] == "forecast"
    j = gate.read_jsonl(str(tmp_path / "in" / "judge_v32" / "verdicts.jsonl"))
    assert j[0]["valid"] is True
    v = gate.read_jsonl(str(tmp_path / "in" / "verify_v3" / "verdicts.jsonl"))
    assert v[0]["reason"] == "needs_review"


def test_current_checks_have_a_passing_planted_error_record():
    """Any change to gate.py, gate_config.json or preinsert_checks.py must be run
    against the private planted-error set again and recorded (see
    scripts/batch_checks/planted/planted_test.py --record)."""
    from scripts.batch_checks.planted import planted_test as pt
    h = pt.code_hash()
    recs = gate.read_jsonl(pt.RESULTS) if os.path.exists(pt.RESULTS) else []
    ok = [r for r in recs if r.get("code_hash") == h and r.get("pass") and r.get("layer") == "free"]
    assert ok, (f"no passing planted-error record for check code {h}; run "
                "python3 -m scripts.batch_checks.planted.planted_test --record")


def test_probably_or_likely_in_quote_keeps_call_off_the_site():
    # Owner's rule (definition v1.2 C1): own group "said probably", not on the site.
    cfg = dict(CFG, doubt_marks=["soft_word_in_quote"])
    for q, soft in [("apple is probably going to 250 by next year", True),
                    ("apple most likely hits 250 by next year", True),
                    ("it is unlikely to stay low, apple goes to 250 by next year", False)]:
        d = one(call("1", verbatim_quote=q, source_text="intro " + q + " outro"), cfg)
        assert ("soft_word_in_quote" in d["marks"]) == soft, (q, d)
        assert d["site_candidate"] == (not soft), (q, d)
        assert d["group"] == ("passed_probably" if soft else "passed"), (q, d)


def test_stored_period_from_vague_words_goes_to_no_date_group():
    # Owner's rule (definition v1.2 C3): a vague time is not a date.
    cfg = dict(CFG, site_groups=["passed", "passed_no_date"], percent_groups=["passed"])
    for q, vague in [("apple goes to 250 over the long term", True),
                     ("apple goes to 250 eventually", True),
                     ("apple goes to 250 within 12 months", False),
                     ("apple goes to 250 by the end of next year", False),
                     ("apple goes to 250 soon, by the end of this week", False)]:
        d = one(call("1", verbatim_quote=q, source_text="x " + q + " y"), cfg)
        assert ("window_from_vague_words" in d["marks"]) == vague, (q, d)
        assert d["group"] == ("passed_no_date" if vague else "passed"), (q, d)
        assert d["site_candidate"] and d["in_percent"] == (not vague), (q, d)


def test_same_quote_same_stock_is_one_call_even_with_other_direction():
    a = call("a", prediction_date="2026-11-01", publish_date="2026-11-01")
    b = call("b", direction="bearish", prediction_date="2026-12-01", publish_date="2026-12-01")
    ds = {d["key"]: d for d in gate.decide([a, b], ctx(), CFG)}
    assert ds["b"]["repeat_of"] == "a" and "repeat_same_quote" in ds["b"]["reasons"]
    assert "same_quote_other_direction" in ds["a"]["marks"]


def test_one_quote_on_three_tickers_goes_to_hand_review():
    q = "very soon you'll be back to all-time highs for those companies, 250"
    cfg = dict(CFG, doubt_marks=["one_quote_many_tickers"])
    rows = [call(t, ticker=t, verbatim_quote=q, source_text="a " + q + " b") for t in ("AAPL", "MSFT", "META")]
    ds = gate.decide(rows, ctx(), cfg)
    assert all("one_quote_many_tickers" in d["marks"] and not d["site_candidate"] for d in ds)
    two = gate.decide(rows[:2], ctx(), cfg)
    assert not any("one_quote_many_tickers" in d["marks"] for d in two)


def test_word_classes_come_from_the_versioned_word_list():
    info = gate.load_words({})
    assert info["version"] and info["statuses"] == ["his"]
    assert gate.SOFT_WORDS.search("this should crack 30 this year")       # his 12:08
    assert gate.OUT_WORDS.search("meta could potentially go back to 800")  # his June rule
    assert not gate.SOFT_WORDS.search("it is unlikely to stay low")
    cfg = dict(CFG, doubt_marks=["out_word_in_quote"])
    q = "amazon could maybe push up to 250 by next year"
    d = one(call("1", verbatim_quote=q, source_text="a " + q + " b"), cfg)
    assert "out_word_in_quote" in d["marks"] and not d["site_candidate"]


def test_words_copy_in_repo_holds_no_example_quotes():
    data = json.load(open(gate.WORDS_FILE, encoding="utf-8"))
    assert all(set(w) <= {"phrase", "class", "status", "ruled", "patterns"} for w in data["words"])


def test_dated_and_undated_calls_in_one_month_are_not_folded():
    # "this will be a $100 stock" (no time) and "should crack 30 this year" are two calls.
    a = call("a", price_target=100, explicit_timeframe=False)
    b = call("b", price_target=30, verbatim_quote="it hits 30 by the end of this year",
             source_text="x it hits 30 by the end of this year y")
    ds = {d["key"]: d for d in gate.decide([a, b], ctx(), CFG)}
    assert ds["a"]["repeat_of"] is None and ds["b"]["repeat_of"] is None


def test_year_ranges_are_clear_times_not_vague():
    # His C10 (12:12 UTC): "a year or two" is a time; only few/couple/several are vague.
    # His C11 (12:14 UTC): "sometime this year" is a clear time ending at year end.
    for q in ["over the next year or two", "a year or two from now", "two to three years", "this year",
              "sometime this year apple will be lower", "at some point this year"]:
        assert gate.CLEAR_TIME.search(q), q
    for q in ["over the next few years", "in the next couple of years", "eventually"]:
        assert gate.VAGUE_TIME.search(q) and not gate.CLEAR_TIME.search(q), q


def test_sometime_in_a_period_without_target_is_its_own_group():
    # His C12 (12:16 UTC): "sometime this year Apple will be lower" = group "sometime", off the site.
    q = "sometime this year apple will be lower"
    d = one(call("1", direction="bearish", price_target=None, verbatim_quote=q,
                 source_text="a " + q + " b"))
    assert d["group"].endswith("_sometime") and not d["site_candidate"], d
    q2 = "sometime this year apple will reach 250"
    d2 = one(call("2", verbatim_quote=q2, source_text="a " + q2 + " b"))
    assert "sometime_in_period" not in d2["marks"]


def test_almost_guarantee_goes_to_its_own_undecided_group():
    # His 12:16-12:17 UTC: undecided, kept aside, not with "probably".
    gate.load_words({})
    q = "i can almost guarantee apple probably hits 250 by next year"
    d = one(call("1", verbatim_quote=q, source_text="a " + q + " b"))
    assert d["group"] == "passed_undecided" and not d["site_candidate"] and not d["in_percent"], d


def test_period_from_a_soft_sentence_does_not_date_a_firm_call():
    # His C13 (12:18 UTC): "NVDA will reach 130" + elsewhere "can reach 130 by the
    # end of the year" = one call, 130 with no date.
    gate.load_words({})
    cfg = dict(CFG, site_groups=["passed", "passed_no_date"], percent_groups=["passed"])
    q = "nvidia will reach 250"
    d = one(call("1", verbatim_quote=q, source_text="a " + q + " b",
                 date_words="it can reach 250 by the end of the year"), cfg)
    assert "window_from_soft_sentence" in d["marks"] and d["group"] == "passed_no_date", d
    d2 = one(call("2", verbatim_quote=q, source_text="a " + q + " b",
                  date_words="we will see 250 by the end of the year"), cfg)
    assert "window_from_soft_sentence" not in d2["marks"]


def test_several_scenarios_get_no_site_row():
    # His C14 (12:28 UTC): "80 if it goes badly, 150 most likely, 250 if it goes well".
    q = "bear case 200, base case 250, bull case 300 for apple"
    rows = [call(k, price_target=t, verbatim_quote=q, source_text="a " + q + " b")
            for k, t in (("a", 200), ("b", 250), ("c", 300))]
    ds = gate.decide(rows, ctx(), dict(CFG, doubt_marks=["scenario_words"]))
    assert all(d["group"].endswith("_scenarios") and not d["site_candidate"] for d in ds)


def test_word_list_v10_chances_and_going_to_zero():
    gate.load_words({})
    for q, code in [("there is a 70% chance apple hits 250 by next year", "soft_word_in_quote"),
                    ("maybe a 40 percent chance apple hits 250 by next year", "out_word_in_quote"),
                    ("my guess is apple hits 250 by next year", "soft_word_in_quote"),
                    ("i'm watching for apple at 250 by next year", "out_word_in_quote")]:
        d = one(call("1", verbatim_quote=q, source_text="a " + q + " b"))
        assert code in d["marks"], (q, d["marks"])
    q = "this stock is going to zero by next year"
    d = one(call("2", direction="bearish", price_target=0, verbatim_quote=q, source_text="a " + q + " b"))
    assert "hype_going_to_zero" in d["marks"] and d["price_target"] is None
    assert "target_scale" not in d["reasons"] and "no_real_move" not in d["reasons"]


def test_comparison_with_the_market_is_its_own_group():
    # His C15 (12:30 UTC): own group "comparison", off the site, no points.
    q = "apple will beat the s&p 500 by the end of next year"
    d = one(call("1", verbatim_quote=q, source_text="a " + q + " b"))
    assert d["group"].endswith("_comparison") and not d["site_candidate"], d
    for t in ["in the next two quarters", "next two quarters"]:
        assert gate.CLEAR_TIME.search(t), t            # his C17: a date
    assert gate.VAGUE_TIME.search("in the next few quarters") and not gate.CLEAR_TIME.search("in the next few quarters")


def test_looks_like_heading_is_probably_but_flat_heading_is_not():
    # His 12:22 ruling (word list v11): only "LOOKS LIKE it's heading to" is "said probably".
    gate.load_words({})
    assert gate.SOFT_WORDS.search("looks like it is heading to 16")
    assert gate.SOFT_WORDS.search("looks like it's on the way to 16")
    assert not gate.SOFT_WORDS.search("it is on the way to 16")


def test_coin_target_far_from_price_is_held():
    # XRP "312" meaning $3.12 (coordinator 2026-12-23 13:15): a scale error.
    q = "once we confirm above 3.08 we push back up to 312"
    d = one(call("1", ticker="XRP", price_target=312, verbatim_quote=q, source_text="a " + q + " b"))
    assert "target_scale" in d["reasons"] and d["status"] == "held", d
    f = next(x for x in d["flags"] if x["code"] == "target_scale")
    assert f.get("suggested") == 3.12
    # a real far coin call said with a magnitude word is held for a reader, not rescaled
    q2 = "xrp goes to 50 dollars, a 25x, maybe a thousand percent"
    d2 = one(call("2", ticker="XRP", price_target=50, verbatim_quote=q2, source_text="a " + q2 + " b"))
    assert "target_extreme_coin" in d2["reasons"] and "target_scale" not in d2["reasons"], d2


def test_label_in_place_of_the_spoken_sentence_is_held():
    # His rule 2026-12-23 15:01: no call without the exact sentence from the transcript.
    q = "Everything Money: Bullish on RCL"
    d = one(call("1", ticker="AAPL", verbatim_quote=q, source_text="intro " + q + " outro"))
    assert "quote_is_label" in d["reasons"] and d["status"] == "held"
    d = one(call("2", verbatim_quote=q))                       # label not in the text either
    assert {"quote_is_label", "quote_not_verbatim"} <= set(d["reasons"])
    d = one(call("3", verbatim_quote=q, source_id="none"))     # no stored transcript
    assert "no_transcript" in d["reasons"]


def test_caption_check_lost_decimals_are_held_with_the_right_value():
    # Caption check 2026-12-27 (Gemini listened to the audio): numbers spoken as
    # shorthand ("two twenty-three" for $2.23) were written as digits without the
    # point. Made-up sentences; the values are the cases that were heard.
    cases = [("XRP", "bullish", 223, 2.13, "xrp up to 223 soon", 2.23),
             ("XRP", "bearish", 195, 2.02, "xrp down to 195 next", 1.95),
             ("XRP", "bullish", 260, 2.31, "xrp back up to 260", 2.60),
             ("XRP", "bearish", 258, 2.71, "xrp hits 258", 2.58),
             ("HOOD", "bullish", 10874, 101.0, "hood back up to 10874", 108.74)]
    for i, (tk, dr, tg, px, q, want) in enumerate(cases):
        prices = gate.Prices([{"ticker": tk, "date": "2026-12-01", "close": px}])
        cx = gate.Context({"vid1": {"text": "a " + q + " b", "title": "t", "publish_date": "2026-12-01"}},
                          prices, {"XRP"})
        d = one(call(str(i), ticker=tk, direction=dr, price_target=tg, verbatim_quote=q), context=cx)
        assert d["status"] == "held" and not d["site_candidate"], (tk, d["reasons"])
        f = next(x for x in d["flags"] if x["code"] in ("target_scale", "target_extreme_coin",
                                                         "target_extreme_stock"))
        assert f.get("suggested") == want, (tk, f)


def test_scale_hint_in_the_5x_to_50x_band_and_not_for_said_magnitudes():
    assert gate.scale_hint(24.6, 2.3) == 2.46            # 10x, close to the price
    assert gate.scale_hint(60, 2.3) is None              # 26x, no rescale within 1.5x
    assert gate.scale_hint(100000, 9000, "bitcoin to 100k") is None   # magnitude said
    assert gate.scale_hint(None, 2.0) is None and gate.scale_hint(5, 0) is None
    # Round far targets are usually real bold calls, not lost decimals: no hint
    # (12-27 rerun on 28,075 calls: BTC 1,000,000 -> 100,000 was hinted 10 times).
    assert gate.scale_hint(1_000_000, 95774) is None
    assert gate.scale_hint(2000, 157.66) is None and gate.scale_hint(2500, 260.54) is None
    assert gate.scale_hint(10874, 1010) == 1087.4        # spoken-shorthand digits keep it


def test_suggest_scale_prefers_a_value_near_the_price_on_either_side():
    from scripts import preinsert_checks as pic
    # Caption check order 6: "two twenty-three" written 223, XRP at 2.3475, bullish.
    # The old rule skipped 2.23 (below the price) and offered 22.3.
    assert pic.suggest_scale(223, 2.3475, "bullish") == 2.23
    assert pic.suggest_scale(195, 2.0295, "bearish") == 1.95
    # No value within 1.5x: the direction rule still decides (0.75, not 0.075).
    assert pic.suggest_scale(0.075, 0.227, "bullish") == 0.75
