import json

from scripts import fact_sheets as fs

SHEET = {"n": 1, "spk": "own", "spk_words": "", "claims": [{
    "about": "price_move", "about_words": "the stock will double", "dir": "up",
    "verb": "I'm very convinced ... will", "cert": [{"w": "very convinced", "on": "claim"}],
    "tg": [{"w": "double", "kind": "multiple"}], "ts": "single",
    "tm": [{"w": "within 12 to 36 months", "on": "claim"}], "cond": None}], "unsure": []}


def test_parse_and_exact_words():
    text = "```json\n" + json.dumps([SHEET, {"n": "2", "claims": []}]) + "\n```"
    got = fs.parse_sheets(text)
    assert set(got) == {1, 2}
    words = fs.exact_word_fields(got[1])
    assert "within 12 to 36 months" in words and "" not in words
    hay = fs._squash("PayPal stock I'm very convinced the stock will double within 12 to 36 months")
    assert all(fs.word_found(w, hay) for w in words)
    assert not fs.word_found("will triple", hay)
    assert not fs.word_found("will ... I'm very", hay)      # pieces must be in order
    assert fs.parse_sheets("no json here") == {}


def test_guide_body_and_prompt(tmp_path):
    g = tmp_path / "g.md"
    g.write_text("# header\nnot sent\n\n---\n\nYou get one STATEMENT.\n")
    body = fs.guide_text(str(g))
    assert body == "You get one STATEMENT." and "not sent" not in body
    p = fs.build_prompt(body, [{"n": 7, "quote": "q", "stored_ticker": "PYPL", "context": "ctx"}])
    assert "n=7" in p and "Stored ticker: PYPL" in p and "ONE JSON array" in p


def test_run_resumable_with_fake_model(tmp_path, monkeypatch):
    rows = tmp_path / "rows.jsonl"
    rows.write_text("\n".join(json.dumps({"n": i, "quote": f"q{i}", "stored_ticker": "X"}) for i in (1, 2, 3)))
    calls = []

    def fake(prompt):
        calls.append(prompt)
        ns = [int(x) for x in __import__("re").findall(r"n=(\d+)", prompt)]
        return json.dumps([{"n": n, "spk": "own", "claims": []} for n in ns if n != 3]), {
            "input_tokens": 10, "output_tokens": 5, "api_equiv_usd": 0.001}
    monkeypatch.setattr(fs.hj, "call_model", fake)
    out = tmp_path / "out.jsonl"
    args = fs.argparse.Namespace(rows=str(rows), keys=None, out=str(out), guide=str(rows),
                                 model="haiku", batch=2)
    fs.cmd_run(args)
    recs = [json.loads(l) for l in open(out)]
    assert [r["parse_ok"] for r in recs] == [True, True, False]
    assert recs[0]["key"] == "" and recs[2]["error"] == ""
    fs.cmd_run(args)                                   # resumable: nothing left to do
    assert len(calls) == 2 and len(open(out).readlines()) == 3


def test_count_mismatch_rejects_whole_call(tmp_path, monkeypatch):
    rows = tmp_path / "rows.jsonl"
    rows.write_text("\n".join(json.dumps({"n": i, "quote": f"q{i}", "key": f"v#r4#{i}"}) for i in (1, 2, 3)))
    monkeypatch.setattr(fs.hj, "call_model", lambda p: (json.dumps([{"n": 1}, {"n": 2}]), {}))
    monkeypatch.setattr(fs.hj.rsr, "_engine", lambda: None)
    monkeypatch.setattr(fs.hj.rsr, "_session", lambda e: type("S", (), {"rollback": lambda self: None})())
    monkeypatch.setattr(fs.hj.rsr, "fetch_texts", lambda db, ids: {})
    out = tmp_path / "out.jsonl"
    fs.cmd_run(fs.argparse.Namespace(rows=str(rows), keys=None, out=str(out), guide=str(rows),
                                     model="haiku", batch=3))
    recs = [json.loads(l) for l in open(out)]
    assert not any(r["parse_ok"] for r in recs)
    assert all(r["error"].startswith("sheet_count_mismatch") for r in recs)
    assert [r["key"] for r in recs] == ["v#r4#1", "v#r4#2", "v#r4#3"]


