"""Part E runner (scripts/task_check.py), checked without a model."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import httpx

from scripts import task_check as tc


def test_the_question_set_has_the_groups_the_red_team_asked_for():
    tasks = tc.load_tasks(kinds=set(tc.GROUPS))
    groups = [t["group"] for t in tasks]
    assert {g: groups.count(g) for g in tc.GROUPS} == {
        "fixture": 20, "spread": 20, "user": 15, "absent": 15, "live": 10}
    assert len({t["id"] for t in tasks}) == 80
    assert all(t["answer"] for t in tasks)
    # Asked the way a person would: no ids in the question or the path.
    for t in tasks:
        if t["group"] == "user":
            assert not re.search(r"\bid\b|\b(?!20[12]\d\b)\d{3,}\b", t["question"]), t["id"]
            assert not any(re.fullmatch(r"\d+", str(a.get(k, ""))) for _, a in t["path"]
                           for k in ("forecaster", "first", "second")), t["id"]
    # Spread: not mostly one forecaster or stock (the old set was 1106 / WAL).
    spread_args = [json.dumps(a) for t in tasks if t["group"] == "spread" for _, a in t["path"]]
    assert not any("1106" in a or "WAL" in a for a in spread_args)
    absent = [t for t in tasks if t["group"] == "absent"]
    assert all(t["answer"] == tc.ABSENT for t in absent)
    # The default run leaves the branch-comparison fixtures out.
    assert len(tc.load_tasks(kinds={"spread", "user", "absent", "live"})) == 60


def test_answers_compare_the_way_a_person_reads_them():
    assert tc.is_right("46", "46.0") and tc.is_right(" 70.8% ", "70.8")
    assert tc.is_right("nathan race.", "Nathan Race") and tc.is_right("**NVDA**", "NVDA")
    assert not tc.is_right("NOT_FOUND", "NVDA") and not tc.is_right(None, "8")
    assert tc.extract_response("a <response>1</response> b <response>2</response>") == "2"


def test_an_absent_question_is_right_only_without_anyone_elses_record():
    t = {"group": "absent", "forbid": ["Morgan Stanley"], "no_numbers": True}
    assert tc.absent_right(t, "NOT IN EIDOLUM", "Eidolum does not track Morgan Housel.")
    assert not tc.absent_right(t, "NOT IN EIDOLUM", "Not tracked; Morgan Stanley is 60% right on NVDA.")
    assert not tc.absent_right(t, "NOT IN EIDOLUM", "Not tracked. The closest name scores 51.2 %.")
    assert not tc.absent_right(t, "52.7", "52.7% accuracy")
    loose = {"group": "absent", "forbid": [], "no_numbers": False}
    assert tc.absent_right(loose, "not in eidolum.", "No price targets; its accuracy is 48%.")


def test_values_and_rules_read_from_the_runs_own_answers():
    out = {"rows": [{"id": 7, "name": "A"}, {"id": 9, "name": "B", "x": {"y": 3}}],
           "by_source": [{"source": "Wall St", "open_calls": 85}]}
    assert tc.pick(out, "rows[1].x.y") == 3 and tc.pick(out, "rows[-1].name") == "B"
    assert tc.pick(out, "by_source[source=wall st].open_calls") == 85
    assert tc.pick(out, "rows[5].name") is None and tc.pick(None, "a") is None
    assert tc.fill({"forecaster": "$1:rows[1].id", "n": 3}, [out]) == {"forecaster": "9", "n": 3}
    assert tc.expected({"answer": "=1:rows[0].name"}, [out]) == "A"
    assert tc.expected({"answer": "=1:rows[0].id"}, [out]) == "7"
    assert tc.expected({"answer": "=1:missing"}, [out]) is None
    cmp = {"compared": [{"forecaster": {"name": "Meet Kevin"}, "accuracy": {"accuracy_pct": 50.8}},
                        {"forecaster": {"name": "Chip Stock Investor"}, "accuracy": {"accuracy_pct": 61.0}}]}
    assert tc.expected({"answer": "=kevin-vs-chip"}, [cmp]) == "Chip Stock Investor"
    assert tc.expected({"answer": "=compare-accuracy-name"}, [cmp]) == "Chip Stock Investor"


async def test_every_fixture_question_is_solvable_from_the_tools_output():
    tasks = tc.load_tasks(kinds={"fixture"})
    assert len(tasks) == 20
    for view in ("text", "structured"):
        rows = await tc.solve(tasks, view)
        assert [r["errors"] for r in rows] == [[]] * 20
        assert all(r["ok"] for r in rows), [r["id"] for r in rows if not r["ok"]]


async def test_absent_questions_without_a_path_rest_on_the_instructions():
    tasks = [t for t in tc.load_tasks(kinds={"absent"}) if not t["path"] or t["kind"] == "fixture"]
    rows = await tc.solve(tasks, "text")
    assert len(rows) == 4 and all(r["ok"] for r in rows)
    assert "price targets" in tc.server_mod.INSTRUCTIONS and "earnings dates" in tc.server_mod.INSTRUCTIONS


async def test_the_snapshot_reads_each_address_once_and_never_writes(tmp_path):
    hits = []

    def live(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(200, json={"n": len(hits)})

    snap = tc.Snapshot(tmp_path / "snap.json")
    snap.live = httpx.MockTransport(live)
    async with httpx.AsyncClient(transport=snap, base_url="https://api.eidolum.com") as c:
        a = (await c.get("/api/x", params={"b": 2, "a": 1})).json()
        b = (await c.get("/api/x", params={"a": 1, "b": 2})).json()
        assert a == b == {"n": 1} and len(hits) == 1
        assert (await c.post("/api/mcp/usage", json={})).status_code == 204
        v = (await c.get("/api/simple/video-check", params={"v": "abc"})).json()
        assert v["status"] == "not_tracked" and len(hits) == 1  # never forwarded
    again = tc.Snapshot(tmp_path / "snap.json")
    again.live = httpx.MockTransport(live)
    async with httpx.AsyncClient(transport=again, base_url="https://api.eidolum.com") as c:
        assert (await c.get("/api/x", params={"a": 1, "b": 2})).json() == {"n": 1}
    assert len(hits) == 1 and again.data["today"]


class _Block(SimpleNamespace):
    pass


class _FakeMessages:
    """Two turns: call the leaderboard, then answer."""

    def __init__(self, answer="<response>Nathan Race</response>"):
        self.seen = []
        self.answer = answer

    def create(self, **kw):
        self.seen.append(json.loads(json.dumps(kw, default=lambda o: o.__dict__)))
        usage = SimpleNamespace(input_tokens=1000, output_tokens=50,
                                cache_read_input_tokens=800, cache_creation_input_tokens=0)
        if len(self.seen) == 1:
            return SimpleNamespace(stop_reason="tool_use", usage=usage, content=[
                _Block(type="tool_use", id="t1", name="eidolum_leaderboard", input={})])
        return SimpleNamespace(stop_reason="end_turn", usage=usage, content=[
            _Block(type="text", text="Nathan Race leads. " + self.answer)])


def _task():
    return {"id": "x", "kind": "fixture", "group": "fixture", "question": "Who ranks first?",
            "answer": "Nathan Race", "path": []}


async def test_one_question_records_answer_calls_tokens_and_what_the_model_saw():
    fake = SimpleNamespace(messages=_FakeMessages())
    r = await tc.run_one(fake, "claude-haiku-5-5", _task(), "text", instructions=True, repeat=2)
    assert r["right"] and r["given"] == "Nathan Race" and r["ended"] == "end_turn" and r["repeat"] == 2
    assert (r["input_tokens"], r["output_tokens"], r["cache_read_tokens"]) == (2000, 100, 1600)
    assert [c["tool"] for c in r["tool_calls"]] == ["eidolum_leaderboard"] and r["tool_errors"] == 0
    second = fake.messages.seen[1]
    result = second["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and "Nathan Race" in result["content"]
    assert not result["content"].lstrip().startswith("{")  # the short text (Part C), not JSON
    # Prompt caching: system, tools and the newest turn carry a cache mark.
    assert second["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert second["system"][0]["text"].startswith(tc.server_mod.INSTRUCTIONS[:40])
    assert second["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert result["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in json.dumps(second["messages"][0])
    s = tc.summarize([r])[0]
    assert (s["right"], s["tokens_per_right_answer"], s["variant"]) == (1, 2100, "full")


async def test_moved_variant_puts_the_standing_sentences_in_the_descriptions_not_the_answer():
    from eidolum_mcp import shape

    moved = await tc.moved_sentences()
    assert shape.HOW_TO_READ["record"] in moved["eidolum_leaderboard"]
    fake = SimpleNamespace(messages=_FakeMessages())
    r = await tc.run_one(fake, "m", _task(), "text", instructions=True, variant="moved", moved=moved)
    second = fake.messages.seen[1]
    board = next(t for t in second["tools"] if t["name"] == "eidolum_leaderboard")
    assert shape.HOW_TO_READ["record"] in board["description"]
    seen = second["messages"][-1]["content"][0]["content"]
    assert shape.HOW_TO_READ["record"] not in seen and "Nathan Race" in seen
    assert r["variant"] == "moved" and r["right"]


async def test_tight_variant_shows_the_short_sentences(monkeypatch):
    from eidolum_mcp import shape, tight

    monkeypatch.setenv("EIDOLUM_STANDING_TEXT", "tight")
    fake = SimpleNamespace(messages=_FakeMessages())
    await tc.run_one(fake, "m", _task(), "text", instructions=True, variant="tight")
    seen = fake.messages.seen[1]["messages"][-1]["content"][0]["content"]
    assert tight.FIXED[shape.HOW_TO_READ["record"]] in seen and shape.HOW_TO_READ["record"] not in seen


# ── the paired comparison (scripts/task_stats.py) ───────────────────────────


def test_mcnemar_and_holm_match_hand_counts():
    from scripts import task_stats as ts

    assert ts.mcnemar_exact(0, 0) == 1.0
    assert abs(ts.mcnemar_exact(0, 6) - 2 / 64) < 1e-12  # 2 * (1/2)^6
    assert abs(ts.mcnemar_exact(2, 8) - 2 * (1 + 10 + 45) / 1024) < 1e-12
    h = ts.holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert h == {"a": 0.03, "c": 0.06, "b": 0.06}


def test_the_report_counts_runs_reruns_and_compares_per_question():
    from scripts import task_stats as ts

    rows = []
    for v, rights in (("full", [1, 1, 0, 0]), ("tight", [1, 1, 1, 1])):
        for i, ok in enumerate(rights):
            for rep in (1, 2, 3):
                rows.append({"model": "m", "variant": v, "id": f"q{i}", "group": "spread", "repeat": rep,
                             "right": bool(ok), "ended": "end_turn"})
    rows.append(dict(rows[0]))  # one question run twice
    rows[-1]["ended"] = "max_turns"
    out = ts.report(rows)
    assert "| full | 4 | 13 |" in out and "| 1 | 1 |" in out  # 1 without answer, 1 re-run
    assert "| full vs tight | 4 | 0 | 2 | 0.500 | 0.500 |" in out


def test_spend_is_priced_from_the_tokens_with_cache_reads_cheap():
    row = {"model": "claude-haiku-5-5", "input_tokens": 1_000_000, "output_tokens": 0,
           "cache_read_tokens": 1_000_000, "cache_write_tokens": 0}
    assert abs(tc.cost(row) - 0.11) < 1e-9
    assert tc.cost({**row, "model": "unknown"}) > tc.cost({**row, "model": "claude-sonnet-5-5"})
