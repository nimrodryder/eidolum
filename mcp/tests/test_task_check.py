"""Part E runner (scripts/task_check.py), checked without a model."""

from __future__ import annotations

from types import SimpleNamespace

from scripts import task_check as tc


def test_the_question_set_is_20_fixture_and_5_live_each_needing_two_calls():
    tasks = tc.load_tasks()
    assert [t["kind"] for t in tasks].count("fixture") == 20
    assert [t["kind"] for t in tasks].count("live") == 5
    assert len({t["id"] for t in tasks}) == 25
    assert all(len(t["path"]) >= 2 and t["answer"] for t in tasks)


def test_answers_compare_the_way_a_person_reads_them():
    assert tc.is_right("46", "46.0") and tc.is_right(" 70.8% ", "70.8")
    assert tc.is_right("nathan race.", "Nathan Race") and tc.is_right("**NVDA**", "NVDA")
    assert not tc.is_right("NOT_FOUND", "NVDA") and not tc.is_right(None, "8")
    assert tc.extract_response("a <response>1</response> b <response>2</response>") == "2"


async def test_every_fixture_question_is_solvable_from_the_tools_output():
    tasks = tc.load_tasks(kinds={"fixture"})
    for view in ("text", "structured"):
        rows = await tc.solve(tasks, view)
        assert [r["errors"] for r in rows] == [[]] * 20
        assert all(r["found"] for r in rows if r["id"] not in tc.CHECKS)


class _Block(SimpleNamespace):
    pass


class _FakeMessages:
    """Two turns: call the leaderboard, then answer."""

    def __init__(self):
        self.seen = []

    def create(self, **kw):
        self.seen.append(kw)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=50)
        if len(self.seen) == 1:
            return SimpleNamespace(stop_reason="tool_use", usage=usage, content=[
                _Block(type="tool_use", id="t1", name="eidolum_leaderboard", input={})])
        return SimpleNamespace(stop_reason="end_turn", usage=usage, content=[
            _Block(type="text", text="Nathan Race leads. <response>Nathan Race</response>")])


async def test_one_question_records_answer_calls_tokens_and_what_the_model_saw():
    fake = SimpleNamespace(messages=_FakeMessages())
    task = {"id": "x", "kind": "fixture", "question": "Who ranks first?", "answer": "Nathan Race", "path": []}
    r = await tc.run_one(fake, "claude-haiku-5-5", task, "text", instructions=True)
    assert r["right"] and r["given"] == "Nathan Race" and r["ended"] == "end_turn"
    assert (r["input_tokens"], r["output_tokens"]) == (2000, 100)
    assert [c["tool"] for c in r["tool_calls"]] == ["eidolum_leaderboard"] and r["tool_errors"] == 0
    second = fake.messages.seen[1]
    # (the list is shared: the last entry is the answer turn added after the call)
    result = second["messages"][-2]["content"][0]
    assert result["type"] == "tool_result" and "Nathan Race" in result["content"]
    assert not result["content"].lstrip().startswith("{")  # the short text (Part C), not JSON
    assert second["system"].startswith(tc.server_mod.INSTRUCTIONS[:40])
    assert {t["name"] for t in second["tools"]} >= {"eidolum_leaderboard", "eidolum_get_forecaster"}
    s = tc.summarize([r])[0]
    assert (s["right"], s["tokens_per_right_answer"]) == (1, 2100)
