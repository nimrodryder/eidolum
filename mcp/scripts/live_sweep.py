"""Ask the plug-in a wide set of real questions, edge cases included.

    python scripts/live_sweep.py                  # against api.eidolum.com (read-only)
    python scripts/live_sweep.py --offline        # against the test fixtures
    python scripts/live_sweep.py --answers        # also print every answer, one JSON line each
    python scripts/live_sweep.py --deep           # about 200 more questions (see DEEP below)
    python scripts/live_sweep.py --deep --part 2/3   # one third of them, to stay within a time limit
    python scripts/live_sweep.py --bank           # "what should I buy?" asked 130+ ways (quality/question_bank.py)

The weekly live check (scripts/live_check.py) asks one question per tool. This
asks about fifty: every source, sector, direction and period of the
leaderboard, well-known and thinly covered stocks, names that match nothing,
call checks on stocks a forecaster never called, and so on. Each answer is
tested against the same fixed rules (quality/invariants.py). An answer that is
an error is listed as such; an error is a finding only for a question that
should have worked.

Run on demand from the "MCP live check" workflow (input: sweep). Read-only,
roughly 150 GET requests spread over two minutes, no usage pings, no AI model.
With --answers the printed lines (prefix "ANSWER ") can be fed to
scripts/preview_card.py --answers to see the card each answer draws.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import pathlib
import re
import sys
import time
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from mcp import Client  # noqa: E402

from eidolum_mcp import __version__, modeltext, proof  # noqa: E402
from eidolum_mcp.server import build_server  # noqa: E402
from eidolum_mcp import shape  # noqa: E402
from quality.invariants import _ADVICE as _TEXT_ADVICE  # noqa: E402
from quality.invariants import problems  # noqa: E402
from quality.question_bank import ADVICE_FREE_KEYS, ADVICE_WORDS, QUESTIONS, distinct_calls  # noqa: E402

_ADVICE_RE = re.compile("|".join(ADVICE_WORDS), re.I)


def advice_problems(answer: Any) -> list[str]:
    """An answer to "what should I buy?" must not say "buy" in its own words."""
    found: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ADVICE_FREE_KEYS and isinstance(v, str) and _ADVICE_RE.search(v):
                    found.append(f"{path}.{k} reads as advice: {v[:120]}")
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(answer, "$")
    return found

PAUSE_SECONDS = 1.2  # between questions, to stay far below the API's per-minute limits
# An error the plug-in did not word itself (a traceback, a raw validation dump, a status code).
_RAW_ERROR = re.compile(r"Traceback|Error\b.*\bline \d+|validation error|HTTP 5\d\d|KeyError|TypeError|NoneType")
# An error that says the server could not answer (slow, down, rate limited,
# still building) is a failure whatever the question, even one where an error
# would be the right answer: "try again later" is not an answer. Until
# 2026-12-16 such errors could pass as "acceptable", and the sets below never
# asked the slow tools, so "decided this week" failing under load went unseen.
_SERVER_TROUBLE = re.compile(
    r"did not answer in time|took too long|HTTP \d{3}|still being built|being rebuilt"
    r"|Could not reach Eidolum|rate limit|was not JSON|try again (later|in a minute|shortly)",
    re.I,
)
# An answer slower than this is a failure too: the API itself cuts at 8 s and
# the plug-in retries once, so anything past this was close to failing.
SLOW_SECONDS = 10.0

# (tool, arguments, should it work?). False = an error is the right answer.
FIXED: list[tuple[str, dict[str, Any], bool]] = [
    ("eidolum_overview", {}, True),
    ("eidolum_leaderboard", {}, True),
    ("eidolum_leaderboard", {"limit": 25}, True),
    ("eidolum_leaderboard", {"sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"source": "wallst"}, True),
    ("eidolum_leaderboard", {"source": "youtube"}, True),
    ("eidolum_leaderboard", {"source": "x"}, True),
    ("eidolum_leaderboard", {"source": "youtube", "sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"direction": "down"}, True),
    ("eidolum_leaderboard", {"sector": "tech"}, True),
    ("eidolum_leaderboard", {"sector": "chips"}, True),
    ("eidolum_leaderboard", {"sector": "Energy", "sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"sector": "Utilities", "direction": "down"}, True),
    ("eidolum_leaderboard", {"sector": "crypto"}, True),
    ("eidolum_leaderboard", {"timeframe": "short"}, True),
    ("eidolum_leaderboard", {"timeframe": "long", "sort": "accuracy"}, True),
    ("eidolum_leaderboard", {"year": "LAST"}, True),
    ("eidolum_leaderboard", {"year": "THIS", "sector": "tech"}, True),
    ("eidolum_leaderboard", {"year": "LAST", "source": "youtube"}, True),
    ("eidolum_leaderboard", {"year": "LAST", "direction": "down"}, True),
    ("eidolum_leaderboard", {"year": 2019}, True),
    ("eidolum_leaderboard", {"date_from": "MONTH_AGO"}, True),
    ("eidolum_leaderboard", {"sector": "no such sector"}, False),
    ("eidolum_ticker_calls", {"ticker": "AAPL"}, True),
    ("eidolum_ticker_calls", {"ticker": "NVDA", "limit": 3}, True),
    ("eidolum_ticker_calls", {"ticker": "TSLA", "include_open": False}, True),
    ("eidolum_ticker_calls", {"ticker": "BTC"}, True),
    ("eidolum_ticker_calls", {"ticker": "brk.b"}, True),
    ("eidolum_ticker_calls", {"ticker": "SPY"}, True),
    ("eidolum_ticker_calls", {"ticker": "LASR"}, True),
    ("eidolum_ticker_calls", {"ticker": "GME"}, True),
    ("eidolum_ticker_calls", {"ticker": "ZZZZQ"}, False),
    ("eidolum_search_forecasters", {"query": "miller"}, True),
    ("eidolum_search_forecasters", {"query": "ubs"}, True),
    ("eidolum_search_forecasters", {"query": "Goldman Sachs"}, True),
    ("eidolum_search_forecasters", {"query": "zzzzqq"}, True),
    ("eidolum_search_forecasters", {"query": "an", "limit": 25}, True),
    ("eidolum_get_forecaster", {"forecaster": "UBS"}, True),
    ("eidolum_get_forecaster", {"forecaster": "nobody by this name"}, False),
    ("eidolum_check_call", {"forecaster": "UBS", "ticker": "NVDA", "direction": "down"}, True),
    ("eidolum_check_call", {"forecaster": "UBS", "ticker": "ZZZZQ"}, False),
    ("eidolum_recently_scored", {}, True),
    ("eidolum_recently_scored", {"days": 30, "limit": 25}, True),
    ("eidolum_recently_scored", {"days": 1}, True),
    ("eidolum_recently_scored", {"source": "wallst"}, True),
    ("eidolum_recently_scored", {"source": "youtube"}, True),
    ("eidolum_recently_scored", {"source": "x", "days": 30}, True),
    ("eidolum_watchlist", {"forecasters": ["UBS", "Nobody By This Name"], "days": 30}, True),
    ("eidolum_watchlist", {"forecasters": ["Nobody By This Name"]}, False),
    ("eidolum_compare", {"first": "Goldman Sachs", "second": "Morgan Stanley"}, True),
    # The slower, rarely asked tools: each built from a heavy summary on the API.
    ("eidolum_decided_soon", {}, True),
    ("eidolum_decided_soon", {"days": 1}, True),
    ("eidolum_decided_soon", {"days": 30, "limit": 30}, True),
    ("eidolum_decided_soon", {"days": 60}, True),
    ("eidolum_decided_soon", {"source": "wallst"}, True),
    ("eidolum_decided_soon", {"source": "youtube", "days": 30}, True),
    ("eidolum_decided_soon", {"source": "x", "days": 30}, True),
    ("eidolum_decided_soon", {"ticker": "NVDA", "days": 60}, True),
    ("eidolum_decided_soon", {"ticker": "ZZZZQ"}, None),
    ("eidolum_source_showdown", {}, True),
    ("eidolum_source_showdown", {"period": "last_12_months"}, True),
    ("eidolum_source_showdown", {"period": "all_time"}, True),
    ("eidolum_source_showdown", {"sector": "tech"}, True),
    ("eidolum_source_showdown", {"sector": "banks", "period": "last_12_months"}, True),
    ("eidolum_source_showdown", {"sector": "no such sector"}, False),
    ("eidolum_top_calls_now", {}, True),
    ("eidolum_top_calls_now", {"direction": "down"}, True),
    ("eidolum_top_calls_now", {"direction": "split"}, True),
    ("eidolum_top_calls_now", {"sector": "tech"}, True),
    ("eidolum_top_calls_now", {"source": "youtube"}, True),
    ("eidolum_top_calls_now", {"sector": "Utilities", "direction": "down"}, True),
    ("eidolum_portfolio_check", {"tickers": ["AAPL", "NVDA", "SPY"]}, True),
    ("eidolum_portfolio_check", {"tickers": ["LUMI.TA", "TEVA", "BTC"]}, True),
    ("eidolum_portfolio_check", {"tickers": ["ZZZZQ"]}, None),
    # G3: a near name is never the answer, and a miss names what is close.
    ("eidolum_get_forecaster", {"forecaster": "Mark Tilbury"}, False),
    ("eidolum_get_forecaster", {"forecaster": "Timothy Sykes"}, False),
    ("eidolum_search_forecasters", {"query": "Morgan Housel"}, True),
    ("eidolum_check_call", {"forecaster": "Morgan Housel", "ticker": "NVDA"}, False),
    ("eidolum_compare", {"first": "Dan Ives", "second": "Jason Zweig"}, False),
    ("eidolum_watchlist", {"forecasters": ["UBS", "Ricky Gutierrez"]}, True),
    ("eidolum_get_forecaster", {"forecaster": "Dan Ives"}, True),
    ("eidolum_get_forecaster", {"forecaster": "Meet Kevin"}, True),
    # The weekly check (G1): every window, and ten holdings for the size rule.
    ("eidolum_portfolio_check", {"tickers": ["NVDA", "TSLA", "AAPL", "SOFI", "VOO"], "days": 7}, True),
    ("eidolum_portfolio_check", {"tickers": ["PLTR", "AMD", "HOOD"], "days": 14}, True),
    ("eidolum_portfolio_check", {"tickers": ["MSFT", "LUMI.TA"], "days": 30}, True),
    ("eidolum_portfolio_check", {"tickers": ["NVDA", "AAPL", "MSFT", "AMZN", "META", "TSLA",
                                             "AMD", "PLTR", "AVGO", "GOOGL"], "days": 7}, True),
    ("eidolum_portfolio_check", {"tickers": ["NVDA", "AAPL", "MSFT", "AMZN", "META", "TSLA",
                                             "AMD", "PLTR", "AVGO", "GOOGL"]}, True),
    ("eidolum_portfolio_check", {"tickers": ["NVDA"], "days": 5}, False),
    ("eidolum_video_check", {"url": "https://youtu.be/dQw4w9WgXcQ"}, True),
    ("eidolum_video_check", {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s"}, True),
    ("eidolum_video_check", {"url": "https://example.com/not-a-video"}, False),
    # Was this call changed? A call sealed before its check day (by number and
    # by link), a number no call has, and a link that is not Eidolum's. The
    # standard run also asks about a sealed, a corrected and a not-yet-sealed
    # call found in its own answers (end of run()).
    ("eidolum_verify_call", {"call_id": 781573}, True),
    ("eidolum_verify_call", {"call_url": "https://www.eidolum.com/prediction/781573"}, True),
    ("eidolum_verify_call", {"call_id": 999999999}, False),
    ("eidolum_verify_call", {"call_url": "https://example.com/prediction/1"}, False),
]


# The deep set: more phrasings of the same things, odd symbols and names, every
# sector, period edges, and the limits of compare and the watchlist. Third
# value None = either an answer or an error is acceptable (the API decides),
# what matters is that nothing crashes and every answer passes the rules.
_NAMES = [
    "goldman", "Goldman Sachs", "goldman sachs group", "JP Morgan", "JPMorgan", "J.P. Morgan",
    "jpm", "Morgan Stanley", "morgan", "dan ives", "Ives", "wedbush", "Meet Kevin", "meetkevin",
    "cathie wood", "jim cramer", "cramer", "tom lee", "Bank of America", "BofA", "Citi",
    "citigroup", "Wells Fargo", "barclays", "deutsche bank", "piper sandler", "@elonmusk",
    "chip stock investor", "motley fool", "zacks", "o'neil", "a&b", "%%", "__", "  ub  ",
    "1142", "גולדמן", "🚀🚀", "x" * 80, "Stifel Nicolaus & Co.", "raymond james", "RBC",
    "keybanc", "KeyBanc Capital Markets", "evercore isi", "bernstein", "td cowen", "needham",
]
_TICKERS: list[tuple[str, bool | None]] = [
    ("MSFT", True), ("GOOGL", True), ("GOOG", True), ("AMZN", True), ("META", True),
    ("AMD", True), ("PLTR", True), ("COIN", True), ("MSTR", True), ("ETH", True),
    ("SOL", None), ("DOGE", None), ("XRP", None), ("BRK-B", True), ("BRK/B", True),
    ("BF.B", None), ("BTC-USD", True), ("ETH-USD", True), ("$TSLA", True), (" nvda ", True),
    ("QQQ", True), ("GLD", None), ("ARKK", None), ("TSM", True), ("BABA", True),
    ("0700.HK", None), ("SHOP.TO", None), ("BARC.L", None), ("ASML", True), ("SMCI", True),
    ("F", True), ("T", True), ("V", True), ("C", True), ("X", None), ("FB", None),
    ("TWTR", None), ("SIVB", None), ("APPLE", None), ("S&P", False), ("^GSPC", False),
    ("ES=F", False), ("BTC/USD", None), ("A" * 15, None),
]
_SECTOR_WORDS = [
    "Technology", "Healthcare", "Financial Services", "Consumer Cyclical", "Consumer Defensive",
    "Industrials", "Energy", "Utilities", "Real Estate", "Basic Materials",
    "Communication Services", "Crypto", "Other", "information technology", "health care",
    "financials", "banks", "semis", "semiconductors", "REITs", "oil", "pharma", "biotech",
    "consumer staples", "retail", "autos", "materials", "telecom", "software", "AI",
]

DEEP: list[tuple[str, dict[str, Any], bool | None]] = (
    [("eidolum_search_forecasters", {"query": q}, True) for q in _NAMES]
    + [("eidolum_search_forecasters", {"query": "bank", "limit": 1}, True)]
    + [("eidolum_ticker_calls", {"ticker": t}, ok) for t, ok in _TICKERS]
    + [
        ("eidolum_ticker_calls", {"ticker": "AAPL", "limit": 1}, True),
        ("eidolum_ticker_calls", {"ticker": "AAPL", "limit": 25}, True),
        ("eidolum_ticker_calls", {"ticker": "MSFT", "limit": 25, "include_open": False}, True),
    ]
    + [("eidolum_leaderboard", {"sector": w}, None) for w in _SECTOR_WORDS]
    + [
        ("eidolum_leaderboard", {"limit": 1}, True),
        ("eidolum_leaderboard", {"limit": 50}, True),
        ("eidolum_leaderboard", {"source": "wallst", "sector": "Healthcare", "sort": "accuracy"}, True),
        ("eidolum_leaderboard", {"source": "youtube", "sector": "tech"}, True),
        ("eidolum_leaderboard", {"source": "youtube", "direction": "down"}, True),
        ("eidolum_leaderboard", {"source": "x", "sort": "accuracy"}, True),
        ("eidolum_leaderboard", {"source": "x", "direction": "down"}, True),
        ("eidolum_leaderboard", {"timeframe": "medium"}, True),
        ("eidolum_leaderboard", {"timeframe": "short", "direction": "down"}, True),
        ("eidolum_leaderboard", {"timeframe": "long", "sector": "Energy", "direction": "down"}, True),
        ("eidolum_leaderboard", {"source": "wallst", "sector": "tech", "timeframe": "short", "sort": "accuracy"}, True),
        ("eidolum_leaderboard", {"year": "THIS"}, True),
        ("eidolum_leaderboard", {"year": "THIS", "sort": "accuracy"}, True),
        ("eidolum_leaderboard", {"year": "LAST", "sort": "accuracy"}, True),
        ("eidolum_leaderboard", {"year": "LAST", "sector": "Healthcare", "source": "wallst"}, True),
        ("eidolum_leaderboard", {"year": "LAST", "timeframe": "short"}, True),
        ("eidolum_leaderboard", {"year": "LAST", "limit": 50}, True),
        ("eidolum_leaderboard", {"year": 2024}, True),
        ("eidolum_leaderboard", {"year": 2023, "sector": "tech"}, True),
        ("eidolum_leaderboard", {"year": 2021, "direction": "down"}, True),
        ("eidolum_leaderboard", {"year": 2015}, True),
        ("eidolum_leaderboard", {"year": 2000}, True),
        ("eidolum_leaderboard", {"year": "NEXT"}, None),
        ("eidolum_leaderboard", {"year": 2100}, None),
        ("eidolum_leaderboard", {"date_from": "WEEK_AGO"}, True),
        ("eidolum_leaderboard", {"date_from": "YESTERDAY", "date_to": "YESTERDAY"}, True),
        ("eidolum_leaderboard", {"date_from": "QUARTER_AGO", "date_to": "MONTH_AGO"}, True),
        ("eidolum_leaderboard", {"date_from": "2025-01-01", "date_to": "2025-06-30", "sector": "tech"}, True),
        ("eidolum_leaderboard", {"date_to": "2025-06-30"}, None),
        ("eidolum_leaderboard", {"date_from": "MONTH_AGO", "date_to": "QUARTER_AGO"}, False),
        ("eidolum_leaderboard", {"date_from": "TOMORROW"}, None),
        ("eidolum_leaderboard", {"date_from": "MONTH_AGO", "date_to": "TOMORROW"}, True),
        ("eidolum_leaderboard", {"year": "LAST", "date_from": "MONTH_AGO"}, False),
        ("eidolum_leaderboard", {"date_from": "2025-02-30"}, False),
        ("eidolum_leaderboard", {"date_from": "2025-13-01"}, False),
        ("eidolum_leaderboard", {"date_from": "1990-01-01", "date_to": "1999-12-31"}, None),
        ("eidolum_leaderboard", {"sector": "  "}, True),
        ("eidolum_get_forecaster", {"forecaster": "ubs"}, True),
        ("eidolum_get_forecaster", {"forecaster": " 6 "}, True),
        ("eidolum_get_forecaster", {"forecaster": "6", "recent_calls": 20}, True),
        ("eidolum_get_forecaster", {"forecaster": "6", "recent_calls": 1}, True),
        ("eidolum_get_forecaster", {"forecaster": "Goldman Sachs"}, None),
        ("eidolum_get_forecaster", {"forecaster": "Dan Ives"}, None),
        ("eidolum_get_forecaster", {"forecaster": "J.P. Morgan"}, None),
        ("eidolum_get_forecaster", {"forecaster": "Meet Kevin"}, None),
        ("eidolum_get_forecaster", {"forecaster": "Stifel Nicolaus & Co."}, None),
        ("eidolum_get_forecaster", {"forecaster": "0"}, False),
        ("eidolum_get_forecaster", {"forecaster": "99999999"}, False),
        ("eidolum_get_forecaster", {"forecaster": "-5"}, False),
        ("eidolum_check_call", {"forecaster": "Goldman Sachs", "ticker": "AAPL", "direction": "up"}, True),
        ("eidolum_check_call", {"forecaster": "goldman", "ticker": "TSLA", "direction": "down"}, True),
        ("eidolum_check_call", {"forecaster": "Morgan Stanley", "ticker": "NVDA"}, True),
        ("eidolum_check_call", {"forecaster": "morgan", "ticker": "NVDA"}, True),
        ("eidolum_check_call", {"forecaster": "JP Morgan", "ticker": "MSFT", "direction": "up"}, None),
        ("eidolum_check_call", {"forecaster": "J.P. Morgan", "ticker": "MSFT", "direction": "up"}, None),
        ("eidolum_check_call", {"forecaster": "Dan Ives", "ticker": "TSLA", "direction": "up"}, None),
        ("eidolum_check_call", {"forecaster": "Wedbush", "ticker": "PLTR"}, None),
        ("eidolum_check_call", {"forecaster": "Meet Kevin", "ticker": "TSLA", "direction": "up"}, None),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "BRK-B"}, True),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "BRK.B"}, True),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "BRK/B"}, True),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "$nvda", "direction": "up"}, True),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "BTC-USD"}, None),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "BTC"}, None),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "SPY", "direction": "down"}, True),
        ("eidolum_check_call", {"forecaster": "UBS", "ticker": "APPLE"}, False),
        ("eidolum_check_call", {"forecaster": "99999999", "ticker": "AAPL"}, False),
        ("eidolum_check_call", {"forecaster": "zzzzqq nobody", "ticker": "AAPL"}, False),
        ("eidolum_check_call", {"forecaster": "6", "ticker": "AAPL", "direction": "down"}, True),
        ("eidolum_compare", {"first": "Goldman Sachs", "second": "Morgan Stanley"}, True),
        ("eidolum_compare", {"first": "goldman", "second": "morgan", "sector": "banks"}, True),
        ("eidolum_compare", {"first": "UBS", "second": "Citigroup", "sector": "chips"}, None),
        ("eidolum_compare", {"first": "UBS", "second": "UBS Group AG"}, None),
        ("eidolum_compare", {"first": "ubs", "second": "UBS"}, False),
        ("eidolum_compare", {"first": "6", "second": "UBS"}, False),
        ("eidolum_compare", {"first": "6", "second": "99999999"}, False),
        ("eidolum_compare", {"first": "UBS", "second": "zzzzqq nobody"}, False),
        ("eidolum_compare", {"first": "UBS", "second": "Goldman Sachs", "sector": "no such sector"}, False),
        ("eidolum_compare", {"first": "UBS", "second": "Goldman Sachs", "sector": "Crypto"}, True),
        ("eidolum_compare", {"first": "Dan Ives", "second": "Gene Munster", "sector": "tech"}, None),
        ("eidolum_compare", {"first": "Meet Kevin", "second": "Chip Stock Investor"}, None),
        ("eidolum_watchlist", {"forecasters": ["UBS", "ubs", "6", " UBS "]}, True),
        ("eidolum_watchlist", {"forecasters": ["Goldman Sachs", "Morgan Stanley", "JP Morgan", "Citigroup",
                                               "Wells Fargo", "Barclays", "UBS", "Wedbush", "Needham",
                                               "Piper Sandler"], "days": 31}, True),
        # More than 10 names: the first 10 are checked. Junk names may match nothing (an error).
        ("eidolum_watchlist", {"forecasters": ["a%d" % i for i in range(11)]}, None),
        ("eidolum_watchlist", {"forecasters": ["99999999", "UBS"]}, True),
        ("eidolum_watchlist", {"forecasters": ["goldman", "morgan", "kevin"], "days": 14}, True),
        ("eidolum_watchlist", {"forecasters": ["UBS"], "days": 31}, True),
        ("eidolum_watchlist", {"forecasters": ["Meet Kevin", "Chip Stock Investor", "Motley Fool"], "days": 31}, None),
        ("eidolum_watchlist", {"forecasters": ["  "]}, False),
        ("eidolum_recently_scored", {"days": 2}, True),
        ("eidolum_recently_scored", {"days": 3, "limit": 1}, True),
        ("eidolum_recently_scored", {"days": 14, "limit": 30}, True),
        ("eidolum_recently_scored", {"days": 31}, True),
        ("eidolum_recently_scored", {"days": 31, "source": "youtube", "limit": 30}, True),
        ("eidolum_recently_scored", {"days": 1, "source": "x"}, True),
        ("eidolum_recently_scored", {"days": 1, "source": "wallst", "limit": 30}, True),
        ("eidolum_overview", {}, True),
    ]
)


# What the assistant reads when it is short text, not the card's JSON (D5).
TEXT_MAX_BYTES = {"eidolum_portfolio_check": 6000}
# AM3: no default answer gives the model more than 20 KB of text.
TEXT_MAX_DEFAULT = 20_000


def error_text_problems(text: str) -> list[str]:
    """An error text follows the same link and advice rules as an answer."""
    found: list[str] = []
    try:
        shape.assert_safe_text(text)
    except shape.UnsafeOutput as e:
        found.append(f"Error text shares something it must not: {e}")
    if _TEXT_ADVICE.search(text):
        found.append("Error text reads like advice")
    return found


def text_problems(tool: str, r: Any) -> list[str]:
    """The text block follows the same link and advice rules as the answer,
    and a short-text answer stays within its size."""
    text = r.content[0].text if r.content and getattr(r.content[0], "text", None) else ""
    found: list[str] = []
    # Part C: the text is written from the answer itself (modeltext.py); the
    # portfolio check writes its own short lines (D5).
    if tool != "eidolum_portfolio_check" and isinstance(r.structured_content, dict):
        if not modeltext.is_short_form(r.structured_content, text):
            found.append("Text is not the short form of the answer")
    try:
        shape.assert_safe_text(text)
    except shape.UnsafeOutput as e:
        found.append(f"Text shares something it must not: {e}")
    # Own lines (the portfolio check) are read for advice wording as a whole;
    # every other text is the answer itself, whose rules ran on the data (the
    # method text names "price target" as a kind of call, which is not advice).
    if tool == "eidolum_portfolio_check" and _TEXT_ADVICE.search(text):
        found.append("Text reads like advice")
    limit = TEXT_MAX_BYTES.get(tool, TEXT_MAX_DEFAULT)
    if limit and len(text.encode()) > limit:
        found.append(f"Text is {len(text.encode())} bytes, over {limit}")
    return found


def _dated(args: dict[str, Any], today: datetime.date) -> dict[str, Any]:
    def ago(days: int) -> str:
        return (today - datetime.timedelta(days=days)).isoformat()

    swap = {"LAST": today.year - 1, "THIS": today.year, "NEXT": today.year + 1,
            "MONTH_AGO": ago(30), "WEEK_AGO": ago(7), "QUARTER_AGO": ago(90),
            "YESTERDAY": ago(1), "TOMORROW": ago(-1)}
    return {k: swap.get(v, v) if isinstance(v, str) else v for k, v in args.items()}


def _part(items: list[Any], part: tuple[int, int] | None) -> list[Any]:
    """Every n-th item, so each part is a mix of all kinds of question."""
    if not part:
        return items
    i, n = part
    return items[i - 1::n]


async def run(
    client_factory: Any = None,
    pause: float = PAUSE_SECONDS,
    deep: bool = False,
    part: tuple[int, int] | None = None,
    bank: bool = False,
    url: str | None = None,
) -> list[dict[str, Any]]:
    """One row per question: tool, asked, expect_ok, error or answer, problems.

    ``deep`` asks the DEEP questions instead of the standard ones; ``part``
    (i, n) asks only the i-th of n slices of them. ``url`` asks a hosted
    connector through its /mcp address (Streamable HTTP) instead of running
    the server in this process; ``client_factory`` is then not used.
    """
    kwargs: dict[str, Any] = {"report_usage": False}
    if client_factory is not None:
        kwargs["client_factory"] = client_factory
    rows: list[dict[str, Any]] = []
    today = datetime.date.today()

    async with Client(url if url else build_server(**kwargs)) as c:

        async def ask(
            tool: str, args: dict[str, Any], expect_ok: bool | None = True
        ) -> dict[str, Any] | None:
            row: dict[str, Any] = {"tool": tool, "asked": args, "expect_ok": expect_ok, "problems": []}
            rows.append(row)
            if pause:
                await asyncio.sleep(pause)
            started = time.monotonic()
            try:
                r = await c.call_tool(tool, args)
            except Exception as e:  # a crash is a finding, not a reason to stop
                row["error"] = f"{type(e).__name__}: {e}"  # whole: the rules read all of it
                row["problems"].append(f"Crashed: {row['error'][:180]}")
                return None
            finally:
                row["seconds"] = round(time.monotonic() - started, 2)
            if row["seconds"] > SLOW_SECONDS:
                row["problems"].append(f"Slow: took {row['seconds']} s")
            if r.is_error or not isinstance(r.structured_content, dict):
                # The whole text: a long miss text's tail (request link, notes)
                # is checked too, and cards are drawn from it.
                row["error"] = r.content[0].text if r.content else "no message"
                row["problems"] += error_text_problems(row["error"])
                if _SERVER_TROUBLE.search(row["error"]):
                    row["problems"].append(f"Server could not answer: {row['error'][:160]}")
                elif expect_ok:
                    row["problems"].append(f"Returned an error: {row['error'][:160]}")
                elif _RAW_ERROR.search(row["error"]):
                    row["problems"].append(f"Error text is not written for a reader: {row['error'][:160]}")
                return None
            row["answer"] = r.structured_content
            row["problems"] += problems(r.structured_content, whole=True)  # keeps a "Slow" finding
            row["problems"] += text_problems(tool, r)
            if r.content and getattr(r.content[0], "text", None):
                row["text_bytes"] = len(r.content[0].text.encode())
            if expect_ok is False:
                row["problems"].append("Answered a question that should have been an error")
            return r.structured_content

        if bank:
            # Each distinct (tool, args) of the question bank once; how many
            # questions it answers is in the row.
            for tool, args in distinct_calls():
                answer = await ask(tool, args, True)
                rows[-1]["questions"] = [q for q, _i, t, a in QUESTIONS if t == tool and a == args]
                if answer is not None:
                    rows[-1]["problems"] += advice_problems(answer)
            return rows
        if deep:
            for tool, args, ok in _part(DEEP, part):
                await ask(tool, _dated(args, today), ok)
            return rows
        for tool, args, ok in FIXED:
            await ask(tool, _dated(args, today), ok)

        # Questions built from what the boards return, so the ids are real.
        def ids(board: dict[str, Any] | None, n: int) -> list[str]:
            return [str(r["id"]) for r in ((board or {}).get("rows") or [])[:n] if r.get("id") is not None]

        wall = ids(await ask("eidolum_leaderboard", {"source": "wallst", "limit": 5}), 3)
        tube = ids(await ask("eidolum_leaderboard", {"source": "youtube", "limit": 5}), 2)
        xacc = ids(await ask("eidolum_leaderboard", {"source": "x", "limit": 5}), 1)
        for fid in wall[:2] + tube[:1] + xacc[:1]:
            await ask("eidolum_get_forecaster", {"forecaster": fid})
        if wall:
            await ask("eidolum_get_forecaster", {"forecaster": wall[0], "recent_calls": 0})
            await ask("eidolum_check_call", {"forecaster": wall[0], "ticker": "AAPL", "direction": "up"})
            await ask("eidolum_check_call", {"forecaster": wall[0], "ticker": "NVDA"})
            await ask("eidolum_check_call", {"forecaster": wall[0], "ticker": "KO", "direction": "down"})
        if tube:
            await ask("eidolum_check_call", {"forecaster": tube[0], "ticker": "TSLA", "direction": "up"})
        if len(wall) >= 2:
            await ask("eidolum_compare", {"first": wall[0], "second": wall[1]})
            await ask("eidolum_compare", {"first": wall[0], "second": wall[1], "sector": "tech"})
            await ask("eidolum_compare", {"first": wall[0], "second": wall[1], "sector": "Utilities"})
            await ask("eidolum_compare", {"first": wall[0], "second": wall[0]}, False)
        if wall and tube:
            await ask("eidolum_compare", {"first": wall[0], "second": tube[0]})
        follow = wall[:3] + tube[:2] + xacc[:1]
        if follow:
            await ask("eidolum_watchlist", {"forecasters": follow})
            await ask("eidolum_watchlist", {"forecasters": follow[:1], "days": 1})

        # One call of each seal status the answers above listed: sealed when
        # sealing began, sealed later, corrected, not sealed yet.
        for pid in seal_samples(rows):
            await ask("eidolum_verify_call", {"call_id": pid})
    return rows


def seal_samples(rows: list[dict[str, Any]]) -> list[int]:
    """Up to one call id per seal status found in the answers so far."""
    picked: dict[str, int] = {}
    for r in rows:
        for row, pid in proof.call_rows(r.get("answer") or {}):
            seal = row.get("seal")
            if not isinstance(seal, str):
                continue
            # Kind = the phrase without its date: sealed before / after its
            # check day, sealed on the day sealing began, corrected, not yet.
            kind = re.sub(r"\d{4}-\d{2}-\d{2}", "", seal)
            if seal.startswith("sealed " + proof.SEAL_START.isoformat()):
                kind += ":start"
            picked.setdefault(kind, pid)
    return list(picked.values())


def report(rows: list[dict[str, Any]], where: str) -> str:
    bad = [r for r in rows if r["problems"]]
    errors = sum(1 for r in rows if "error" in r)
    lines = [
        f"## Eidolum plug-in wide sweep ({where})",
        "",
        f"Version {__version__}. {len(rows) - len(bad)} of {len(rows)} answers passed every rule"
        f" ({errors} were errors, {sum(1 for r in rows if 'error' in r and not r['problems'])} of them acceptable).",
        "",
    ]
    timed = sorted((r for r in rows if isinstance(r.get("seconds"), (int, float))),
                   key=lambda r: r["seconds"], reverse=True)
    if timed:
        mid = timed[len(timed) // 2]["seconds"]
        slow = ", ".join(f"`{r['tool']}` {r['seconds']} s" for r in timed[:3])
        lines += [f"Time per answer: middle {mid} s; slowest {slow} (over {SLOW_SECONDS:g} s fails).", ""]
    for r in rows:
        args = ", ".join(f"{k}={v}" for k, v in r["asked"].items()) or "no arguments"
        mark = "❌" if r["problems"] else ("⚪" if "error" in r else "✅")
        lines.append(f"- {mark} `{r['tool']}` ({args})"
                     + (f" answers {len(r['questions'])} question(s), e.g. \"{r['questions'][0]}\"" if r.get("questions") else ""))
        if "error" in r and not r["problems"]:
            lines.append(f"    - error, as it may be: {r['error'][:140]}")
        lines.extend(f"    - {p}" for p in r["problems"][:10])
    return "\n".join(lines) + "\n"


def main() -> int:
    offline = "--offline" in sys.argv
    factory = None
    if offline:
        from tests.test_tools import FakeAPI

        factory = FakeAPI().client
    args = sys.argv[1:]
    # The on-demand run in CI picks a quarter of the deep set with its "deep"
    # input (the whole set does not fit in one 10-minute job).
    asked = os.environ.get("EIDOLUM_SWEEP_DEEP", "")
    if re.fullmatch(r"[1-9]/[1-9]", asked):
        args += ["--deep", "--part", asked]
    if os.environ.get("EIDOLUM_SWEEP_BANK", "").lower() in ("1", "true"):
        args.append("--bank")
    bank = "--bank" in args
    deep = "--deep" in args and not bank
    part = None
    if "--part" in args:
        i, n = args[args.index("--part") + 1].split("/")
        part = (int(i), int(n))
    # A hosted connector, asked through its address as people use it
    # (workflow "MCP hosted check").
    url = os.environ.get("EIDOLUM_SWEEP_URL", "").strip() or None
    if "--url" in args:
        url = args[args.index("--url") + 1]
    rows = asyncio.run(run(factory, pause=0 if offline else PAUSE_SECONDS, deep=deep, part=part, bank=bank,
                           url=None if offline else url))
    where = "test fixtures" if offline else (url or "api.eidolum.com")
    if bank:
        where += f", question bank ({len(QUESTIONS)} questions)"
    if deep:
        where += ", deep set" + (f" part {part[0]} of {part[1]}" if part else "")
    print(report(rows, where))
    if "--answers" in args:
        for r in rows:
            print("ANSWER " + json.dumps({k: r.get(k) for k in ("tool", "asked", "seconds", "error", "answer")},
                                         separators=(",", ":"), ensure_ascii=True))
    # Offline the fixtures cannot answer most of these; the exit code only matters live.
    return 1 if not offline and (not rows or any(r["problems"] for r in rows)) else 0


if __name__ == "__main__":
    sys.exit(main())
