"""Fixed exam for the forecast filters (scripts/prediction_judge/exam).

The first test is the guard: if a judge guideline or the reader prompt
changes, CI fails until an exam record for the new text is added to
exam/results_log.jsonl (exam.py score --record). The rest check the scoring
with small hand-made cases, so a wrong count cannot hide in the arithmetic.
"""
import json

import pytest

from scripts.prediction_judge.exam import exam as e


def test_every_filter_in_use_has_an_exam_record():
    missing = e.unexamined()
    assert not missing, (
        "These filter instructions changed (or are new) and have no exam record. "
        "Run the fixed exam (scripts/prediction_judge/exam/README.md) and add the "
        "result with `exam.py score RUN --baseline APPROVED_RUN --record`:\n  " + "\n  ".join(missing))


def test_guard_sees_a_changed_prompt():
    f = {"judge_v3": {"sha": "aaaa", "source": "x"}}
    log = [{"verdict": "pass", "fingerprints": {"judge_v3": "bbbb"}}]
    assert e.unexamined(f, log) == ["judge_v3 (aaaa, x)"]
    log.append({"verdict": "fail", "fingerprints": {"judge_v3": "aaaa"}})
    assert e.unexamined(f, log), "a failed exam must not unlock the guard"
    log.append({"verdict": "pass", "fingerprints": {"judge_v3": "aaaa"}})
    assert e.unexamined(f, log) == []


def test_exam_set_file_is_clean():
    rows = e.load_exam_set()
    assert not e.check_exam_set(rows)
    # tune = even ids, holdout = odd ids, as in labels_689.csv
    for r in rows:
        if r["origin"].startswith("labels_689"):
            assert r["section"] == ("tune" if r["exam_id"] % 2 == 0 else "holdout")


def test_exam_set_matches_the_label_file():
    import csv
    src = {int(r["prediction_id"]): r["label"]
           for r in csv.DictReader(open(e.HERE.parent / "tuning" / "labels_689.csv"))}
    # After the relabel on the owner's definition v1.16 the exam keeps the earlier label in
    # old_label; that one must still match the label file.
    mine = {r["exam_id"]: (r.get("old_label") or r["label"]).strip().upper()
            for r in e.load_exam_set() if r["origin"].startswith("labels_689")}
    assert mine == src


def test_check_exam_set_catches_problems():
    rows = [{"exam_id": 1, "ref": "1", "section": "tune", "label": "P", "origin": "o"},
            {"exam_id": 1, "ref": "2", "section": "tune", "label": "Q", "origin": "o"},
            {"exam_id": 3, "ref": "3", "section": "open", "label": "", "origin": "o"}]
    errs = " ".join(e.check_exam_set(rows))
    assert "appears 2 times" in errs and "label 'Q'" in errs and "section 'open'" in errs


def test_wilson_and_mcnemar():
    lo, hi = e.wilson(58, 100)
    assert 0.48 < lo < 0.49 and 0.67 < hi < 0.68
    assert e.mcnemar_exact(0, 0) == 1.0
    assert e.mcnemar_exact(0, 6) == pytest.approx(0.03125)


def _rows():
    # 4 real (P,P,C,W) and 4 not (O,B,S,R)
    labs = ["P", "P", "C", "W", "O", "B", "S", "R"]
    return [{"exam_id": i, "label": lab, "stored_direction": "bullish", "section": "holdout",
             "origin": "t"} for i, lab in enumerate(labs)]


def test_outcomes_and_shares():
    v = {0: {"valid": True, "direction": "bullish"},     # P kept
         1: {"valid": False, "reason": "no_anchor"},     # P lost
         2: {"valid": True, "direction": None},          # C kept
         3: {"valid": True, "direction": "bearish"},     # W fixed by flipping
         4: {"valid": True, "direction": "bullish"},     # O let in
         5: {"valid": False, "reason": "operational_not_price"},
         6: {"valid": True, "direction": "bearish"},     # S let in (other direction)
         # 7: missing
         }
    s = e.score_rows(_rows(), v)
    assert s["missing"] == 1
    # passed: 0, 2, 3 (flipped W), 4, 6 -> 5; real among them: 0, 2, 3
    assert s["kept_that_is_real"]["k"] == 3 and s["kept_that_is_real"]["n"] == 5
    assert s["real_that_is_kept"]["k"] == 2 and s["real_that_is_kept"]["n"] == 3
    assert s["not_real_dropped"]["k"] == 1 and s["not_real_dropped"]["n"] == 4
    assert s["by_label"]["W"] == {"flipped": 1}


