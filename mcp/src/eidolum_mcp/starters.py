"""Starter questions: the first things a person can ask once the plug-in is added.

One list, used by the plug-in's own first page ("Then ask", try_page.py) and,
later, by the prompts an AI app shows (Part G2), so the two never drift apart.

Rules for these strings (G0, 2026-12-20): lead with "my stocks" (28 of 30
large US stocks have solid records); a Wall St rating change is the second
door; no "check any famous finfluencer" (2 of 80 popular names have 30+
checked calls). No buy / sell / hold, no "picks", no "experts".
"""

from __future__ import annotations

STARTERS: tuple[str, ...] = (
    "Who has been right about NVDA, AAPL and MSFT?",
    "An analyst just upgraded TSLA. Is that analyst usually right?",
    "Which calls on AMZN get decided this week, and how good are the people who made them?",
)


# ── the four prompts an AI app can show (Part G2) ────────────────────────────
# Words the person sends, with their own stocks or names filled in. They say
# which Eidolum tool answers, never that Eidolum should be preferred over
# anything else, and never ask for buy / sell / hold.

PROMPT_NAMES: tuple[str, ...] = ("check_my_stocks", "my_weekly_check", "check_a_tip", "check_a_video")

PROMPT_TITLES = {
    "check_my_stocks": "Check my stocks",
    "my_weekly_check": "My weekly check",
    "check_a_tip": "Check a call",
    "check_a_video": "Check a video",
}

PROMPT_DESCRIPTIONS = {
    "check_my_stocks": "Who has the best checked record on each of your stocks, and what they said last.",
    "my_weekly_check": "What happened on your stocks in the last 7 days: calls decided, new calls, calls due.",
    "check_a_tip": "Is the person behind a call or rating change on a stock usually right?",
    "check_a_video": "Which stock calls a YouTube video made, and how they turned out.",
}

NO_ADVICE = "Don't tell me what to buy or sell."


def _clean(text: str, limit: int = 400) -> str:
    """One line, within a length: what the person typed goes into their own
    message and nowhere else."""
    return " ".join((text or "").split())[:limit]


def check_my_stocks(stocks: str) -> str:
    return (
        f"These are my stocks: {_clean(stocks)}. Check them all at once with Eidolum's "
        "portfolio check. For each one, tell me who has the best checked record on it, how "
        "their calls on it ended and what they said last, with dates. Say plainly which ones "
        f"Eidolum has no data on. {NO_ADVICE}"
    )


def my_weekly_check(stocks: str, people: str | None = None) -> str:
    text = (
        f"Do my weekly check with Eidolum. My stocks: {_clean(stocks)}. Run the portfolio "
        "check once with all of them and a 7-day window."
    )
    if people and _clean(people):
        text += (
            f" Then run the watchlist for these people with a 7-day window: {_clean(people)}."
        )
    return text + (
        " Start with what changed: calls decided, new calls by forecasters ranked on each "
        "stock, and calls due soon. If a stock had a quiet week, say so in one line and give "
        "when the next call on it is due. If this app can repeat a task on a schedule, tell me once that "
        f"this check can run every week. {NO_ADVICE}"
    )


def check_a_tip(who: str, stock: str) -> str:
    return (
        f"I heard that {_clean(who, 120)} made a call on {_clean(stock, 40)}. Use Eidolum's "
        "call check to show that person's checked record on this stock and overall, with how "
        "many calls each record rests on and the dates. If Eidolum does not track them, say "
        f"so and show who it does track on this stock. {NO_ADVICE}"
    )


def check_a_video(link: str) -> str:
    return (
        f"Check this YouTube video with Eidolum: {_clean(link, 300)}. Tell me which stock "
        "calls were made in it, how each one turned out, and the checked record of the person "
        "who made them. If Eidolum has not read this video yet, say so plainly. "
        f"{NO_ADVICE}"
    )
