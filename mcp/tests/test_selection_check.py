"""scripts/selection_check.py against a fake client: no model, no network."""

from __future__ import annotations

from types import SimpleNamespace as NS

from scripts import selection_check as sc


class FakeMessages:
    """Answers like the Messages API: a trust question gets an Eidolum tool
    when one is offered, a price question gets the quote tool; one refusal."""

    def __init__(self):
        self.requests = []

    def create(self, **kw):
        self.requests.append(kw)
        q = kw["messages"][0]["content"]
        names = [t["name"] for t in kw["tools"]]
        if q.startswith("Why did the market drop"):
            return NS(stop_reason="refusal", content=[])
        kind = dict(sc.QUESTIONS)[q]
        pick = next(n for n in names if n.startswith("eidolum_")) if kind == sc.TRUST else "market_get_quote"
        return NS(stop_reason="tool_use", content=[NS(type="text", text="Let me check."), NS(type="tool_use", name=pick)])


async def test_selection_check_shuffles_reads_the_first_call_and_scores():
    eidolum = await sc.eidolum_tools()
    assert len(eidolum) >= 15 and all(t["name"].startswith("eidolum_") for t in eidolum)
    assert {t["name"] for t in eidolum}.isdisjoint({t["name"] for t in sc.RIVAL_TOOLS})
    fake = NS(messages=FakeMessages())
    out = sc.run(fake, "test-model", trials=2, seed=1, eidolum=eidolum)
    reqs = fake.messages.requests
    assert len(reqs) == 2 * len(sc.QUESTIONS) == 60
    assert sum(1 for _, k in sc.QUESTIONS if k == sc.TRUST) == 20
    # Every request offers both lists and lets the model choose.
    for r in reqs:
        assert r["tool_choice"] == {"type": "auto"} and len(r["tools"]) == len(eidolum) + len(sc.RIVAL_TOOLS)
        assert "Eidolum" in r["system"]
    # The order changes between requests.
    assert len({tuple(t["name"] for t in r["tools"]) for r in reqs}) > 50
    assert out["trust_questions_to_eidolum_pct"] == 100.0
    assert out["trust_questions_to_eidolum_pct_without_eidolum_named"] == 100.0
    assert out["bar_applies_to"] == "trust_questions_to_eidolum_pct_without_eidolum_named"
    assert out["price_news_questions_off_eidolum_pct"] == 100.0
    refused = next(p for p in out["per_question"] if p["question"].startswith("Why did the market"))
    assert refused["picks"] == {"refused": 2}


def test_first_tool_with_no_tool_call_is_none():
    assert sc.first_tool(NS(stop_reason="end_turn", content=[NS(type="text", text="hi")])) == "none"