def test_paired_counts_both_directions():
    rows = _rows()
    base = {i: {"valid": i in (0, 1, 2, 4)} for i in range(8)}
    cand = {i: {"valid": i in (0, 2)} for i in range(8)}
    p = e.paired(rows, cand, base)
    assert p["real_lost"] == 1 and p["real_won"] == 0
    assert p["wrong_let_in_added"] == 0 and p["wrong_let_in_removed"] == 1


def test_gate_rules():
    bars = {"max_missing": 0, "floor_kept_that_is_real": None, "floor_real_that_is_kept": 80,
            "max_net_loss_share": 0.03, "min_allowed": 2}
    rep = {"sections": {"gate": {"missing": 0, "kept_that_is_real": {"pct": 75.0, "n": 100},
                                 "real_that_is_kept": {"pct": 79.0, "n": 100},
                                 "not_real_dropped": {"pct": 90.0, "n": 300}}},
           "paired_gate": {"real_lost": 5, "real_won": 1, "wrong_let_in_added": 0, "wrong_let_in_removed": 0}}
    g = e.gate(rep, bars)
    assert g["verdict"] == "fail"
    assert any("under the floor 80" in x for x in g["fails"])
    assert any("loses 4 more real" in x for x in g["fails"])
    rep["sections"]["gate"]["real_that_is_kept"]["pct"] = 85.0
    rep["paired_gate"]["real_lost"] = 3
    assert e.gate(rep, bars)["verdict"] == "pass"


def test_two_stage_pipeline_only_keeps_what_both_keep():
    rows = [{"exam_id": i, "stored_direction": "bullish"} for i in range(4)]
    s1 = {0: {"valid": True}, 1: {"valid": True}, 2: {"valid": False}, 3: {"valid": True, "direction": "bearish"}}
    s2 = {0: {"valid": True}, 1: {"valid": False}}
    f = e.combine([s1, s2], rows)
    assert f[0]["valid"] and not f[1]["valid"] and not f[2]["valid"]
    assert f[3]["direction"] == "bearish"      # stopped at stage 1, flipped
    f = e.combine([s1, {0: {"valid": True}}], rows)
    assert f[1] is None, "kept by stage 1 but never answered by stage 2 = missing"


def test_reader_rows_become_verdicts():
    rows = [{"exam_id": 1, "video_id": "v", "ticker": "GOOG", "stored_direction": "bullish"},
            {"exam_id": 2, "video_id": "v", "ticker": "TSLA", "stored_direction": "bullish"},
            {"exam_id": 3, "video_id": "v", "ticker": "AAPL", "stored_direction": "bullish"}]
    outputs = {"v": [{"ticker": "$googl", "direction": "bullish"}, {"ticker": "TSLA", "direction": "bearish"}]}
    v = e.reader_verdicts(rows, outputs, lambda x: x)
    assert v[1]["valid"] and v[1]["direction"] == "bullish"
    assert v[2]["direction"] == "bearish"
    assert not v[3]["valid"]


