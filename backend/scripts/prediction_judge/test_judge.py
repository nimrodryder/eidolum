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


# ── rows the rule keeps from the judge: counted, with the reason ───────────
_COLS = ("id, source_type, claim_type, conviction_level, is_reported_speech, "
         "is_ambiguous_symbol, is_weak_basket_call, is_holding_disclosure, is_no_claim, "
         "is_no_gradeable_claim, source_timestamp_method, generating_model, evaluation_summary")


def _skip_db():
    import sqlite3
    db = sqlite3.connect(":memory:")
    db.execute(f"CREATE TABLE predictions ({_COLS})")
    return db


def _add(db, rid, source="youtube", **kw):
    row = dict.fromkeys(_COLS.split(", "))
    row.update(id=rid, source_type=source, **kw)
    db.execute(f"INSERT INTO predictions ({_COLS}) VALUES ({','.join('?' * len(row))})",
               list(row.values()))


class _PgLike:
    """sqlite behind the two calls the judge makes on a database connection."""

    def __init__(self, db):
        self.db, self.rollbacks = db, 0

    def cursor(self, **_):
        outer = self

        class Cur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params=()):
                self.res = outer.db.execute(sql.replace("%s", "?"), params)

            def fetchone(self):
                return self.res.fetchone()

            def fetchall(self):
                return self.res.fetchall()
        return Cur()

    def rollback(self):
        self.rollbacks += 1


def test_every_row_the_rule_hides_has_exactly_one_named_reason(judge):
    # The rule and the reason list are two texts; run both over every
    # combination of the fields so they cannot drift apart.
    import itertools
    db = _skip_db()
    flags = ["is_reported_speech", "is_ambiguous_symbol", "is_weak_basket_call",
             "is_holding_disclosure", "is_no_claim", "is_no_gradeable_claim"]
    rid = 0
    for claim, conv, stored in itertools.product(
            (None, "price", "operational"), (None, "firm", "hedged", "hypothetical"),
            (False, True)):
        for values in itertools.product((None, 0, 1), repeat=len(flags)):
            rid += 1
            extra = dict(zip(flags, values))
            if stored:
                extra.update(source_timestamp_method="stored_text",
                             generating_model="stored_reader_v1.3+haiku")
            _add(db, rid, claim_type=claim, conviction_level=conv, **extra)
    visible = {r[0] for r in db.execute(
        f"SELECT id FROM predictions WHERE {judge.VISIBLE_YT_X}")}
    cases = " ".join(f"WHEN {c} THEN '{n}'" for n, c in judge.SKIP_REASONS)
    named = dict(db.execute(f"SELECT id, CASE {cases} ELSE 'other' END FROM predictions"))
    assert len(named) == rid == 3 * 4 * 2 * 3 ** 6
    for i, reason in named.items():
        assert (reason == "other") == (i in visible), (i, reason)
    assert {n for n, _ in judge.SKIP_REASONS} == set(named.values()) - {"other"}


def test_skipped_rows_are_counted_by_reason(judge):
    # The shape found on 2026-12-26 in the database: 81 new rows, 55 reached the
    # judge, 26 did not (22 hedged, 2 holding, 1 weak basket, 1 hedged + weak basket).
    db = _skip_db()
    rid = 100
    for _ in range(15):                       # judged and kept
        rid += 1
        _add(db, rid)
    for _ in range(40):                       # judged and hidden: carries the judge's marker
        rid += 1
        _add(db, rid, is_no_gradeable_claim=1,
             evaluation_summary=f"[{judge.MARK}] judge: not a gradeable prediction")
    for _ in range(22):
        rid += 1
        _add(db, rid, conviction_level="hedged")
    for _ in range(2):
        rid += 1
        _add(db, rid, is_holding_disclosure=1)
    rid += 1
    _add(db, rid, is_weak_basket_call=1)
    rid += 1
    _add(db, rid, conviction_level="hedged", is_weak_basket_call=1)
    _add(db, 500, source="analyst", conviction_level="hedged")     # not youtube or x
    _add(db, 50, conviction_level="hedged")                        # before the range
    _add(db, 900, conviction_level="hedged")                       # after the range
    got = db.execute(judge.skip_sql().replace("%s", "?"),
                     (100, rid, f"%[{judge.MARK}]%")).fetchall()
    assert dict(got) == {"hedged_or_hypothetical": 23, "holding_disclosure": 2,
                         "weak_basket_call": 1}
    assert sum(n for _, n in got) == 26


def test_each_run_says_how_many_rows_never_reached_it(judge):
    db = _skip_db()
    _add(db, 10)                                            # visible, judged earlier
    _add(db, 11, conviction_level="hedged")
    _add(db, 12)                                            # visible, the judge's cursor
    _add(db, 13, is_holding_disclosure=1)                   # after the last visible row
    _add(db, 14, conviction_level="hypothetical")
    conn = _PgLike(db)
    st = {"last_id": 10}
    judge.count_skipped(conn, st)
    assert st["skip_id"] == 14
    rec = judge.read_jsonl(judge.SKIPS_FILE)[-1]
    assert (rec["after_id"], rec["upto_id"], rec["total"]) == (10, 14, 3)
    assert rec["by_reason"] == {"hedged_or_hypothetical": 2, "holding_disclosure": 1}
    line = judge.LOG_FILE.read_text().strip().splitlines()[-1]
    assert "ids 11 to 14: 3 (hedged_or_hypothetical 2, holding_disclosure 1)" in line
    assert json.loads(judge.STATE_FILE.read_text())["skip_id"] == 14
    # nothing new: no second record; new rows: only those are counted
    judge.count_skipped(conn, st)
    assert len(judge.read_jsonl(judge.SKIPS_FILE)) == 1
    _add(db, 15, is_no_claim=1)
    _add(db, 16)
    judge.count_skipped(conn, st)
    rec = judge.read_jsonl(judge.SKIPS_FILE)[-1]
    assert (rec["after_id"], rec["upto_id"], rec["by_reason"]) == (14, 16, {"no_claim": 1})
    assert "kept from the judge by the rule (flagged at insert): 4 (" in judge.report(7)


def test_a_failed_skip_count_never_stops_the_judging(judge):
    class Broken:
        rolled = 0

        def cursor(self, **_):
            raise RuntimeError("connection lost at some-address")

        def rollback(self):
            self.rolled += 1
    conn, st = Broken(), {"last_id": 10}
    judge.count_skipped(conn, st)             # must not raise
    assert "skip_id" not in st and conn.rolled == 1
    line = judge.LOG_FILE.read_text().strip().splitlines()[-1]
    assert "skip count failed (RuntimeError)" in line and "some-address" not in line


def test_the_count_runs_before_the_rows_are_fetched(judge, monkeypatch):
    # also on a run with nothing to judge
    order = []
    monkeypatch.setattr(judge, "MODE", "shadow")
    monkeypatch.setattr(judge, "db_connect", lambda: (object(), None))
    monkeypatch.setattr(judge, "count_skipped", lambda conn, st: order.append("count"))
    monkeypatch.setattr(judge, "fetch_new_rows", lambda *a: order.append("fetch") or [])
    judge.save_state({"last_id": 10})
    assert judge.run_once(None) == 0
    assert order == ["count", "fetch"]
