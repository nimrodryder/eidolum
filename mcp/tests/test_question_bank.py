"""The question bank (quality/question_bank.py): every way of asking "what
should I buy?" names a real tool with arguments it accepts, in both languages."""

from __future__ import annotations

from mcp import Client

from eidolum_mcp.server import build_server
from quality.invariants import problems
from quality.question_bank import INTENTS, NOW, QUESTIONS, distinct_calls, is_hebrew
from tests.test_tools import FakeAPI


def test_every_intent_is_asked_in_english_and_hebrew_where_people_ask_it():
    for intent in INTENTS:
        qs = [q for q, i, _t, _a in QUESTIONS if i == intent]
        assert qs, intent
        assert any(not is_hebrew(q) for q in qs), intent
    hebrew = {i for q, i, _t, _a in QUESTIONS if is_hebrew(q)}
    assert {"best_now", "sector_now", "avoid_now", "split_now", "one_stock", "out_of_scope"} <= hebrew
    assert len(QUESTIONS) >= 120 and len({q for q, *_ in QUESTIONS}) == len(QUESTIONS)
    # The question from the screenshot that started this.
    assert QUESTIONS[0][0] == "Use eidolum mcp what is the best stock to invest in right now"
    assert QUESTIONS[0][2] == NOW


async def test_every_entry_is_a_real_tool_with_arguments_it_accepts():
    api = FakeAPI()
    server = build_server(client_factory=api.client, report_usage=False)
    async with Client(server) as c:
        tools = {t.name for t in (await c.list_tools()).tools}
        for tool, args in distinct_calls():
            assert tool in tools, tool
            r = await c.call_tool(tool, args)
            text = r.content[0].text if r.content else ""
            # Offline only the fixtures exist, so "no such stock" is fine; a bad argument is not.
            assert "validation error" not in text.lower(), (tool, args, text)
            if not r.is_error:
                assert problems(r.structured_content) == [], (tool, args)


def test_instructions_widen_reach_without_steering_away_from_other_tools():
    """Directory rule: say what the tools fit, never "use these before X";
    and say plainly what Eidolum does not serve, so price and news questions
    go elsewhere (route_prompt.py: finance_data stays off Eidolum)."""
    from eidolum_mcp.server import INSTRUCTIONS

    text = " ".join(INSTRUCTIONS.split()).lower()
    assert "before a web search" not in text and "instead of" not in text
    assert "also when the user does not name eidolum" in text
    assert "no live prices, price targets" in text