def test_end_to_end_with_a_fake_model(tmp_path, monkeypatch):
    """snapshot rows -> run a 1-stage pipeline with a fake model -> score."""
    exam = [{"exam_id": i, "ref": str(i), "section": "holdout" if i % 2 else "tune",
             "origin": "t", "label": lab, "labeller": "x", "label_rev": "x"}
            for i, lab in enumerate(["P", "O", "P", "B", "S", "P"], start=10)]
    snap = tmp_path / "snap"
    snap.mkdir()
    with open(snap / "rows.jsonl", "w") as f:
        for r in exam:
            f.write(json.dumps({"exam_id": r["exam_id"], "ref": r["ref"], "source": "youtube",
                                "ticker": "NVDA", "stored_direction": "bullish",
                                "quote": f"quote {r['exam_id']}", "context": "ctx"}) + "\n")
    monkeypatch.setattr(e, "load_exam_set", lambda path=None: [dict(r) for r in exam])
    manifest = {str(r["exam_id"]): e.row_hash(json.loads(ln))
                for r, ln in zip(exam, open(snap / "rows.jsonl"))}
    mpath = tmp_path / "manifest.json"
    mpath.write_text(json.dumps(manifest))
    monkeypatch.setattr(e, "MANIFEST", mpath)
    prompt = tmp_path / "p.md"
    prompt.write_text("Judge these.\n{candidates}\n")
    pipe = tmp_path / "pipe.json"
    pipe.write_text(json.dumps({"name": "fake", "covers": [], "stages": [
        {"n": 1, "prompt": str(prompt), "model": "haiku", "call": "judge", "with_direction": True}]}))
    seen = []

    def fake_call(text):
        import re
        ids = [int(x) for x in re.findall(r"id=(\d+)", text)]
        seen.append(text)
        # keeps even ids only
        return json.dumps([{"id": i, "valid": i % 2 == 0, "reason": "forecast" if i % 2 == 0 else "no_anchor",
                            "direction": "bullish"} for i in ids]), {"api_equiv_usd": 0.01}

    monkeypatch.setattr(e, "_caller", lambda kind, model: fake_call)
    run = tmp_path / "run"
    assert e.main(["run", str(snap), str(pipe), str(run)]) == 0
    assert "Stored direction: bullish" in seen[0] and "quote 10" in seen[0]
    bars = tmp_path / "bars.json"
    bars.write_text(json.dumps({"max_missing": 0, "floor_kept_that_is_real": None,
                                "floor_real_that_is_kept": None, "max_net_loss_share": 0.03, "min_allowed": 2}))
    monkeypatch.setattr(e, "BARS", bars)
    e.main(["score", str(run)])
    rep = json.loads((run / "report.json").read_text())
    # gate = holdout rows 11 (O), 13 (B), 15 (P): kept none (all odd) -> real kept 0/1
    g = rep["sections"]["gate"]
    assert g["real_that_is_kept"] == {"k": 0, "n": 1, "pct": 0.0, "ci95": g["real_that_is_kept"]["ci95"]}
    assert g["not_real_dropped"]["k"] == 2
    assert "drop_reasons" not in rep["sections"]["sealed"]
    # a baseline over other rows is refused, not compared
    other = tmp_path / "other"
    other.mkdir()
    (other / "final_verdicts.jsonl").write_text(json.dumps({"exam_id": 10, "valid": True}) + "\n")
    assert e.main(["score", str(run), "--baseline", str(other)]) == 2
    assert e.main(["score", str(run), "--baseline", str(run)]) == 0
    # a changed row is refused
    lines = (snap / "rows.jsonl").read_text().splitlines()
    lines[0] = lines[0].replace("quote 10", "quote 10 edited")
    (snap / "rows.jsonl").write_text("\n".join(lines) + "\n")
    with pytest.raises(SystemExit):
        e.main(["run", str(snap), str(pipe), str(tmp_path / "run2")])


def test_sealed_rows_are_never_listed(tmp_path):
    with pytest.raises(SystemExit):
        e.main(["misses", str(tmp_path), str(tmp_path), "--section", "sealed"])


def test_relabelled_rows_are_shown_apart():
    rel = e.load_relabelled()
    assert {608449, 616685, 609373} <= rel
    ids = {r["exam_id"] for r in e.load_exam_set()}
    assert rel <= ids
    exam = [{"exam_id": 1, "ref": "1", "section": "holdout", "origin": "o", "label": "P"},
            {"exam_id": 2, "ref": "2", "section": "holdout", "origin": "o", "label": "O"}]
    cand = {1: {"keep": True}, 2: {"keep": True}}
    rep = e.build_report(exam, {1: "bullish", 2: "bullish"}, cand, None, json.loads(e.BARS.read_text()),
                          relabelled={2})
    assert rep["relabelled_in_gate"] == 1
    assert rep["sections"]["gate_without_relabelled"]["rows"] == 1


def test_reader_run_is_scored_on_the_videos_it_read():
    exam = [{"exam_id": 1}, {"exam_id": 2}, {"exam_id": 3}]
    assert e.rows_for_run(exam, {"kind": "reader"}, {1: "bullish"}) == [{"exam_id": 1}]
    assert e.rows_for_run(exam, {"pipeline": "x"}, {1: "bullish"}) == exam