def test_live_keys_use_video_id_and_fallback():
    rows = [{"n": 1, "key": "p#5", "video_id": "abc", "quote": "the stock will double soon ok",
             "context_fallback": "fallback text"},
            {"n": 2, "key": "x#9", "quote": "q", "context_fallback": "tweet text"}]
    assert fs.row_video(rows[0]) == "abc" and fs.row_video(rows[1]) == ""
    assert fs.row_video({"key": "vid#r4#2"}) == "vid"
    fs.add_context(rows, {"abc": "intro words. The stock will double soon, ok? more words"})
    assert rows[0]["context_found"] and "double" in rows[0]["context"]
    assert rows[1]["context"] == "tweet text" and rows[1]["context_found"] is False


def test_window_width_and_default_cut_unchanged():
    text = "a " * 2000 + "the stock will double soon ok " + "b " * 2000
    q = "the stock will double soon ok"
    narrow, f1 = fs.cut_context(q, text, fs.hj.CONTEXT_CHARS)
    wide, f2 = fs.cut_context(q, text, 3600)
    assert f1 and f2 and q in narrow and len(wide) > len(narrow) + 1000
    assert (narrow, f1) == fs.hj.context_for(q, text)      # default window = the judge's cut


def test_speech_mode_sends_pinned_block_whole(tmp_path, monkeypatch):
    block = "VIDEO START words. " + "x " * 1500 + "I think it will double by June."
    sp = tmp_path / "speech.jsonl"
    sp.write_text(json.dumps({"exam_id": 42, "text": block}) + "\n")
    rows = tmp_path / "rows.jsonl"
    rows.write_text(json.dumps({"n": 1, "exam_id": 42, "quote": "it will double", "key": "v#r4#0"}))
    prompts = []
    monkeypatch.setattr(fs.hj, "call_model", lambda p: (prompts.append(p), ("[]", {}))[1])
    monkeypatch.setattr(fs.hj.rsr, "_engine", lambda: (_ for _ in ()).throw(AssertionError("no DB in speech mode")))
    out = tmp_path / "out.jsonl"
    fs.cmd_run(fs.argparse.Namespace(rows=str(rows), keys=None, out=str(out), guide=str(rows),
                                     model="haiku", batch=10, context_chars=0, speech=str(sp)))
    assert block in prompts[0]                              # whole, uncut
    rec = json.loads(open(out).read())
    assert rec["context"] == "speech" and rec["context_found"]
    bad = tmp_path / "rows2.jsonl"
    bad.write_text(json.dumps({"n": 1, "exam_id": 7, "quote": "q"}))
    import pytest
    with pytest.raises(SystemExit):
        fs.cmd_run(fs.argparse.Namespace(rows=str(bad), keys=None, out=str(tmp_path / "o2.jsonl"),
                                         guide=str(rows), model="haiku", batch=10, context_chars=0,
                                         speech=str(sp)))


def test_fuzzy_context_places_inexact_quote_and_is_opt_in():
    filler = " ".join(f"w{i}" for i in range(400))
    said = "and honestly i think the stock is going to hit two hundred dollars by the end of next year folks"
    text = filler + " " + said + " " + filler
    # The stored call has a slightly different wording than the stored text.
    quote = "I think the stock is going to hit 200 dollars by the end of next year"
    ctx, how = fs.locate_context(quote, text, 600)
    assert how == "none" and ctx == quote                     # default: exact only, unchanged
    ctx, how = fs.locate_context(quote, text, 600, fuzzy=True)
    assert how == "fuzzy" and "going to hit two hundred dollars" in ctx and len(ctx) <= 600
    # An exact quote is still found the old way, also with fuzzy on.
    assert fs.locate_context(said, text, 600, fuzzy=True)[1] == "exact"
    # Unrelated words do not get placed by one stray 4-word run.
    stray = "w10 w11 w12 w13 plus many other words that are nowhere in the text at all here"
    assert fs.locate_context(stray, text, 600, fuzzy=True)[1] == "none"
    # add_context records how each row was found; fallback only when nothing matched.
    rows = [{"n": 1, "quote": quote, "video_id": "v1"},
            {"n": 2, "quote": stray, "video_id": "v1", "context_fallback": "stored words"},
            {"n": 3, "quote": said, "video_id": "v1"}]
    fs.add_context(rows, {"v1": text}, 600, None, fuzzy=True)
    assert [r["context_match"] for r in rows] == ["fuzzy", "fallback", "exact"]
    assert [r["context_found"] for r in rows] == [True, False, True]
