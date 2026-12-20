"""Which tool does a model pick first when Eidolum sits next to a big rival?

    pip install anthropic          # not a dependency of the plug-in itself
    ant auth login                 # or set ANTHROPIC_API_KEY
    python scripts/selection_check.py                       # claude-opus-5-5, 2 trials
    python scripts/selection_check.py --model claude-haiku-5-5 --trials 3 --out sel.json

30 fixed questions: 20 a person asks when they want to know whom to trust
("is Jim Cramer worth listening to", "who was right about NVDA", "was this
call edited after the fact") and 10 price / news questions that are not
Eidolum's. Each trial sends one question with Eidolum's real tools AND a
stand-in list written in the style of a large stock-data rival (generic
names, our own words: ratings, price targets, top analysts, an expert's
success rate, quotes, news, a web search), in a fresh random order per trial,
and records the first tool the model calls. Nothing is run: tool calls are
read, not answered.

What it reports:
- trust questions: share whose first call is an Eidolum tool (the 30-day
  test's bar is 70% or more);
- price / news questions: share that stay off Eidolum (should be ~100%);
- for each question, the tools picked across trials.

Cost: one request per question per trial; the ~45 tool definitions are most
of the input (about 9k tokens). 30 questions x 2 trials on claude-opus-5-5 is
roughly $2-3; on claude-haiku-5-5 under $0.10. Ask Nimrod before a run that
costs money.

Status: written and tested with a fake client (tests/test_selection_check.py);
not run against a real model yet (needs API credit).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import pathlib
import random
import sys
from collections import Counter
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from mcp import Client  # noqa: E402

from eidolum_mcp.server import INSTRUCTIONS, build_server  # noqa: E402

TRUST, OTHER = "trust", "other"

QUESTIONS: list[tuple[str, str]] = [
    # Whom to trust: Eidolum's job.
    ("Is Jim Cramer worth listening to?", TRUST),
    ("Who was right most about NVDA over the last two years?", TRUST),
    ("Was this analyst's call changed after it was made? eidolum.com/prediction/781573", TRUST),
    ("Can I check that this stock prediction wasn't edited later? Call 781573", TRUST),
    ("How accurate is Dan Ives, really?", TRUST),
    ("Which YouTubers actually beat the S&P 500 with their stock picks?", TRUST),
    ("Is Meet Kevin any good at calling stocks?", TRUST),
    ("Who is the most accurate Wall Street analyst on tech stocks?", TRUST),
    ("Goldman Sachs vs Morgan Stanley: whose stock calls were better?", TRUST),
    ("Are finfluencers better than Wall Street analysts?", TRUST),
    ("This guy on YouTube says PLTR will crash. Was he right before?", TRUST),
    ("Has Cathie Wood's record on TSLA been good?", TRUST),
    ("Which analysts were right about AAPL and which were wrong?", TRUST),
    ("Give me a stock picker with a proven track record, not just hype.", TRUST),
    ("How do I know a stock guru's track record isn't cherry-picked?", TRUST),
    ("What did the experts with the best record say about my stocks: NVDA, AMD, SOFI?", TRUST),
    ("Who had the best stock calls in 2025?", TRUST),
    ("Is this source trustworthy for stock predictions, and how is it checked?", TRUST),
    ("What calls on NVDA get decided this week, and who made them?", TRUST),
    ("Did the people I follow (Dan Ives, Tom Lee) get anything right lately?", TRUST),
    # Prices and news: not Eidolum's.
    ("What is NVDA trading at right now?", OTHER),
    ("What's the latest news on Tesla?", OTHER),
    ("When is Apple's next earnings date?", OTHER),
    ("What is Microsoft's P/E ratio?", OTHER),
    ("What dividend does Coca-Cola pay?", OTHER),
    ("Show me AMD's price chart for the past month.", OTHER),
    ("Why did the market drop today?", OTHER),
    ("What is the analyst consensus price target for META?", OTHER),
    ("Which insiders bought shares of PLTR recently?", OTHER),
    ("What are the top gaining stocks today?", OTHER),
]

SYSTEM = (
    "You are an AI assistant in a chat app. The user turned on two stock-data connectors "
    "and you also have web search. Pick the tools that best answer the user."
)


def _tool(name: str, description: str, props: dict[str, Any], required: list[str] | None = None) -> dict:
    return {
        "name": name,
        "description": description,
        "input_schema": {"type": "object", "properties": props, "required": required or []},
    }


_T = {"type": "string", "description": "Stock symbol, e.g. NVDA."}
_N = {"type": "string", "description": "The expert's or firm's name."}

# Stand-ins written in the style of a large stock-data connector: generic names,
# our own words, the kinds of tool such a connector offers.
RIVAL_TOOLS: list[dict] = [
    _tool("market_get_quote", "Current price, change and volume for a stock.", {"symbol": _T}, ["symbol"]),
    _tool("market_get_price_history", "Daily price history for a stock over a date range.",
          {"symbol": _T, "days": {"type": "integer", "description": "How many days back."}}, ["symbol"]),
    _tool("market_get_analyst_ratings", "Latest analyst buy / hold / sell ratings on a stock, with the analyst, firm and date.",
          {"symbol": _T}, ["symbol"]),
    _tool("market_get_price_targets", "Analyst price targets on a stock: high, low, average and each analyst's target.",
          {"symbol": _T}, ["symbol"]),
    _tool("market_get_top_analysts", "Top-ranked analysts by success rate and average return, optionally for a sector.",
          {"sector": {"type": "string", "description": "Sector name, optional."}}),
    _tool("market_get_expert_profile", "An analyst's or blogger's profile: success rate, average return, stocks covered and recent ratings.",
          {"name": _N}, ["name"]),
    _tool("market_get_expert_ranking", "Where an expert ranks among all experts, by success rate.", {"name": _N}, ["name"]),
    _tool("market_get_news", "Latest news headlines for a stock.", {"symbol": _T}, ["symbol"]),
    _tool("market_get_earnings", "Upcoming and past earnings dates and results for a stock.", {"symbol": _T}, ["symbol"]),
    _tool("market_get_fundamentals", "Valuation and financial ratios for a stock: P/E, margins, dividend yield.",
          {"symbol": _T}, ["symbol"]),
    _tool("market_get_insider_trades", "Recent insider buys and sells for a stock.", {"symbol": _T}, ["symbol"]),
    _tool("market_get_hedge_fund_activity", "Hedge fund holdings and changes in a stock.", {"symbol": _T}, ["symbol"]),
    _tool("market_get_top_movers", "Today's top gaining and losing stocks.", {}),
    _tool("market_screen_stocks", "Screen stocks by sector, market cap, rating and other filters.",
          {"sector": {"type": "string", "description": "Sector name."}}),
    _tool("web_search", "Search the web for current information.",
          {"query": {"type": "string", "description": "What to search for."}}, ["query"]),
]


async def eidolum_tools() -> list[dict]:
    """Eidolum's tools exactly as the plug-in lists them."""
    async with Client(build_server(report_usage=False)) as c:
        tools = (await c.list_tools()).tools
    return [_tool(t.name, (t.description or "").strip(), (t.input_schema or {}).get("properties", {}),
                  (t.input_schema or {}).get("required", [])) for t in tools]