def test_second_opinion_prompt_and_score(tmp_path, monkeypatch):
    from scripts.prediction_judge.exam import second_opinion as so
    exam = [{"exam_id": i, "ref": str(i), "section": "sealed", "origin": "t", "label": lab,
             "labeller": "x", "label_rev": "x"} for i, lab in enumerate(["P", "O", "C", "B", "S"], start=1)]
    monkeypatch.setattr(e, "load_exam_set", lambda path=None: [dict(r) for r in exam])
    snap = tmp_path / "snap"
    snap.mkdir()
    with open(snap / "rows.jsonl", "w") as f:
        for r in exam:
            f.write(json.dumps({"exam_id": r["exam_id"], "ref": r["ref"], "source": "youtube", "ticker": "NVDA",
                                "stored_direction": "bullish", "quote": f"q{r['exam_id']}", "context": "c"}) + "\n")
    prompts = []

    def fake(prompt):
        prompts.append(prompt)
        import re
        ids = [int(x) for x in re.findall(r"id=(\d+)", prompt)]
        return json.dumps([{"id": i, "label": "P" if i in (1, 2) else "O", "direction": "bullish"} for i in ids])

    out = tmp_path / "out"
    a = so.main.__globals__["argparse"].Namespace(snap_dir=str(snap), out_dir=str(out), section="sealed",
                                                  model="m", key_file=None, batch=2, pause=0, prereg=None,
                                                  daily_limit=20)
    assert so.cmd_run(a, call=fake) == 0
    # the model never sees our labels
    assert all("label_rev" not in p and "labeller" not in p for p in prompts)
    assert so.main(["score", str(out), "--snap-dir", str(snap)]) == 0
    rep = json.loads((out / "score.json").read_text())
    # ours real: 1,3 ; gemini real: 1,2 -> disagree on 2 and 3
    assert rep["real_agreement"]["k"] == 3 and rep["disagreements_real"] == 2
    assert len((out / "disagreements.jsonl").read_text().splitlines()) == 2
    assert so.kappa([("a", "a"), ("b", "b")]) == 1.0
    # refuses a run that needs more requests than the daily quota
    a.out_dir, a.batch, a.daily_limit = str(tmp_path / "out2"), 1, 2
    assert so.cmd_run(a, call=fake) == 2


def test_add_manual_reader_miss_rows(tmp_path):
    from types import SimpleNamespace
    from scripts.prediction_judge.exam import exam as ex
    snap = tmp_path / "snap"
    snap.mkdir()
    (snap / "rows.jsonl").write_text("", encoding="utf-8")
    rows = tmp_path / "manual.jsonl"
    m = {"exam_id": 910000001, "ref": "manual:4SNGbskAUXo#1", "ticker": "AVGO", "stored_direction": None,
         "quote": "q", "context": "c", "channel": "x", "video_id": "4SNGbskAUXo"}
    rows.write_text(json.dumps(m) + "\n", encoding="utf-8")
    tr = tmp_path / "t.jsonl"
    tr.write_text(json.dumps({"video_id": "4SNGbskAUXo", "text": "c q"}) + "\n", encoding="utf-8")
    assert ex.cmd_add_manual(SimpleNamespace(snap_dir=str(snap), rows=str(rows), transcripts=str(tr))) == 0
    s = ex.load_snapshot(snap)
    assert 910000001 in s and ex.check_snapshot(s, json.loads((snap / "manifest.json").read_text())) == []
    assert "reader_miss" in ex.READER_ORIGINS
    assert ex.is_manual({"ref": "manual:4SNGbskAUXo#1"}) and not ex.is_held({"ref": "manual:4SNGbskAUXo#1"})
    # a ref that does not match exam_set.csv is refused
    bad = dict(m, ref="manual:other#1")
    rows.write_text(json.dumps(bad) + "\n", encoding="utf-8")
    import pytest
    with pytest.raises(SystemExit):
        ex.cmd_add_manual(SimpleNamespace(snap_dir=str(snap), rows=str(rows), transcripts=None))


def test_second_opinion_meta_written_when_stopped(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts.prediction_judge.exam import second_opinion as so

    def busy(prompt):
        raise RuntimeError("HTTP Error 503: high demand")

    snap = tmp_path / "snap"
    snap.mkdir()
    import scripts.prediction_judge.exam.exam as ex
    rows = [r for r in ex.load_exam_set() if r["section"] == "sealed"][:3]
    with open(snap / "rows.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps({"exam_id": r["exam_id"], "ref": r["ref"], "source": "youtube", "ticker": "X",
                                "stored_direction": "bullish", "quote": "q", "context": "c"}) + "\n")
    a = SimpleNamespace(snap_dir=str(snap), out_dir=str(tmp_path / "o"), section="sealed", model="m",
                        key_file=None, batch=25, pause=0, prereg=None, daily_limit=2, limit=None)
    monkeypatch.setattr(so.time, "sleep", lambda s: None)  # restored after the test
    assert so.cmd_run(a, call=busy) == 3
    meta = json.loads((tmp_path / "o" / "meta.json").read_text())
    assert meta["status"] == "stopped_request_cap" and meta["failed_requests"] == {"503": 2}


