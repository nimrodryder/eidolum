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