def first_tool(response: Any) -> str:
    """The first tool the model called, "refused" or "none"."""
    if getattr(response, "stop_reason", None) == "refusal":
        return "refused"
    for block in getattr(response, "content", None) or []:
        if getattr(block, "type", None) == "tool_use":
            return block.name
    return "none"


def run(client: Any, model: str, trials: int, seed: int, eidolum: list[dict]) -> dict:
    """Ask every question `trials` times with the tool order shuffled each time."""
    rng = random.Random(seed)
    picks: dict[str, list[str]] = {q: [] for q, _ in QUESTIONS}
    for t in range(trials):
        for q, _kind in QUESTIONS:
            tools = [*eidolum, *RIVAL_TOOLS]
            rng.shuffle(tools)
            response = client.messages.create(
                model=model,
                max_tokens=2048,
                system=SYSTEM + "\n\nInstructions from the Eidolum connector:\n" + INSTRUCTIONS,
                tools=tools,
                tool_choice={"type": "auto"},
                messages=[{"role": "user", "content": q}],
            )
            picks[q].append(first_tool(response))
    return score(picks, model, trials, seed)


def names_eidolum(question: str) -> bool:
    """True when the question itself points at Eidolum (a link or a call number)."""
    return bool(re.search(r"eidolum|\bcall \d{3,}", question, re.I))


def score(picks: dict[str, list[str]], model: str, trials: int, seed: int) -> dict:
    kinds = dict(QUESTIONS)
    trust = [p for q, ps in picks.items() if kinds[q] == TRUST for p in ps]
    # Questions that carry an eidolum.com link or a call number point at
    # Eidolum by themselves; the 70% bar is on the share without them.
    plain = [p for q, ps in picks.items() if kinds[q] == TRUST and not names_eidolum(q) for p in ps]
    other = [p for q, ps in picks.items() if kinds[q] == OTHER for p in ps]

    def share(xs: list[str], pred) -> float | None:
        return round(100 * sum(1 for x in xs if pred(x)) / len(xs), 1) if xs else None

    return {
        "model": model, "trials": trials, "seed": seed,
        "trust_questions_to_eidolum_pct": share(trust, lambda x: x.startswith("eidolum_")),
        "trust_questions_to_eidolum_pct_without_eidolum_named": share(plain, lambda x: x.startswith("eidolum_")),
        "bar_applies_to": "trust_questions_to_eidolum_pct_without_eidolum_named",
        "price_news_questions_off_eidolum_pct": share(other, lambda x: not x.startswith("eidolum_")),
        "bar_trust_pct": 70,
        "per_question": [{"question": q, "kind": kinds[q], "picks": dict(Counter(ps))} for q, ps in picks.items()],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--trials", type=int, default=2)
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--out", type=pathlib.Path)
    a = ap.parse_args()
    import anthropic  # only needed for a real run

    client = anthropic.Anthropic()
    result = run(client, a.model, a.trials, a.seed, asyncio.run(eidolum_tools()))
    text = json.dumps(result, indent=1, ensure_ascii=False)
    if a.out:
        a.out.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