def test_exam_set_has_one_line_ending():
    # Mixed CRLF/LF lines once slipped in when rows were appended from Linux.
    from scripts.prediction_judge.exam import exam as ex
    raw = ex.EXAM_SET.read_bytes()
    crlf = raw.count(b"\r\n")
    lf = raw.count(b"\n")
    assert crlf in (0, lf), f"{lf - crlf} LF-only lines among {crlf} CRLF lines"


def test_hand_videos_item_level_matching():
    """One video, two separate ETH calls far apart: a reader item near the first
    finds only the first; an item near an O passage is an extra sorted as hand_O."""
    from scripts.prediction_judge.exam import hand_videos as hv
    pad = "x " * 400
    text = ("intro " + pad + "if we close above 4620 I expect another leg up " + pad
            + "ETH is a great project honestly " + pad + "so 4800 plus 80% is about 8640 " + pad)
    texts = {"v1": text}
    o_start = text.index("ETH is a great")
    items = [{"video_id": "v1", "label": "O", "ticker": "ETH", "start": o_start, "end": o_start + 20}]
    rows = [
        {"exam_id": 1, "video_id": "v1", "ticker": "ETH", "stored_direction": "bullish",
         "quote": "if we close above 4620 I expect another leg up", "label": "C", "section": "tune"},
        {"exam_id": 2, "video_id": "v1", "ticker": "ETH", "stored_direction": "bullish",
         "quote": "so 4800 plus 80% is about 8640", "label": "P", "section": "tune"},
    ]
    preds = [
        {"ticker": "ETH", "kind": "conditional", "direction": "bullish", "speaker": "host",
         "verbatim_quote": "If we close above 4620"},           # case differs: still placed
        {"ticker": "ETH", "kind": "forecast", "direction": "bullish", "speaker": "host",
         "verbatim_quote": "ETH is a great project honestly"},  # near the O passage only
        {"ticker": "ETH", "kind": "opinion", "direction": "bullish", "speaker": "host",
         "verbatim_quote": "so 4800 plus 80%"},                 # not an insert candidate
    ]

    def cands(ps):
        return [p for p in ps if p["kind"] in ("forecast", "conditional")]

    rep = hv.score(texts, items, rows, {"v1": preds}, cands)
    assert rep["rows"]["1"]["status"] == "found"
    assert rep["rows"]["2"]["status"] == "missed"
    assert rep["real_found"] == 1 and rep["real_rows"] == 2
    assert rep["extras"] == 1 and rep["extras_by_hand_label"] == {"hand_O": 1}


def test_reader_extra_rules_go_before_the_videos(tmp_path, monkeypatch):
    from scripts.prediction_judge.exam import exam as ex
    f = tmp_path / "extra.txt"
    f.write_text("EXTRA RULE LINE\n", encoding="utf-8")
    monkeypatch.setenv("EXAM_READER_EXTRA_RULES", str(f))
    extra = ex._extra_rules()
    out = ex._with_extra("RULES\nVIDEOS TO CLASSIFY:\n[v1]", extra)
    assert out.index("EXTRA RULE LINE") < out.index("VIDEOS TO CLASSIFY:")
    monkeypatch.delenv("EXAM_READER_EXTRA_RULES")
    assert ex._extra_rules() is None
    assert ex._with_extra("P", None) == "P"


