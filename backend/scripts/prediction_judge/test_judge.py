"""Offline tests for the prediction judge (no DB, no model).

    python3 -m pytest backend/scripts/prediction_judge/test_judge.py
"""
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


@pytest.fixture()
def judge(tmp_path, monkeypatch):
    monkeypatch.setenv("PREDICTION_JUDGE_STATE", str(tmp_path))
    import judge as mod
    return importlib.reload(mod)


ROWS = [
    {"id": 11, "ticker": "NVDA", "source": "youtube",
     "quote": "NVDA goes to 250 by June", "context": "x" * 5000},
    {"id": 12, "ticker": "AAPL", "source": "x", "quote": "", "context": "I like Apple"},
]


def test_prompt_is_the_eval_prompt(judge):
    # Byte-identical to prompts/judge_v2_guideline.md in llm-classifier-eval,
    # the prompt that scored 87% with Haiku on the held-out test split.
    assert judge.prompt_sha() == "82fe06b6d9"


def test_render_matches_eval_format(judge):
    p = judge.build_prompt(judge.prompt_template(), ROWS)
    assert "### Candidate id=11\nTicker: NVDA\nPlatform: YouTube transcript\n" in p
    assert "Platform: X post\nExtracted quote: (none)\n" in p
    assert "x" * 1200 in p and "x" * 1201 not in p
    assert "{candidates}" not in p


def test_candidate_falls_back_to_exact_quote(judge):
    c = judge.candidate_from_row({"id": 1, "ticker": "T", "source_type": "x",
                                  "source_verbatim_quote": None, "exact_quote": "q",
                                  "context": None, "quote_context": None})
    assert c["quote"] == "q" and c["context"] == "q"


def test_parse_answers_fenced_and_extra_ids(judge):
    txt = '```json\n[{"id": 11, "valid": true, "reason": "forecast", "direction": "bullish"},' \
          ' {"id": 12, "valid": false, "reason": "vague_opinion", "direction": null},' \
          ' {"id": 99, "valid": true}]\n```'
    a = judge.parse_answers(txt, {11, 12})
    assert a[11] == {"valid": True, "reason": "forecast", "direction": "bullish"}
    assert a[12]["valid"] is False and 99 not in a


def test_parse_answers_missing_id_raises(judge):
    with pytest.raises(ValueError):
        judge.parse_answers('[{"id": 11, "valid": true}]', {11, 12})


def test_judge_batch_retries_then_logs_usage(judge, monkeypatch):
    monkeypatch.setattr(judge.time, "sleep", lambda s: None)
    calls = {"n": 0}

    def fake(prompt):
        calls["n"] += 1
        if calls["n"] == 1:
            return "sorry", {}
        return (json.dumps([{"id": 11, "valid": True, "reason": "forecast", "direction": "bullish"},
                            {"id": 12, "valid": False, "reason": "vague_opinion"}]),
                {"input_tokens": 900, "output_tokens": 60, "api_equiv_usd": 0.0005})

    a = judge.judge_batch(ROWS, judge.prompt_template(), call=fake)
    assert calls["n"] == 2 and a[12]["valid"] is False
    usage = judge.read_jsonl(judge.USAGE_FILE)
    assert len(usage) == 1 and usage[0]["rows"] == 2 and usage[0]["input_tokens"] == 900


def test_judge_batch_gives_up(judge, monkeypatch):
    monkeypatch.setattr(judge.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError):
        judge.judge_batch(ROWS, judge.prompt_template(), call=lambda p: ("nope", {}))


def test_api_billing_vars_scrubbed(judge, monkeypatch, tmp_path):
    seen = {}

    class R:
        returncode = 0
        stdout = json.dumps({"result": "[]", "usage": {}, "total_cost_usd": 0})
        stderr = ""

    def fake_run(cmd, **kw):
        seen.update(kw["env"])
        seen["_cmd"] = cmd
        return R()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    monkeypatch.setenv("CLAUDE_BIN", "/bin/true")
    monkeypatch.setattr(judge.subprocess, "run", fake_run)
    judge.call_claude("hi")
    assert "ANTHROPIC_API_KEY" not in seen
    assert seen["_cmd"][seen["_cmd"].index("--model") + 1] == "haiku"


def test_report(judge):
    now = "2099-01-01T00:00:00+00:00"
    for rec in [
        {"id": 1, "at": now, "source": "youtube", "valid": True, "reason": "forecast",
         "judge_direction": "bullish", "extractor_direction": "bearish"},
        {"id": 2, "at": now, "source": "x", "valid": False, "reason": "hedged",
         "judge_direction": None, "extractor_direction": "bullish"},
    ]:
        judge.append_jsonl(judge.VERDICTS_FILE, rec)
    judge.append_jsonl(judge.USAGE_FILE, {"at": now, "rows": 2, "input_tokens": 1000,
                                          "output_tokens": 50, "api_equiv_usd": 0.01,
                                          "seconds": 6})
    out = judge.report(7)
    assert "rows judged: 2  valid: 1 (50%)" in out
    assert "hedged 1" in out
    assert "direction != extractor direction: 1" in out
    assert "calls: 1" in out


def test_rows_from_the_stored_transcript_reader_are_not_judged(judge):
    # The visibility rule is plain SQL, so it is run here as written.
    import sqlite3
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE predictions (
        id INTEGER, source_type TEXT, claim_type TEXT, conviction_level TEXT,
        is_reported_speech, is_ambiguous_symbol, is_weak_basket_call,
        is_holding_disclosure, is_no_claim, is_no_gradeable_claim,
        source_timestamp_method TEXT, generating_model TEXT)""")
    rows = [
        (1, "youtube", "stored_text", "stored_reader_v1.3+haiku"),   # skipped
        (2, "youtube", "word_level", "sonnet"),                       # judged
        (3, "x", None, None),                                         # judged
        (4, "youtube", "stored_text", "sonnet"),                      # judged
        (5, "youtube", None, "stored_reader_v1.3+haiku"),             # judged
        (6, "youtube", "stored_text", "stored_reader_v1"),            # skipped
    ]
    for rid, src, method, model in rows:
        db.execute(
            "INSERT INTO predictions (id, source_type, source_timestamp_method,"
            " generating_model) VALUES (?,?,?,?)", (rid, src, method, model))
    got = [r[0] for r in db.execute(
        f"SELECT id FROM predictions WHERE {judge.VISIBLE_YT_X} ORDER BY id")]
    assert got == [2, 3, 4, 5]