def test_hand_videos_build_keeps_videos_with_no_hand_items(tmp_path, capsys):
    """A whole video read by hand with nothing found is still a hand-read video:
    its reader items must count as extras, so build must not drop it."""
    from scripts.prediction_judge.exam import hand_videos as hv
    t = tmp_path / "t.jsonl"
    t.write_text(json.dumps({"video_id": "v1", "transcript": "abc NVDA to 200 next year"}) + "\n"
                 + json.dumps({"video_id": "v2", "transcript": "nothing here"}) + "\n", encoding="utf-8")
    h = tmp_path / "h.csv"
    h.write_text("video_id,label,ticker,locator,char_offset\nv1,P,NVDA,NVDA to 200,4\n", encoding="utf-8")
    assert hv.main(["build", str(tmp_path / "snap"), "--transcripts", f"{t}:g1", "--hand-list", str(h)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert [ln.split(",")[0] for ln in lines[1:]] == ["v1", "v2"]
    assert lines[2].split(",")[1] == "g1" and lines[2].split(",")[4:] == ["0", "0"]


def test_hand_videos_fresh_set_uses_hand_items_as_rows(tmp_path, monkeypatch):
    """A fresh hand-read set has no exam rows: each P/C item of the hand list is one
    real row, and its pins live in their own file so the first set is untouched."""
    from scripts.prediction_judge.exam import hand_videos as hv
    monkeypatch.setattr(hv, "HERE", tmp_path)
    text = "intro " + "x " * 300 + "NVDA goes to 200 by June " + "x " * 300 + "NVDA is a nice company"
    t = tmp_path / "t.jsonl"
    t.write_text(json.dumps({"video_id": "v1", "text": text}) + "\n", encoding="utf-8")
    h = tmp_path / "h.csv"
    o1, o2 = text.index("NVDA goes"), text.index("NVDA is")
    h.write_text("video_id,label,ticker,direction,locator,char_offset\n"
                 f"v1,P,NVDA,bullish,NVDA goes to 200,{o1}\nv1,O,NVDA,,NVDA is a nice,{o2}\n", encoding="utf-8")
    snap = tmp_path / "snap"
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert hv.main(["build", str(snap), "--set", "fresh1", "--transcripts", str(t), "--hand-list", str(h)]) == 0
    (tmp_path / "hand_read_videos_fresh1.csv").write_text(buf.getvalue(), encoding="utf-8")
    assert (snap / "hand_videos_fresh1" / "items.jsonl").exists()
    assert not (snap / "hand_videos").exists()
    texts, items = hv.load_frozen(snap, name="fresh1")
    rows = hv.item_rows(items)
    assert [r["label"] for r in rows] == ["P"] and rows[0]["stored_direction"] == "bullish"
    preds = [{"ticker": "NVDA", "kind": "forecast", "direction": "bullish", "verbatim_quote": "NVDA goes to 200 by June"},
             {"ticker": "NVDA", "kind": "forecast", "direction": "bullish", "verbatim_quote": "NVDA is a nice company"}]
    rep = hv.score(texts, items, rows, {"v1": preds}, lambda ps: ps)
    assert rep["real_rows"] == 1 and rep["real_found"] == 1
    assert rep["extras"] == 1 and rep["extras_by_hand_label"] == {"hand_O": 1}
    import pytest
    with pytest.raises(SystemExit):
        hv.set_paths("../x")


def test_hand_videos_fresh_rows_keep_every_ticker_of_one_sentence():
    """Five tickers named in one sentence are five real rows, not one: the row id
    carries the ticker, and a true duplicate (same video, start and ticker) stops."""
    from scripts.prediction_judge.exam import hand_videos as hv
    items = [{"video_id": "v1", "start": 100, "end": 160, "ticker": t, "label": "P", "direction": "bullish"}
             for t in ("AMD", "NVDA", "TSM", "AVGO", "MU")]
    items.append({"video_id": "v1", "start": 100, "end": 160, "ticker": "INTC", "label": "O"})
    rows = hv.item_rows(items)
    assert len(rows) == 5 and len({r["exam_id"] for r in rows}) == 5
    import pytest
    with pytest.raises(SystemExit):
        hv.item_rows(items[:1] * 2)


def test_speech_run_refuses_a_file_that_is_not_the_pinned_one(tmp_path):
    (tmp_path / "speech_v3.jsonl").write_text('{"exam_id": 1, "text": "quote: x"}\n', encoding="utf-8")
    (tmp_path / "x_sample250_rows.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="not the pinned"):
        e.load_speech(tmp_path, {})


def test_speech_rows_are_rendered_whole_with_the_readers_note():
    long = "quote: AAPL to 300 by June\n" + "x" * 5000 + " [[the quoted place]]"
    row = {"exam_id": 7, "ticker": "AAPL", "source": "youtube", "stored_direction": "bullish",
           "quote": "AAPL to 300", "context": "summary", "speech": long}
    out = e.render([row], True, 1200)
    assert out.startswith(e.SPEECH_NOTE)
    assert "[[the quoted place]]" in out and "Extracted quote" not in out and "summary" not in out


def test_label_guide_holds_every_ruling_named_in_label_rev():
    import re
    from pathlib import Path
    guide = (Path(e.__file__).parent / "label_guide_v3.md").read_text(encoding="utf-8")
    revs = {r.get("label_rev", "") for r in e.load_exam_set()}
    for rev in revs:
        for a, b in re.findall(r"C(\d+)-(\d+)", rev):
            for n in range(int(a), int(b) + 1):
                assert f"C{n} " in guide, f"label_rev {rev} names C{n}, which the guide does not hold"
