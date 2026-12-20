"""Turn raw Eidolum API responses into what this server is allowed to share.

Every tool output is built field by field from an allowlist. Nothing from the
API passes through untouched. The rules:

* Only numbers Eidolum computes itself: accuracy, right/close/wrong counts,
  return above the S&P 500, rankings, plus a call's direction and dates.
* Never market prices, price targets, quotes, headlines, article links or
  which data provider a call came from. Those belong to third parties.
* Never anything about site users (emails, accounts, usernames).
* Links point to eidolum.com only.

``assert_safe`` runs on every tool output as a second line of defence.
"""

from __future__ import annotations

import os
import re
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote, urlencode

from . import evidence as ev
from .client import SITE_BASE

DISCLAIMER = (
    "Eidolum reports what public forecasters said and how those calls turned out. "
    "Past accuracy does not predict future results. This is not investment advice."
)

ACCURACY_NOTE = (
    "Accuracy counts a right call as 1, a close call as 1/2 and a wrong call as 0, "
    "over calls whose time window has ended."
)

_SOURCE_LABELS = {
    "institutional": "Wall St",
    "article": "Wall St",
    "youtube": "YouTube",
    "x": "X",
    "twitter": "X",
    "reddit": "Reddit",
    "stocktwits": "StockTwits",
    "congress": "Congress",
    "insider": "Insider",
}

_DIRECTIONS = {"bullish": "up", "bearish": "down", "neutral": "neutral"}

_RESULTS = {
    "hit": "right",
    "correct": "right",
    "near": "close",
    "miss": "wrong",
    "incorrect": "wrong",
    "pending": "open",
}

# Key names that must never appear in a tool output.
FORBIDDEN_KEYS = frozenset(
    {
        "target_price",
        "entry_price",
        "price",
        "previous_target",
        "trigger_price",
        "avg_target",
        "avg_target_price",
        "target",
        "actual_return",
        "avg_return",
        "exact_quote",
        "context",
        "source_verbatim_quote",
        "evaluation_summary",
        "description",
        "source_url",
        "archive_url",
        "timestamp_url",
        "logo_url",
        "channel_url",
        "source_title",
        "verified_by",
        "primary_verified_by",
        "source_platform_id",
        "email",
        "username",
        "user_id",
        "display_name",
    }
)


# ── small helpers ────────────────────────────────────────────────────────────


def site_url(path: str) -> str:
    return SITE_BASE + path


def forecaster_url(forecaster_id: int | None) -> str | None:
    return (
        site_url(f"/forecaster/{int(forecaster_id)}")
        if forecaster_id is not None
        else None
    )


def board_url(
    source: str | None = None,
    sector: str | None = None,
    timeframe: str | None = None,
    direction: str | None = None,
    sort: str | None = None,
) -> str:
    """The site's leaderboard with the same filters switched on, so the page
    that opens shows the board the answer is about. The site has no period
    filter: a period board links to the same filters over the last 2 years."""
    params: list[tuple[str, str]] = []
    if sort == "accuracy":
        params.append(("metric", "hit_rate"))
    if source and source != "all":
        params.append(("source", source))
    if sector:
        params.append(("sector", sector))
    if direction == "down":
        params.append(("direction", "bearish"))
    if timeframe and timeframe != "any":
        params.append(("timeframe", timeframe))
    return site_url("/leaderboard" + ("?" + urlencode(params) if params else ""))


def ticker_url(ticker: str) -> str:
    return site_url(f"/asset/{quote(ticker.upper(), safe='')}")


def call_url(prediction_id: int | None) -> str | None:
    return (
        site_url(f"/prediction/{int(prediction_id)}")
        if prediction_id is not None
        else None
    )


def source_label(raw: str | None) -> str | None:
    if not raw:
        return None
    return _SOURCE_LABELS.get(raw.lower(), raw.replace("_", " ").title())


def direction_label(raw: str | None) -> str | None:
    return _DIRECTIONS.get((raw or "").lower(), raw)


def result_label(raw: str | None) -> str | None:
    return _RESULTS.get((raw or "").lower(), raw)


def day(raw: str | None) -> str | None:
    """ISO timestamp -> YYYY-MM-DD."""
    return raw[:10] if isinstance(raw, str) and raw else None


def num(raw: Any) -> float | int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return raw
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _drop_none(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _text(raw: Any) -> str | None:
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def accuracy_or_none(acc: Any, scored: Any) -> float | int | None:
    """The API reports 0.0 accuracy for forecasters with no scored calls.
    That reads as "always wrong", so show no accuracy at all instead."""
    n = num(scored)
    if n is not None and n <= 0:
        return None
    return num(acc)


# The sector names the leaderboard filter accepts (exact, case-sensitive in
# the API). Anything else silently returns an empty board, so names are
# mapped here first: any case, GICS names and common short forms.
SECTORS = (
    "Technology",
    "Healthcare",
    "Financial Services",
    "Energy",
    "Consumer Cyclical",
    "Consumer Defensive",
    "Industrials",
    "Communication Services",
    "Real Estate",
    "Utilities",
    "Basic Materials",
    "Crypto",
)

_SECTOR_ALIASES = {
    **{s.lower(): s for s in SECTORS},
    "tech": "Technology",
    "information technology": "Technology",
    "it": "Technology",
    "semiconductors": "Technology",
    "software": "Technology",
    "health care": "Healthcare",
    "health": "Healthcare",
    "biotech": "Healthcare",
    "pharma": "Healthcare",
    "financials": "Financial Services",
    "financial": "Financial Services",
    "finance": "Financial Services",
    "banks": "Financial Services",
    "banking": "Financial Services",
    "consumer discretionary": "Consumer Cyclical",
    "discretionary": "Consumer Cyclical",
    "consumer staples": "Consumer Defensive",
    "staples": "Consumer Defensive",
    "industrial": "Industrials",
    "communication": "Communication Services",
    "communications": "Communication Services",
    "telecom": "Communication Services",
    "telecommunications": "Communication Services",
    "media": "Communication Services",
    "realestate": "Real Estate",
    "reits": "Real Estate",
    "reit": "Real Estate",
    "utility": "Utilities",
    "materials": "Basic Materials",
    "basic materials": "Basic Materials",
    "chips": "Technology",
    "chip": "Technology",
    "chipmakers": "Technology",
    "semis": "Technology",
    "semiconductor": "Technology",
    "cryptocurrency": "Crypto",
    "cryptocurrencies": "Crypto",
    "crypto assets": "Crypto",
    # Everyday words for a part of a sector. Each is answered with the whole
    # sector plus a note saying so (sector_scope_note).
    "big tech": "Technology",
    "hardware": "Technology",
    "cloud": "Technology",
    "cybersecurity": "Technology",
    "ai": "Technology",
    "artificial intelligence": "Technology",
    "medical": "Healthcare",
    "medical devices": "Healthcare",
    "drug makers": "Healthcare",
    "drugmakers": "Healthcare",
    "pharmaceuticals": "Healthcare",
    "biotechnology": "Healthcare",
    "insurance": "Financial Services",
    "insurers": "Financial Services",
    "fintech": "Financial Services",
    "asset managers": "Financial Services",
    "oil": "Energy",
    "oil gas": "Energy",
    "gas": "Energy",
    "retail": "Consumer Cyclical",
    "retailers": "Consumer Cyclical",
    "autos": "Consumer Cyclical",
    "automakers": "Consumer Cyclical",
    "cars": "Consumer Cyclical",
    "ev": "Consumer Cyclical",
    "evs": "Consumer Cyclical",
    "electric vehicles": "Consumer Cyclical",
    "travel": "Consumer Cyclical",
    "restaurants": "Consumer Cyclical",
    "food": "Consumer Defensive",
    "beverages": "Consumer Defensive",
    "defense": "Industrials",
    "defence": "Industrials",
    "aerospace": "Industrials",
    "airlines": "Industrials",
    "transport": "Industrials",
    "transportation": "Industrials",
    "internet": "Communication Services",
    "social media": "Communication Services",
    "streaming": "Communication Services",
    "property": "Real Estate",
    "power": "Utilities",
    "electric utilities": "Utilities",
    "mining": "Basic Materials",
    "miners": "Basic Materials",
    "metals": "Basic Materials",
    "gold": "Basic Materials",
    "gold miners": "Basic Materials",
    "steel": "Basic Materials",
    "chemicals": "Basic Materials",
    "bitcoin": "Crypto",
    "coins": "Crypto",
    # Hebrew (counted as kind "hebrew" in the usage ping).
    "טכנולוגיה": "Technology",
    "טק": "Technology",
    "הייטק": "Technology",
    "שבבים": "Technology",
    "בינה מלאכותית": "Technology",
    "תוכנה": "Technology",
    "בריאות": "Healthcare",
    "פארמה": "Healthcare",
    "ביוטק": "Healthcare",
    "תרופות": "Healthcare",
    "בנקים": "Financial Services",
    "פיננסים": "Financial Services",
    "פיננסי": "Financial Services",
    "ביטוח": "Financial Services",
    "אנרגיה": "Energy",
    "נפט": "Energy",
    "גז": "Energy",
    "צריכה": "Consumer Cyclical",
    "קמעונאות": "Consumer Cyclical",
    "רכב": "Consumer Cyclical",
    "רכבים חשמליים": "Consumer Cyclical",
    "מזון": "Consumer Defensive",
    "תעשייה": "Industrials",
    "ביטחון": "Industrials",
    "תעופה": "Industrials",
    "תקשורת": "Communication Services",
    "מדיה": "Communication Services",
    "נדלן": "Real Estate",
    'נדל"ן': "Real Estate",
    "נדל״ן": "Real Estate",
    "תשתיות": "Utilities",
    "חשמל": "Utilities",
    "חומרי גלם": "Basic Materials",
    "כרייה": "Basic Materials",
    "זהב": "Basic Materials",
    "מתכות": "Basic Materials",
    "קריפטו": "Crypto",
    "ביטקוין": "Crypto",
    "מטבעות דיגיטליים": "Crypto",
}


def _sector_key(raw: str) -> str:
    words = raw.replace("&", " ").replace("-", " ").replace("_", " ").lower().split()
    return " ".join(
        w for w in words
        if w not in ("and", "the", "sector", "stocks", "stock", "names", "companies",
                     "סקטור", "מניות", "מניה", "תחום", "ענף", "חברות", "ה")
    )


def normalize_sector(raw: str) -> str | None:
    """Map a sector name to the one the API filters on, or None if unknown."""
    return _SECTOR_ALIASES.get(_sector_key(raw))


# Spellings of one sector that different API endpoints return.
_SECTOR_LABELS = {
    **{s.lower(): s for s in SECTORS},
    "cryptocurrency": "Crypto",
    "cryptocurrencies": "Crypto",
}


def sector_label(raw: Any) -> str | None:
    """A sector name from the API, spelled the same way in every tool (the
    stock page says "Cryptocurrency" where the rest of the API says "Crypto").
    A name that is not one of Eidolum's sectors is passed through."""
    text = _text(raw)
    if text is None:
        return None
    return _SECTOR_LABELS.get(text.lower(), text)


def sector_scope_note(raw: str, sector: str) -> str | None:
    """Say so when the user's word ('chips') is narrower than the sector used."""
    key = _sector_key(raw)
    if key in (sector.lower(), "it", "tech", "health", "health care", "financials",
               "financial", "finance", "industrial", "utility", "materials",
               "communication", "communications", "consumer discretionary",
               "discretionary", "consumer staples", "staples", "realestate",
               "information technology", "cryptocurrency", "cryptocurrencies",
               "crypto assets", "basic materials"):
        return None
    return (
        f"Eidolum groups stocks into 12 broad sectors, so '{raw.strip()}' is counted as "
        f"{sector}, which also holds "
        + ("other coins and crypto companies." if sector == "Crypto" else "other kinds of companies.")
    )


INACTIVE_AFTER_DAYS = 30

# Fewest scored calls on one ticker before a record is listed as "most accurate".
MIN_TICKER_CALLS = 10
# The API steps the stock list down to 5 when fewer than 3 forecasters have
# 10 calls on the stock; never lower than this.
MIN_TICKER_CALLS_FLOOR = 5


def ticker_min_calls(body: Any) -> int:
    """The minimum the stock list used: the API's top_min_used (10, or 5 on a
    thinly covered stock), 10 from an older API that does not say."""
    used = num(body.get("top_min_used")) if isinstance(body, dict) else None
    if used is None:
        return MIN_TICKER_CALLS
    return max(int(used), MIN_TICKER_CALLS_FLOOR)
# Rows on the stock card, which lists Wall St analysts only.
WALL_ST_TICKER_ROWS = 5

FEED_GAP_NOTE = (
    "No new calls recorded since {d}, but Eidolum's feed for this forecaster "
    "stopped delivering around then, so this does not show whether they "
    "stopped publishing. Do not call them inactive."
)


def activity(
    is_dormant: Any, last_call: Any, today: date | None
) -> dict[str, Any]:
    """still_active + an explanation when the answer is "we can't tell".

    The API marks a forecaster dormant only when the feed that covers them
    kept running for 30+ days after their last call. If it says "not
    dormant" although the last call is older than 30 days, the gap is ours
    (a data feed stopped), so the honest answer is unknown, not active.
    """
    if not isinstance(is_dormant, bool):
        return {}
    if is_dormant:
        return {"still_active": False}
    last = ev._parse_day(last_call)
    if today and last and last < today - timedelta(days=INACTIVE_AFTER_DAYS):
        return {
            "still_active": "unknown",
            "activity_note": FEED_GAP_NOTE.format(d=last.isoformat()),
        }
    return {"still_active": True}


# ── per-endpoint shapers ─────────────────────────────────────────────────────


# How people write a firm vs how Eidolum lists it.
_NAME_ALIASES = {
    "citigroup": "citi",
    "citibank": "citi",
    "citi group": "citi",
    "jpmorgan": "jp morgan",
    "jpm": "jp morgan",
    "jpmorgan chase": "jp morgan",
    "jp morgan chase": "jp morgan",
    "bank of america merrill lynch": "b of a",
    "bofa securities": "b of a",
    "merrill lynch": "b of a",
    "td cowen": "cowen",
    "stifel nicolaus": "stifel",
    "td securities": "td",
    "alliancebernstein": "bernstein",
    "sanford bernstein": "bernstein",
}
# Words a firm's name can end with that Eidolum's listing often leaves out.
_FIRM_TAIL = frozenset(
    "group inc corp corporation co company llc plc ltd lp ag sa nv securities capital "
    "markets research partners holdings financial advisors and the".split()
)


def _plain_name(raw: str) -> str:
    """Lower case, no dots or commas, single spaces: 'J.P. Morgan' -> 'jp morgan'."""
    return " ".join(re.sub(r"[.,]", "", raw).replace("&", " ").lower().split())


def name_queries(key: str, loose: bool = False) -> list[str]:
    """What was typed, then other ways the same forecaster may be listed:
    without dots ('J.P. Morgan' -> 'JP Morgan'), the usual short form of a
    firm ('Citigroup' -> 'citi'), without its legal tail ('KeyBanc Capital
    Markets' -> 'keybanc'). ``loose`` adds the first word alone, which is fine
    for a list of candidates but not for picking one forecaster ('Dan Smith'
    must not become some other Dan)."""
    typed = " ".join(key.split())
    hebrew = hebrew_name(typed)
    if hebrew:
        # A name typed in Hebrew: search the listed name (the API holds Latin
        # names only), and keep what was typed second.
        typed, key = hebrew, hebrew
    plain = _plain_name(typed)
    out = [typed]

    def add(q: str) -> None:
        if len(q) >= 2 and q.lower() not in (x.lower() for x in out):
            out.append(q)

    if plain != typed.lower():
        add(plain)
    if plain in _NAME_ALIASES:
        add(_NAME_ALIASES[plain])
    words = plain.split()
    while len(words) > 1 and words[-1] in _FIRM_TAIL:
        words = words[:-1]
    short = " ".join(words)
    add(_NAME_ALIASES.get(short, short))
    if loose and len(words) > 1 and len(words[0]) >= 4:
        add(words[0])
    return out


def is_filing_entity(r: dict[str, Any]) -> bool:
    """A company or person known only from insider filings, not a forecaster
    people quote. Same name as a bank's research arm more often than not."""
    return str(r.get("platform") or "").lower() == "insider"


def hide_filing_entities(
    key: str, rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """Search matches without insider-filing records, and how many were left
    out. Those are companies and private people known only from filings
    ('GOLDMAN NEAL I', 'BERNSTEIN DANIEL'), not forecasters anyone quotes:
    live 2026-12-15 a sweep listed 73 of them. One is kept when its name is
    exactly what was typed, and all are kept when nothing else matched."""
    if not any(not is_filing_entity(r) for r in rows):
        return rows, 0
    keep = [r for r in rows if not is_filing_entity(r) or _name_rank(key, r) == 0]
    return keep, len(rows) - len(keep)


def good_name_match(key: str, rows: list[dict[str, Any]]) -> bool:
    """Did the search find what was asked for: a record with exactly that
    name, or a forecaster (not just a filing entity) whose name starts with
    it? 'UBS Group AG' typed in full is that record; 'Citigroup' is not
    'CITIGROUP INC'."""
    return any(
        (rank := _name_rank(key, r)) == 0 or (rank < 2 and not is_filing_entity(r)) for r in rows
    )


def _name_rank(key: str, r: dict[str, Any]) -> int:
    """0 = the name is exactly what was typed, 1 = a word of the name or firm
    starts with it, 2 = it only appears inside a word or in the handle."""
    k = _plain_name(key)
    name = _plain_name(str(r.get("name") or ""))
    if name == k or name.replace(" ", "") == k.replace(" ", ""):
        return 0
    text = name + " " + _plain_name(str(r.get("firm") or ""))
    return 1 if re.search(r"(?<![a-z0-9])" + re.escape(k), text) else 2


def _words(raw: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _plain_name(raw))


def has_all_words(key: str, r: dict[str, Any]) -> bool:
    """G3: is this row the name that was asked for? Every typed word must
    start a word of the name or firm ('Dan Ives' -> 'Daniel Ives', 'UBS' ->
    'UBS Group AG'), or the whole name must be the handle ('meetkevin').
    'Morgan Housel' is not 'Morgan Stanley'; 'Mark Tilbury' is not 'Mark Lear'."""
    typed = _words(key)
    if not typed:
        return False
    have = _words(str(r.get("name") or "")) + _words(str(r.get("firm") or ""))
    if all(any(h.startswith(w) for h in have) for w in typed):
        return True
    handle = "".join(_words(str(r.get("handle") or "")))
    return bool(handle) and handle == "".join(typed)


NO_EXACT_MATCH_NOTE = (
    "No exact match: no tracked forecaster has every word of that name. The names listed "
    "are near names, not the person asked about; do not give their record as the answer."
)


NO_ONE = "No one by that name in Eidolum."
NO_ONE_NEXT = "Try the full name or the firm's name (eidolum_search_forecasters)."


def _edits(a: str, b: str, cap: int = 3) -> int:
    """Letters to change, add or drop to turn ``a`` into ``b`` (stops at cap)."""
    if abs(len(a) - len(b)) >= cap:
        return cap
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) >= cap:
            return cap
        prev = cur
    return min(prev[-1], cap)


def is_near(key: str, r: dict[str, Any]) -> bool:
    """A near name (red team GR6): it has the LAST word typed ('Ives' for
    'Dan Ives'), or the whole name is within 2 letters of what was typed
    ('Mark Minervini' for 'Mark Minervinni'). A shared first word is not
    near: 'Mark Tilbury' is not 'Mark Lear', 'Morgan Housel' is not 'Morgan
    Stanley'."""
    typed = _words(key)
    if not typed:
        return False
    have = (
        _words(str(r.get("name") or ""))
        + _words(str(r.get("firm") or ""))
        + _words(str(r.get("handle") or ""))
    )
    last = typed[-1]
    if len(last) >= 3 and last in have:
        return True
    whole = "".join(typed)
    for other in (r.get("name"), r.get("handle")):
        w = "".join(_words(str(other or "")))
        if w and _edits(whole, w) <= 2:
            return True
    return False


def near_names(key: str, rows: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    """Up to ``limit`` tracked names near what was typed (is_near), as names
    only: no record and no id (ids come only from search)."""
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for r in rows:
        if not isinstance(r, dict) or is_filing_entity(r) or not isinstance(r.get("id"), int):
            continue
        if r["id"] in seen or not is_near(key, r):
            continue
        seen.add(r["id"])
        out.append(_drop_none({
            "name": _text(r.get("name")),
            "firm": _text(r.get("firm")),
            "source": source_label(r.get("platform")),
        }))
        if len(out) >= limit:
            break
    return out


def near_names_text(key: str, near: list[dict[str, Any]], known: bool = False) -> str:
    """The miss sentence: near names (names only), or that nobody has that
    name. ``known``: the name is on Eidolum's own list, so we know who was
    meant and do not suggest another spelling."""
    if not near:
        return f" {NO_ONE}" + ("" if known else f" {NO_ONE_NEXT}")
    names = "; ".join(
        f"{n.get('name')}" + (f" ({n['source']})" if n.get("source") else "") for n in near
    )
    return (
        f" No exact match for '{' '.join(key.split())}'. Near names, not the same person: "
        f"{names}. Ask the user before using any of them."
    )


def by_name_match(key: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Search matches with the real name matches first. The API also matches
    inside words and handles ('ubs' finds 'Subsidiary' and a 'substack'
    handle); those stay, but after the names that start with what was typed.
    The API's own order (most scored calls first) is kept inside each group."""
    return sorted(rows, key=lambda r: (_name_rank(key, r), is_filing_entity(r)))


def close_name_matches(key: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows worth offering as "did you mean": a word of the name or firm
    starts with what was typed."""
    return [r for r in rows if _name_rank(key, r) < 2]


def search_row(r: dict[str, Any]) -> dict[str, Any]:
    """One row of GET /api/analysts?q=."""
    # On this endpoint total_predictions is the scored count, same as scored_predictions.
    # Older API versions computed "accuracy" with close calls as wrong (unlike
    # the profile). Show it only when the API says it uses the site-wide
    # three-tier definition, so search and profile can never disagree.
    acc = (
        accuracy_or_none(r.get("accuracy"), r.get("scored_predictions"))
        if r.get("accuracy_basis") == "three_tier"
        else None
    )
    return _drop_none(
        {
            "id": r.get("id"),
            "name": r.get("name"),
            "source": source_label(r.get("platform")),
            "firm": _text(r.get("firm")),
            "accuracy_pct": acc,
            "scored_calls": num(r.get("scored_predictions")),
            "sample_warning": ev.sample_warning(
                num(r.get("scored_predictions")), "scored calls", in_period=False
            ),
            "last_call_date": day(r.get("most_recent")),
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


# Rows on the leaderboard card, which lists Wall St analysts only.
PROVEN_BOARD_ROWS = 5
# Fewest up calls with a 13-week result on the default (return) board, as on
# the site's Best board; the API steps down to 20 / 10 on a thin board.
BOARD_MIN_UP_CALLS = 30
# Rows asked from the API so the card can fill up even when other sources
# hold many of the first places.
BOARD_FETCH_ROWS = 25
EARLIEST_PERIOD = date(2000, 1, 1)


def board_period(
    year: int | None, date_from: str | None, date_to: str | None, today: date
) -> dict[str, Any] | None:
    """The period a leaderboard question asks about, or None. Raises ValueError
    with a sentence the assistant can act on."""
    if year is None and not date_from and not date_to:
        return None
    if year is not None and (date_from or date_to):
        raise ValueError("Pass either year or date_from/date_to, not both.")

    def parse(raw: str, name: str, last: bool) -> date:
        """A date, also from '2025/3/5', '2025-03' (a month) or '2025' (a
        year): a month or year means its first day in date_from and its last
        day in date_to."""
        parts = re.split(r"[-/.]", raw.strip())
        try:
            nums = [int(p) for p in parts]
            if len(nums) == 3:
                return date(nums[0], nums[1], nums[2])
            if len(nums) == 2:
                y, m = nums
                if not last:
                    return date(y, m, 1)
                return (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
            if len(nums) == 1 and len(parts[0]) == 4:
                return date(nums[0], 12, 31) if last else date(nums[0], 1, 1)
        except ValueError:
            pass
        raise ValueError(f"{name} must be a date like 2025-01-31.")

    if year is not None:
        start, end, label = date(year, 1, 1), date(year, 12, 31), str(year)
    else:
        start = parse(date_from, "date_from", False) if date_from else EARLIEST_PERIOD
        end = parse(date_to, "date_to", True) if date_to else today
        label = None
    if start > today:
        raise ValueError(
            f"That period has not started yet (today is {today.isoformat()}). "
            "Eidolum only has calls that were already checked."
        )
    if start > end:
        raise ValueError("date_from must not be after date_to.")
    if end < EARLIEST_PERIOD:
        raise ValueError(
            f"Eidolum has no calls from before {EARLIEST_PERIOD.year}. Ask for a later period."
        )
    start = max(start, EARLIEST_PERIOD)
    out: dict[str, Any] = {"from": start.isoformat(), "to": min(end, today).isoformat()}
    if label:
        out["label"] = label + (" so far" if end > today else "")
    out["what_it_covers"] = (
        "Accuracy counts calls that were checked in this period. The return vs the "
        "S&P 500 counts calls whose 13-week result came in during this period. A call "
        "made near the end of the period is counted in the next one."
    )
    return out


def record_verdict(
    scored: float | None, accuracy: float | None, up_calls: float | None, above: float | None
) -> str | None:
    """One plain verdict on a record, the same rule as the cards (Nimrod,
    2026-12-16): "proven" = 30+ checked calls, right at least half the time
    and calls to rise that beat the S&P 500 (on 30+ measured); "not_proven" =
    fewer than 30 checked calls (or calls to rise); "weak" = enough calls
    but under half right or behind the S&P 500. None when the row has no
    calls to rise to judge (a down-call board)."""
    if scored is None or scored < TOP_NOW_MIN_CHECKED or accuracy is None:
        return "not_proven"
    if accuracy < TOP_NOW_MIN_ACCURACY:
        return "weak"
    if up_calls is None:
        return None
    if up_calls < TOP_NOW_MIN_UP_CALLS or above is None:
        return "not_proven"
    return "proven" if above > 0 else "weak"


# A board's period or filter decides what a person is ranked on, not whether
# their record is proven (Nimrod, 2026-12-16): the verdict comes from the
# whole history (the API's whole_record), and a row is listed when it also
# has at least BOARD_FLOOR checked calls in the board's own slice.
BOARD_FLOOR = 10
VERDICTS = ("proven", "not_proven", "weak")


def whole_verdict(block: Any) -> str | None:
    """The API's verdict on a whole record (services/whole_record), or None."""
    if isinstance(block, dict) and block.get("record") in VERDICTS:
        return block["record"]
    return None


def record_why(block: Any) -> str | None:
    """Why a whole record is not proven, in plain words, or None."""
    if not isinstance(block, dict):
        return None
    v = block.get("record")
    n, acc = num(block.get("checked_calls")), num(block.get("accuracy_pct"))
    up, above = num(block.get("up_calls_measured")), num(block.get("avg_13_week_return_above_sp500_pct"))
    if v == "not_proven":
        if not n or n < TOP_NOW_MIN_CHECKED:
            return f"only {int(n or 0)} checked calls" if n else "no checked calls yet"
        return (f"only {int(up or 0)} calls to rise with a 3-month result" if up
                else "no calls to rise with a 3-month result")
    if v == "weak":
        if acc is not None and acc < TOP_NOW_MIN_ACCURACY:
            return "right under half the time"
        return "the stocks they said would rise trailed the S&P 500"
    return None


def row_record(row: dict[str, Any]) -> str | None:
    """record_verdict for a shaped leaderboard row: the whole-record verdict
    when the API sends one, else from the row's own numbers."""
    if row.get("record") in VERDICTS:
        return row["record"]
    ret = row.get("return_vs_sp500") or {}
    return record_verdict(
        num(row.get("scored_calls")),
        num(row.get("accuracy_pct")),
        num(ret.get("up_calls_measured")),
        num(ret.get("avg_13_week_return_above_sp500_pct")),
    )


def listen_to(row: dict[str, Any], down: bool = False) -> bool:
    """A row the leaderboard card lists. With the API's whole record: a proven
    record (on a down-call board: 30+ checked calls right at least half the
    time over the whole history) and BOARD_FLOOR+ checked calls in the
    board's slice. Without it (an older API), the row's own numbers: a proven
    record, or on a down-call board 30+ checked calls right at least half the
    time."""
    whole = row.get("_whole")
    if isinstance(whole, dict):
        n = num(row.get("scored_calls"))
        if n is None or n < BOARD_FLOOR:
            return False
        if down:
            wn, wa = num(whole.get("checked_calls")), num(whole.get("accuracy_pct"))
            return bool(wn and wn >= TOP_NOW_MIN_CHECKED and wa is not None and wa >= TOP_NOW_MIN_ACCURACY)
        return whole.get("record") == "proven"
    v = row_record(row)
    if v is None:
        return True
    return v == "proven"


def _whole_accuracy(block: Any, scored: float | None) -> float | None:
    if not isinstance(block, dict) or whole_verdict(block) is None:
        return None
    n = num(block.get("checked_calls"))
    if not n or n == scored:
        return None
    return num(block.get("accuracy_pct"))


def leaderboard_row(
    r: dict[str, Any], today: date | None = None, period: dict[str, Any] | None = None
) -> dict[str, Any]:
    """One row of GET /api/leaderboard. ``period`` is the asked period, when
    the board was limited to one. No per-row sector list: it made boards
    up to 33 KB, and eidolum_get_forecaster gives each person's sectors."""
    scored = num(r.get("evaluated_predictions", r.get("scored_count")))
    right, close, wrong = num(r.get("hits")), num(r.get("nears")), num(r.get("misses"))
    # On filtered views (sector, timeframe) the API returns filtered scored
    # counts but all-time right/close/wrong. Only show the split when it adds up.
    if None in (scored, right, close, wrong) or right + close + wrong != scored:
        right = close = wrong = None

    # `alpha_calls` is only present when the row comes from the 13-week
    # market-beating board. Without it, `alpha` is an older per-call-window
    # metric that is not comparable, so it is left out.
    alpha_calls = num(r.get("alpha_calls"))
    vs_sp500 = None
    if alpha_calls is not None:
        plain = (num(r.get("avg_stock_return_13w")), num(r.get("avg_sp500_return_13w")))
        if r.get("alpha_direction") == "bearish":
            vs_sp500 = down_return_block(num(r.get("alpha")), int(alpha_calls), *plain)
        else:
            vs_sp500 = ev.return_block(num(r.get("alpha")), int(alpha_calls), *plain)
        if vs_sp500 is not None:
            vs_sp500["period"] = (
                f"{period['from']} to {period['to']}" if period else "last_2_years"
            )

    warnings = [
        w
        for w in (
            ev.sample_warning(scored, "scored calls", in_period=False),
            (vs_sp500 or {}).get("sample_warning"),
        )
        if w
    ]
    if vs_sp500:
        vs_sp500.pop("sample_warning", None)
    # With a verdict on the whole history, a slice's "not proven yet" would
    # contradict it (2025 board: Asiya "proven" next to "Only 18 scored
    # calls: not proven yet"). The row's own counts still say how many calls
    # each number rests on.
    if whole_verdict(r.get("whole_record")):
        warnings = []

    return _drop_none(
        {
            "rank": r.get("rank"),
            "id": r.get("id"),
            "name": r.get("name"),
            "source": source_label(r.get("platform")),
            "accuracy_pct": accuracy_or_none(r.get("accuracy_rate"), scored),
            "scored_calls": scored,
            "right": right,
            "close": close,
            "wrong": wrong,
            "return_vs_sp500": vs_sp500,
            # In a period the API counts only calls checked inside it, so its
            # open-call count is always 0: leave it out rather than say "none open".
            "open_calls": None if period else num(r.get("pending_count")),
            **activity(r.get("is_dormant"), r.get("last_prediction_at"), today),
            "last_call_date": day(r.get("last_prediction_at")),
            "sample_warnings": warnings or None,
            # The verdict on the whole history (the same on every board), and
            # the numbers behind it for listen_to; "_whole" is dropped before
            # the answer goes out.
            "record": whole_verdict(r.get("whole_record")),
            # The whole history's share right, when the row's own share is
            # only a slice of it (a period or a filter).
            "accuracy_whole_history_pct": _whole_accuracy(r.get("whole_record"), scored),
            "_whole": r.get("whole_record") if whole_verdict(r.get("whole_record")) else None,
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


def down_return_block(
    avg: float | None, n: int, stock: float | None = None, sp500: float | None = None
) -> dict[str, Any]:
    """The 13-week figure for DOWN calls: how far the stock fell behind the
    S&P 500 (the API flips the sign, so positive means the call was right).
    ``stock`` / ``sp500`` are the plain moves (a stock that fell is negative)."""
    out: dict[str, Any] = {"down_calls_measured": n}
    if avg is not None and n:
        out["avg_13_week_lag_of_stock_vs_sp500_pct"] = round(avg, 2)
        ev.add_plain_returns(out, stock, sp500)
    warn = ev.sample_warning(n, "down calls")
    if warn:
        out["sample_warning"] = warn
    return out


def add_return_from_track(row: dict[str, Any], track: dict[str, Any] | None) -> None:
    """Fill a leaderboard row's return vs the S&P 500 from the forecaster's track record.

    Used when the 13-week board was not what ranked the rows: the track
    record carries the same 2-year 13-week average for each forecaster.
    """
    if not track or not isinstance(track.get("recent_calls"), int):
        return
    avg = track.get("beat_market_pct")
    block = ev.return_block(
        avg if isinstance(avg, (int, float)) else None,
        track["recent_calls"],
        track.get("stock_return_pct"),
        track.get("sp500_return_pct"),
    )
    if block is None:
        return
    block["period"] = "last_2_years"
    warn = block.pop("sample_warning", None)
    if warn and not row.get("record"):
        row["sample_warnings"] = [*row.get("sample_warnings", []), warn]
    row["return_vs_sp500"] = block


def leaderboard_ranking(
    rows: list[dict[str, Any]], requested: str, period: dict[str, Any] | None = None
) -> str:
    when = "in the asked period" if period else "from the last 2 years"
    if requested == "accuracy":
        return "accuracy (share of scored calls that were right)"
    if rows and all("alpha_calls" in r for r in rows):
        if all(r.get("alpha_direction") == "bearish" for r in rows):
            return (
                "how far the stocks they called down fell behind the S&P 500 over 13 weeks, "
                f"on down calls {when}; longer records count for more, so a handful of "
                "calls cannot top the list"
            )
        return (
            f"how much their stocks beat the S&P 500 over 13 weeks on up calls {when}; "
            "longer records count for more, so a handful of calls cannot top the list"
        )
    if any(r.get("ranked_by") == "accuracy_fallback" for r in rows):
        return (
            "accuracy, for now: the ranking by gain over the S&P 500 is being rebuilt; "
            "ask again in a few minutes for it"
        )
    return (
        "accuracy, because too few calls in this view have a 13-week result against "
        "the S&P 500 to rank by gain"
    )


def board_ranked_on(rows: list[dict[str, Any]], requested: str) -> str:
    """Short key for the card: what the order of the rows rests on."""
    if requested != "accuracy" and rows and all("alpha_calls" in r for r in rows):
        down = all(r.get("alpha_direction") == "bearish" for r in rows)
        return "return_on_down_calls" if down else "return_on_up_calls"
    return "accuracy"


def board_min_calls(rows: list[dict[str, Any]]) -> int | None:
    """The fewest checked calls a filtered accuracy list asked of each
    forecaster, when the API says (older API versions do not)."""
    for r in rows:
        n = num(r.get("min_calls"))
        if n is not None and n > 0:
            return int(n)
    return None


def board_min_calls_note(rows: list[dict[str, Any]]) -> str | None:
    """The API's sentence for a list that went below 30 checked calls."""
    for r in rows:
        note = r.get("min_calls_note")
        if isinstance(note, str) and note.strip():
            return note.strip()[:200]
    return None


def proven_board(
    rows: list[dict[str, Any]], source: str = "all", listed: list[dict[str, Any]] | None = None,
    down: bool = False,
) -> list[dict[str, Any]] | None:
    """The same ranking, proven records only, for the leaderboard card: every
    source (Wall St, YouTube, X), each with its source, so the card can label
    it. Taken from every fetched row, not only the ones the answer lists. None
    when no row says where it comes from. Only records worth listening to
    (listen_to) are kept, so the card never mixes verdicts (Nimrod,
    2026-12-16: "people just want to know who to listen to"; 2026-12-17: why
    does it say only Wall Street).

    A board asked for YouTube or X counts only calls from that source, also
    for a firm whose profile says Wall St (a bank's video channel), so there
    every row is labelled with the asked source."""
    if not any(r.get("source") for r in rows):
        return None
    asked = {"youtube": "YouTube", "x": "X"}.get(source)
    keep = ("id", "name", "accuracy_pct", "scored_calls", "right", "close", "wrong",
            "return_vs_sp500", "record", "accuracy_whole_history_pct", "eidolum_url")
    # A row the answer already lists in `rows` is named here by its rank there
    # instead of being repeated in full (answers were up to 45 KB).
    listed_rank = {
        r.get("id"): r.get("rank") or i for i, r in enumerate(listed or [], 1) if r.get("id") is not None
    }
    out = []
    for r in rows:
        src = asked or r.get("source")
        if not src or not r.get("name") or not listen_to(r, down):
            continue
        if source == "wallst" and src != "Wall St":
            continue
        if r.get("id") in listed_rank:
            item = {"id": r["id"], "name": r["name"], "same_as_row": listed_rank[r["id"]]}
        else:
            item = {k: r[k] for k in keep if k in r}
        item["source"] = src
        out.append(item)
        if len(out) >= PROVEN_BOARD_ROWS:
            break
    return out


def forecaster_profile(
    p: dict[str, Any],
    track: dict[str, Any] | None,
    sectors: dict[str, Any] | None,
    scored_calls: list[dict[str, Any]],
    calls_complete: bool,
    recent_limit: int,
    today: date,
    exact_periods: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """GET /api/forecaster/{id} (+ /track-record, /sectors, /accuracy-periods and
    scored-call pages). ``exact_periods`` are the API's own period counts; a
    period it does not cover falls back to counting the scored-call pages."""
    counts = p.get("prediction_counts") or {}
    fid = p.get("id")
    name = p.get("name") or "This forecaster"

    # NB: the API's `total_predictions` is the SCORED count; prediction_counts
    # says what each number is, so read those.
    right, close, wrong = (
        int(num(counts.get(k)) or 0) for k in ("hits", "nears", "misses")
    )
    career_acc = ev.accuracy_block(right, close, wrong)
    # Same formula as the site, rounded half up so it matches the leaderboard.
    accuracy = {
        "career": career_acc,
        **ev.accuracy_by_period(scored_calls, today, calls_complete),
        **(exact_periods or {}),
    }

    returns = ev.returns_by_period(track or {}, today)
    always_up = ev.always_up_check(track)

    sector_rows = None
    if sectors and isinstance(sectors.get("sector_strengths"), list):
        sector_rows = [
            _drop_none(
                {
                    "sector": s.get("sector"),
                    "accuracy_pct": accuracy_or_none(
                        s.get("accuracy"), s.get("scored", s.get("count"))
                    ),
                    "scored_calls": num(s.get("scored", s.get("count"))),
                    "sample_warning": ev.sample_warning(
                        num(s.get("scored", s.get("count"))), "scored calls"
                    ),
                }
            )
            for s in sectors["sector_strengths"][:8]
            if isinstance(s, dict)
        ] or None

    calls = [
        prediction_row(c) for c in scored_calls[:recent_limit] if isinstance(c, dict)
    ]

    return _drop_none(
        {
            "forecaster": _drop_none(
                {
                    "id": fid,
                    "name": p.get("name"),
                    "source": source_label(p.get("platform")),
                    "firm": _text(p.get("firm")),
                    "first_call_date": day(p.get("first_prediction_date")),
                    "last_call_date": day(p.get("last_prediction_at")),
                    **activity(
                        p.get("is_dormant"), p.get("last_prediction_at"), today
                    ),
                    "open_calls": num(counts.get("pending")),
                    "all_calls_tracked": num(
                        p.get("total_all_predictions", counts.get("all"))
                    ),
                    "eidolum_url": forecaster_url(fid),
                }
            ),
            "summary": forecaster_summary(name, accuracy, returns, always_up),
            **profile_record(p, accuracy, returns),
            "accuracy": accuracy,
            "return_vs_sp500": returns,
            "vs_always_saying_up": always_up,
            "sectors": sector_rows,
            "recent_scored_calls": calls,
            "how_to_read": HOW_TO_READ,
            "note": DISCLAIMER,
        }
    )


def profile_record(
    p: dict[str, Any], accuracy: dict[str, Any] | None, returns: dict[str, Any] | None
) -> dict[str, Any]:
    """{"record": verdict, "record_why": reason} on the whole history: the
    API's whole_record when sent, else the career accuracy and the career
    13-week numbers (the same rule)."""
    block = p.get("whole_record")
    if whole_verdict(block) is None:
        c = (accuracy or {}).get("career") or {}
        r = (returns or {}).get("career") or {}
        v = record_verdict(num(c.get("scored_calls")), num(c.get("accuracy_pct")),
                           num(r.get("up_calls_measured")) or 0,
                           num(r.get("avg_13_week_return_above_sp500_pct")))
        block = {
            "record": v or "not_proven", "checked_calls": c.get("scored_calls"),
            "accuracy_pct": c.get("accuracy_pct"),
            "up_calls_measured": r.get("up_calls_measured") or 0,
            "avg_13_week_return_above_sp500_pct": r.get("avg_13_week_return_above_sp500_pct"),
        }
    return _drop_none({"record": block["record"], "record_why": record_why(block)})


HOW_TO_READ = {
    "accuracy": ACCURACY_NOTE + " Periods group calls by the date their window ended.",
    "return_vs_sp500": (
        "Each up call is measured over the same 13 weeks (about 3 months). Lead with the two "
        "plain numbers: avg_13_week_stock_return_pct is how much the stocks they called rose "
        "on average 13 weeks after each call, and avg_13_week_sp500_return_pct is how much the "
        "S&P 500 rose over the same days (say e.g. 'their stocks rose 31% on average within 3 "
        "months; the S&P 500 rose 9% in the same time'). avg_13_week_return_above_sp500_pct is "
        "the gap between the two; it shows whether following the calls would have beaten "
        "simply holding the index, which accuracy alone does not. On a down-call board the "
        "stock figure is how much the stocks they called down moved (negative = they fell) "
        "and the lag figure is how far they fell behind the S&P 500 (positive = right). A "
        "board ranked by return orders on the gap with longer records counting for more, so "
        "a row can sit below one with a slightly bigger number; never present a weighted or "
        "adjusted figure, only these plain averages."
    ),
    "vs_always_saying_up": (
        "Stocks rise more often than they fall, so being right on direction is easy in a "
        "rising market. This compares the forecaster's up/down calls with someone who said "
        "'up' on the same stocks and dates every time."
    ),
    "sample_warning": (
        f"Shown when a number rests on fewer than {ev.SMALL_SAMPLE} calls. Mention it when "
        "you quote that number."
    ),
    "still_active": (
        "false = no new call in 30+ days while Eidolum's feed for them kept running. "
        "'unknown' = the feed itself paused, so there is no way to tell."
    ),
    "record": (
        "One plain verdict on each row, judged on the forecaster's whole history, so it is "
        "the same on every board: 'proven' (30+ checked calls, right at least half the time, "
        "and their calls to rise beat the S&P 500 on 30+ calls with a 3-month result), "
        "'not_proven' (fewer than 30 checked calls, or fewer than 30 calls to rise with a "
        "3-month result) or 'weak' (enough calls, but under half right or behind the S&P "
        "500). A board's period or filter only decides the order; a row needs 10+ checked "
        "calls in it. card_top, which the card shows, lists only proven records, from every source. When you name "
        "who to listen to, name the proven records; for anyone else you mention, say the "
        "verdict in plain words ('not proven yet', 'weak record'), never as a hedge."
    ),
}


def forecaster_summary(
    name: str,
    accuracy: dict[str, Any],
    returns: dict[str, Any] | None,
    always_up: dict[str, Any] | None,
) -> str:
    """A factual, quotable paragraph that keeps both metrics and their sample sizes together."""
    parts = []
    c = accuracy.get("career") or {}
    if c.get("scored_calls"):
        parts.append(
            f"{name} has {c['scored_calls']} scored calls: {c.get('right', 0)} right, "
            f"{c.get('close', 0)} close, {c.get('wrong', 0)} wrong ({c.get('accuracy_pct')}% accuracy)."
        )
    else:
        parts.append(f"{name} has no scored calls yet.")
    y2 = accuracy.get("last_2_years") or {}
    if y2.get("scored_calls"):
        partial = (
            " (counted from their most recent scored calls only, so it may miss some)"
            if y2.get("coverage_note")
            else ""
        )
        parts.append(
            f"In the last 2 years: {y2['accuracy_pct']}% accuracy on {y2['scored_calls']} "
            f"calls{partial}."
        )
    r = returns or {}
    r2, rc = r.get("last_2_years") or {}, r.get("career") or {}
    if r2.get("avg_13_week_return_above_sp500_pct") is not None:
        parts.append(
            f"Last 2 years: {ev.plain_return_words(r2)} "
            f"({r2['up_calls_measured']} calls)."
        )
    elif rc.get("avg_13_week_return_above_sp500_pct") is not None:
        parts.append(
            f"Over their career, {ev.plain_return_words(rc)} "
            f"({rc['up_calls_measured']} calls)."
        )
    if always_up and always_up.get("edge_pts") is not None:
        parts.append(
            f"Their up/down calls went the stated way {always_up['direction_right_pct']}% of the time vs "
            f"{always_up['always_up_pct']}% for always saying up ({always_up['calls']} calls, last 2 years)."
        )
    small = [
        block["sample_warning"]
        for block in (c, y2, r2, always_up or {})
        if isinstance(block, dict)
        and block.get("sample_warning")
        and (
            block.get("scored_calls")
            or block.get("up_calls_measured")
            or block.get("calls")
        )
    ]
    if small:
        parts.append("Caution: some of these numbers rest on few calls.")
    return " ".join(parts)


# Eidolum keeps coins under the plain symbol, but some name tables carry the
# US fund that trades under it (live 2026-12-15: BTC = "Grayscale Bitcoin
# Mini Trust ETF" on watchlist rows while the stock page says Bitcoin).
_COIN_NAMES = {"BTC": "Bitcoin", "ETH": "Ethereum"}


# Listing words some feeds append to the name: "Tesla, Inc. Common Stock",
# "Palantir Technologies Inc. Class A Common Stock", "Flex Ltd. Ordinary Shares".
_SHARE_CLASS_TAIL = re.compile(
    r"\s*[-,]?\s*(?:(?:Class|Series)\s+[A-Z]\s+)?(?:Common\s+Stock|Ordinary\s+Shares|"
    r"Common\s+Shares|American\s+Depositary\s+(?:Shares|Receipts)|Depositary\s+Shares|ADS|ADR)\s*$",
    re.I,
)


def company_name(ticker: Any, name: Any) -> str | None:
    """The company name for a call row, with a coin named as the coin and no
    listing words ("Common Stock", "Class A Ordinary Shares") at the end."""
    text = _text(name)
    if text:
        text = _SHARE_CLASS_TAIL.sub("", text).strip() or text
    coin = _COIN_NAMES.get(str(ticker or "").upper())
    if coin and text and coin.lower() in text.lower() and re.search(r"\b(trust|etf|fund)\b", text, re.I):
        return coin
    return text


def prediction_row(c: dict[str, Any]) -> dict[str, Any]:
    """A call inside a forecaster profile."""
    pid = c.get("id", c.get("prediction_id"))
    return _drop_none(
        {
            "ticker": c.get("ticker"),
            "company": company_name(c.get("ticker"), c.get("company_name")),
            "direction": direction_label(c.get("direction")),
            "call_date": day(c.get("prediction_date")),
            "check_date": day(c.get("evaluation_date")),
            "window_days": num(c.get("window_days")),
            "result": result_label(c.get("outcome")),
            "sector": sector_label(c.get("sector")),
            "eidolum_url": call_url(pid),
        }
    )


def _point_to_listed(
    rows: list[dict[str, Any]] | None, listed: list[dict[str, Any]]
) -> list[dict[str, Any]] | None:
    """A Wall St row the answer already lists in full is named by its place in
    that list (`same_as_row`, counted from 1) instead of being repeated."""
    if rows is None:
        return None
    where = {r.get("id"): i for i, r in enumerate(listed, 1) if r.get("id") is not None}
    return [
        {"id": r["id"], "name": r.get("name"), "same_as_row": where[r["id"]]}
        if r.get("id") in where
        else r
        for r in rows
    ]


def _who(f: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(f, dict):
        return None
    return _drop_none(
        {
            "id": f.get("id"),
            "name": f.get("name"),
            "firm": _text(f.get("firm")),
            # No overall accuracy here: the API gives it without a call
            # count (and as 0.0 when there is none), so a "100%" could rest
            # on two calls. eidolum_get_forecaster has the sized record.
            "eidolum_url": forecaster_url(f.get("id")),
        }
    )


def _newest_listed_call(fid: Any, body: dict[str, Any]) -> dict[str, Any] | None:
    """A forecaster's newest call among the ones the stock page lists (open
    calls and the latest checked ones). Fallback for an API that does not
    send latest_call with each ranked forecaster."""
    best = None
    for key in ("pending_predictions", "recent_predictions"):
        for c in body.get(key) or []:
            if not isinstance(c, dict) or (c.get("forecaster") or {}).get("id") != fid:
                continue
            d = c.get("prediction_date")
            if isinstance(d, str) and (best is None or d > best.get("prediction_date", "")):
                best = {
                    "prediction_id": c.get("id", c.get("prediction_id")),
                    "direction": c.get("direction"),
                    "prediction_date": d,
                    "evaluation_date": c.get("evaluation_date"),
                    "outcome": c.get("outcome") or ("pending" if key == "pending_predictions" else None),
                }
    return best


def latest_call_block(f: dict[str, Any], body: dict[str, Any]) -> dict[str, Any] | None:
    """The forecaster's newest call on this stock, open or checked: direction,
    dates and, once checked, the result. What they said, not a forecast."""
    raw = f.get("latest_call")
    if not isinstance(raw, dict):
        raw = _newest_listed_call(f.get("id"), body)
    if not isinstance(raw, dict) or not day(raw.get("prediction_date")):
        return None
    result = result_label(raw.get("outcome"))
    is_open = result == "open"
    return _drop_none(
        {
            "direction": direction_label(raw.get("direction")),
            "call_date": day(raw.get("prediction_date")),
            "result": result,
            # An open call is checked on this date; a checked one was checked then.
            "check_date": day(raw.get("evaluation_date")),
            "is_open": is_open,
            "eidolum_url": call_url(raw.get("prediction_id")),
        }
    )


def ticker_calls(
    body: dict[str, Any], limit: int, include_open: bool, today: date | None = None
) -> dict[str, Any]:
    """GET /api/asset/{ticker}/consensus.

    With ``today``, people who called the stock in the last year come first in
    both "most accurate" lists, and a record whose newest call on the stock is
    over a year old is marked ``over_a_year_ago`` (live 2026-12-15: 170 rows in
    these lists had made no call on the stock since before 2023; AAPL's first
    row last called it in 2019)."""
    ticker = (body.get("ticker") or "").upper()

    checked = []
    for c in body.get("recent_predictions") or []:
        if not isinstance(c, dict) or (c.get("outcome") or "").lower() == "pending":
            continue
        checked.append(
            _drop_none(
                {
                    "forecaster": _who(c.get("forecaster")),
                    "direction": direction_label(c.get("direction")),
                    "call_date": day(c.get("prediction_date")),
                    "result": result_label(c.get("outcome")),
                    "source": source_label(c.get("source_type")),
                    "eidolum_url": call_url(c.get("prediction_id", c.get("id"))),
                }
            )
        )
        if len(checked) >= limit:
            break

    # Only records with a real sample on this ticker. A forecaster who is
    # 3/3 on a stock tells you nothing; presenting them as "most accurate"
    # did (the NVDA answer led with five 100%-on-3-4-calls records).
    candidates = [
        f for f in (body.get("top_accurate_forecasters") or []) if isinstance(f, dict)
    ]
    min_calls = ticker_min_calls(body)
    list_note = _text(body.get("top_min_note")) if min_calls < MIN_TICKER_CALLS else None
    ranked = []
    left_out = 0
    for f in candidates:
        n = num(f.get("ticker_predictions"))
        if n is None or n < min_calls:
            left_out += 1
            continue
        right, close, wrong = (
            num(f.get(k)) for k in ("ticker_right", "ticker_close", "ticker_wrong")
        )
        split_ok = None not in (right, close, wrong) and right + close + wrong == n
        ranked.append(
            _drop_none(
                {
                    "id": f.get("id"),
                    "name": f.get("name"),
                    "firm": _text(f.get("firm")),
                    # Where their calls on this ticker came from. The card
                    # lists Wall St analysts only, so it needs this per row.
                    "source": SOURCE_KEYS.get(f.get("source") or ""),
                    "accuracy_on_this_ticker_pct": num(f.get("ticker_accuracy")),
                    "scored_calls_on_this_ticker": n,
                    "right": right if split_ok else None,
                    "close": close if split_ok else None,
                    "wrong": wrong if split_ok else None,
                    "sample_warning": ev.stock_sample_warning(n, "scored calls on this ticker"),
                    # Their newest call on this stock (open or checked), so
                    # "best record here" comes with "what they said last".
                    "latest_call_on_this_ticker": latest_call_block(f, body),
                    "eidolum_url": forecaster_url(f.get("id")),
                }
            )
        )
    best_overall = None
    if today is not None:
        cutoff = today - timedelta(days=OLD_CALL_DAYS)
        for r in ranked:
            lc = r.get("latest_call_on_this_ticker")
            d = ev._parse_day((lc or {}).get("call_date"))
            if lc and d:
                lc["over_a_year_ago"] = d < cutoff
        all_wall = [r for r in ranked if r.get("source") == "Wall St"]
        ordered_wall = _recent_first(all_wall, today)
        if all_wall and ordered_wall[0] is not all_wall[0]:
            best_overall = all_wall[0]
        ranked = _recent_first(ranked, today)
    best = ranked[:limit]
    # The same ranking, Wall St analysts only. Taken from the whole ranked
    # list, not from the first `limit` rows: on NVDA, YouTube channels held
    # six of the first ten places and the card had four analysts to show.
    # Left out when the API did not say where any row comes from.
    wall_st = (
        [r for r in ranked if r.get("source") == "Wall St"][:WALL_ST_TICKER_ROWS]
        if any(r.get("source") for r in ranked)
        else None
    )
    shrunk = bool(candidates) and all(
        f.get("ranking") == "shrunk_three_tier" for f in candidates
    )
    total_calls = num(body.get("total_predictions"))
    if total_calls == 0:
        best_note = (
            "Eidolum knows this symbol but has no calls on it yet, so there is no "
            "record to report."
        )
    elif best:
        best_note = (
            f"Only forecasters with at least {min_calls} scored calls on this ticker. "
            + (f"{list_note} " if list_note else "")
            + (
                "Ordered so that a short streak cannot outrank a long record; "
                "the accuracy shown is the plain figure."
                if shrunk
                else "Ordered by accuracy on this ticker."
            )
            + (
                " People who called it in the last year come first. When "
                "over_a_year_ago is true, say the person has made no call on the stock "
                "since that date: their record is old and says nothing about now."
                if today is not None
                else ""
            )
        )
    else:
        best_note = (
            f"No forecaster in Eidolum's list has {min_calls} or more scored calls "
            "on this ticker, so nobody can be called most accurate on it. Do not present "
            "smaller records as a ranking; use eidolum_leaderboard (e.g. by sector) instead."
        )

    open_calls = None
    if include_open:
        open_calls = [
            _drop_none(
                {
                    "forecaster": _who(c.get("forecaster")),
                    "direction": direction_label(c.get("direction")),
                    "call_date": day(c.get("prediction_date")),
                    "check_date": day(c.get("evaluation_date")),
                    "window_days": num(c.get("window_days")),
                    "source": source_label(c.get("source_type")),
                    "eidolum_url": call_url(c.get("id", c.get("prediction_id"))),
                }
            )
            for c in (body.get("pending_predictions") or [])[:limit]
            if isinstance(c, dict)
        ]

    return _drop_none(
        {
            "ticker": ticker,
            "company": company_name(body.get("ticker"), body.get("company_name")),
            "sector": sector_label(body.get("sector")),
            "eidolum_url": ticker_url(ticker) if ticker else None,
            "call_counts": _drop_none(
                {
                    "total": num(body.get("total_predictions")),
                    "up": num(body.get("bullish_count")),
                    "down": num(body.get("bearish_count")),
                    "neutral": num(body.get("neutral_count")),
                    "up_pct": num(body.get("bullish_pct")),
                    "down_pct": num(body.get("bearish_pct")),
                    "neutral_pct": num(body.get("neutral_pct")),
                    "open": num(body.get("pending_count")),
                }
            ),
            "recent_checked_calls": checked,
            "most_accurate_on_this_ticker": best,
            "most_accurate_min_calls": min_calls,
            "most_accurate_list_note": list_note,
            "wall_st_most_accurate_on_this_ticker": _point_to_listed(wall_st, best),
            "most_accurate_order": "called_it_in_the_last_year_first" if today is not None and best else None,
            "best_wall_st_record_overall": best_overall,
            "most_accurate_note": best_note,
            "open_calls": open_calls,
            "note": DISCLAIMER,
        }
    )


def overview(
    stats: dict[str, Any],
    summary: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """GET /api/homepage-stats plus a plain-language method summary."""
    return _drop_none(
        {
            "data_freshness": freshness(summary, today) or None,
            "forecasters_tracked": num(stats.get("forecasters_tracked")),
            "calls_tracked": num(stats.get("total_predictions")),
            "calls_scored": num(stats.get("verified_predictions")),
            "average_accuracy_pct": num(stats.get("avg_accuracy")),
            "how_it_works": (
                "Eidolum collects public stock calls from Wall Street analysts, YouTube and X, "
                "records the direction and date of each call, then checks it against what the "
                "stock actually did once the call's time window ends. "
                + ACCURACY_NOTE
                + " "
                "The leaderboard ranks forecasters by how much their recent up calls beat the "
                "S&P 500 over 13 weeks."
            ),
            "eidolum_url": site_url("/how-it-works"),
            "note": DISCLAIMER,
        }
    )


# ── what was checked lately, and how fresh each source is ───────────────────

SOURCE_KEYS = {"wallst": "Wall St", "youtube": "YouTube", "x": "X"}

# A month counts as thin when it holds under a quarter of a typical busy
# month for that source (the third-busiest of the last 12).
THIN_MONTH_SHARE = 0.25
# A source is "current" when its newest call is at most this many days old
# (covers a weekend plus a holiday for Wall St).
CURRENT_WITHIN_DAYS = 4

GAP_NOTE = (
    "Eidolum collected few or no {label} calls in {months}. Calls made in those "
    "months are mostly missing, so do not read silence there as no activity."
)
STALE_NOTE = (
    "The newest {label} call Eidolum has is from {d}. Anything said after that "
    "date is not in the data yet."
)


def _month_ranges(months: list[str]) -> list[str]:
    """['2026-07','2026-08','2026-11'] -> ['2026-07 to 2026-08', '2026-11']."""
    out: list[str] = []
    start = prev = None
    for m in sorted(months):
        y, mo = int(m[:4]), int(m[5:7])
        idx = y * 12 + mo
        if prev is not None and idx == prev + 1:
            prev = idx
            end = m
            continue
        if start is not None:
            out.append(start if start == end else f"{start} to {end}")
        start = end = m
        prev = idx
    if start is not None:
        out.append(start if start == end else f"{start} to {end}")
    return out


def source_freshness(key: str, raw: dict[str, Any], today: date | None) -> dict[str, Any]:
    """One source's block of GET /api/activity/scored-summary `freshness`."""
    label = SOURCE_KEYS[key]
    latest = ev._parse_day(raw.get("latest_call_date"))
    row: dict[str, Any] = {
        "source": label,
        "updated_through": latest.isoformat() if latest else None,
        "new_calls_last_7_days": num(raw.get("calls_last_7d")),
        "new_calls_last_30_days": num(raw.get("calls_last_30d")),
    }
    notes: list[str] = []
    if latest and today:
        age = (today - latest).days
        row["is_current"] = age <= CURRENT_WITHIN_DAYS
        if age > CURRENT_WITHIN_DAYS:
            notes.append(STALE_NOTE.format(label=label, d=latest.isoformat()))
    elif latest is None:
        row["is_current"] = False

    monthly = [
        m
        for m in (raw.get("monthly_calls") or [])
        if isinstance(m, dict) and isinstance(m.get("month"), str)
    ]
    this_month = today.strftime("%Y-%m") if today else None
    full = [m for m in monthly if m["month"] != this_month]  # current month is partial
    counts = sorted((num(m.get("calls")) or 0 for m in full), reverse=True)
    if len(counts) >= 3 and counts[2] > 0:
        typical = counts[2]
        thin = [
            m["month"]
            for m in full
            if (num(m.get("calls")) or 0) < THIN_MONTH_SHARE * typical
        ]
        if thin:
            ranges = _month_ranges(thin)
            row["thin_coverage_months"] = ranges
            notes.append(GAP_NOTE.format(label=label, months=", ".join(ranges)))
    if notes:
        row["freshness_note"] = " ".join(notes)
    return _drop_none(row)


def freshness(body: dict[str, Any] | None, today: date | None) -> list[dict[str, Any]]:
    raw = (body or {}).get("freshness")
    if not isinstance(raw, dict):
        return []
    return [
        source_freshness(k, raw[k], today)
        for k in SOURCE_KEYS
        if isinstance(raw.get(k), dict)
    ]


def _tally(raw: dict[str, Any], warn: bool = True) -> dict[str, Any]:
    scored = num(raw.get("scored")) or 0
    out = {
        "calls_checked": scored,
        "right": num(raw.get("right")),
        "close": num(raw.get("close")),
        "wrong": num(raw.get("wrong")),
        "accuracy_pct": num(raw.get("accuracy")),
        "sample_warning": ev.sample_warning(int(scored)) if warn else None,
    }
    return _drop_none(out)


def recently_checked(
    body: dict[str, Any], source: str | None, limit: int, today: date | None
) -> dict[str, Any]:
    """GET /api/activity/scored-summary -> what was checked in the window."""
    s = body.get("scored") if isinstance(body.get("scored"), dict) else {}
    by_source = s.get("by_source") if isinstance(s.get("by_source"), dict) else {}
    label = SOURCE_KEYS.get(source or "")

    def keep(row: dict[str, Any]) -> bool:
        return isinstance(row, dict) and (not source or row.get("source") == source)

    forecasters = [
        _drop_none(
            {
                "id": f.get("forecaster_id"),
                "name": f.get("name"),
                "firm": _text(f.get("firm")),
                "source": SOURCE_KEYS.get(f.get("source")),
                **_tally(f, warn=False),
                "overall_accuracy_pct": num(f.get("overall_accuracy")),
                "eidolum_url": forecaster_url(f.get("forecaster_id")),
            }
        )
        for f in (s.get("forecasters") or [])
        if keep(f)
    ]
    # "Most right" means most right calls: the API's order mixes in close calls.
    forecasters = sorted(
        forecasters,
        key=lambda f: (-(f.get("right") or 0), -(f.get("accuracy_pct") or 0), f.get("calls_checked") or 0),
    )[:limit]

    calls = [
        _drop_none(
            {
                "ticker": c.get("ticker"),
                "company": company_name(c.get("ticker"), c.get("company_name")),
                "direction": direction_label(c.get("direction")),
                "result": result_label(c.get("outcome")),
                "call_date": day(c.get("prediction_date")),
                "check_date": day(c.get("evaluation_date")),
                "window_days": num(c.get("window_days")),
                "forecaster": _drop_none(
                    {
                        "id": c.get("forecaster_id"),
                        "name": c.get("forecaster_name"),
                        "eidolum_url": forecaster_url(c.get("forecaster_id")),
                    }
                ),
                "source": SOURCE_KEYS.get(c.get("source")),
                "eidolum_url": call_url(c.get("id")),
            }
        )
        for c in (s.get("calls") or [])
        if keep(c)
    ][:limit]

    totals = by_source.get(source, {}) if source else s
    out = {
        "period": _drop_none(
            {"from": s.get("from"), "to": s.get("to"), "days": num(s.get("window_days"))}
        ),
        "source": label or "All sources",
        "checked": _tally(totals if isinstance(totals, dict) else {}),
        "by_source": None
        if source
        else [
            {"source": SOURCE_KEYS[k], **_tally(by_source[k])}
            for k in SOURCE_KEYS
            if isinstance(by_source.get(k), dict)
        ],
        "most_right_in_period": forecasters,
        "latest_checked_calls": calls,
        "data_freshness": freshness(body, today),
        "how_to_read": RECENTLY_SCORED_HOW_TO_READ,
        "eidolum_url": site_url("/activity"),
        "note": DISCLAIMER,
    }
    return _drop_none(out)


# ── should I trust this call? ───────────────────────────────────────────────

CHECK_CALL_HOW_TO_READ = (
    "Read it from narrow to wide: the record on this exact stock is the most "
    "relevant but usually rests on very few calls; the sector and overall "
    "records rest on more. A good overall record with a poor record on this "
    "stock (or the other way round) is worth saying. None of this says whether "
    "the new call will be right."
)


def _evidence_level(n: int) -> str:
    """How much a record on ONE stock says (stock thresholds: 5 and 10)."""
    if n == 0:
        return "none"
    if n < ev.STOCK_VERY_SMALL_SAMPLE:
        return "anecdote"
    if n < ev.STOCK_SMALL_SAMPLE:
        return "thin"
    return "solid"


def _counts_block(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    right, close, wrong = (int(num(raw.get(k)) or 0) for k in ("right", "close", "wrong"))
    return ev.accuracy_block(right, close, wrong)


def overall_record(
    profile: dict[str, Any], track: dict[str, Any] | None, today: date
) -> dict[str, Any]:
    """Everything a forecaster called: accuracy (profile counts), up calls vs
    the S&P 500 (last 2 years, else career) and the always-up comparison."""
    counts = profile.get("prediction_counts") or {}
    acc = ev.accuracy_block(
        *(int(num(counts.get(k)) or 0) for k in ("hits", "nears", "misses"))
    )
    returns = ev.returns_by_period(track or {}, today) or {}
    ret = returns.get("last_2_years") or returns.get("career")
    ret_period = "last_2_years" if returns.get("last_2_years") else "career"
    return _drop_none(
        {
            "accuracy": acc,
            "return_vs_sp500": {"period": ret_period, **ret} if ret else None,
            "vs_always_saying_up": ev.always_up_check(track),
        }
    )


def overall_sentences(overall: dict[str, Any]) -> list[str]:
    """The overall record in plain sentences, both measures with their sizes."""
    parts: list[str] = []
    acc = overall.get("accuracy") or {}
    if acc.get("scored_calls"):
        parts.append(
            f"Overall: {acc['accuracy_pct']}% accuracy on {acc['scored_calls']} scored "
            f"{ev._plural(int(acc['scored_calls']), 'calls')}."
        )
    ret = overall.get("return_vs_sp500") or {}
    if ret.get("avg_13_week_return_above_sp500_pct") is not None:
        parts.append(
            f"Overall, {ev.plain_return_words(ret)} ({ret['up_calls_measured']} calls, "
            f"{str(ret.get('period', 'career')).replace('_', ' ')})."
        )
    au = overall.get("vs_always_saying_up") or {}
    if au.get("edge_pts") is not None:
        parts.append(
            f"Their up/down calls went the stated way {au['direction_right_pct']}% of the "
            f"time vs {au['always_up_pct']}% for always saying up."
        )
    return parts


def check_call(
    profile: dict[str, Any],
    ticker: str,
    on_ticker: dict[str, Any] | None,
    track: dict[str, Any] | None,
    sectors: dict[str, Any] | None,
    consensus: dict[str, Any] | None,
    direction: str | None,
    today: date,
    other_matches: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One forecaster's record on one stock, its sector and overall.

    GET /api/forecaster/{id}/on-ticker/{ticker} plus the profile,
    /track-record, /sectors and the ticker's /consensus.
    """
    fid = profile.get("id")
    name = profile.get("name") or "This forecaster"
    ticker = ticker.upper()
    body = on_ticker if isinstance(on_ticker, dict) else {}
    rec = body.get("on_ticker") if isinstance(body.get("on_ticker"), dict) else None
    sector = sector_label(body.get("sector")) or sector_label((consensus or {}).get("sector"))
    # The stock page's name first, so this tool and the stock tool never
    # name one symbol differently (BTC is Bitcoin on both).
    company = company_name(body.get("ticker"), (consensus or {}).get("company_name") or body.get("company_name"))

    # 1. this exact stock
    stock: dict[str, Any] | None = None
    same_way: dict[str, Any] | None = None
    if rec is not None:
        all_calls = _counts_block(rec)
        stock = {
            **all_calls,
            "evidence": _evidence_level(all_calls["scored_calls"]),
            "up_calls": _counts_block(rec.get("up")),
            "down_calls": _counts_block(rec.get("down")),
            "open_calls": num(rec.get("open")),
            "first_call_date": day(rec.get("first_call_date")),
            "last_call_date": day(rec.get("last_call_date")),
            "latest_calls": [
                _drop_none(
                    {
                        "direction": direction_label(c.get("direction")),
                        "call_date": day(c.get("prediction_date")),
                        "check_date": day(c.get("evaluation_date")),
                        "window_days": num(c.get("window_days")),
                        "result": result_label(c.get("outcome")),
                        "eidolum_url": call_url(c.get("id")),
                    }
                )
                for c in (body.get("calls") or [])
                if isinstance(c, dict)
            ],
        }
        for block in (stock, stock["up_calls"], stock["down_calls"]):
            if 0 < block["scored_calls"] < ev.STOCK_VERY_SMALL_SAMPLE:
                block.pop("accuracy_pct", None)
            # One stock is judged on the stock thresholds (5 / 10), not 10 / 30.
            warn = ev.stock_sample_warning(block["scored_calls"], "scored calls on this stock")
            block.pop("sample_warning", None)
            if warn and block["scored_calls"]:
                block["sample_warning"] = warn
        if direction in ("up", "down"):
            same_way = {"direction": direction, **stock[f"{direction}_calls"]}
            stock["same_direction_calls"] = same_way
        stock = _drop_none(stock)

    # 2. the stock's sector
    sector_block = None
    if sector and sectors and isinstance(sectors.get("sector_strengths"), list):
        for s in sectors["sector_strengths"]:
            if isinstance(s, dict) and (s.get("sector") or "").lower() == sector.lower():
                n = num(s.get("scored", s.get("count")))
                sector_block = _drop_none(
                    {
                        "sector": s.get("sector"),
                        "accuracy_pct": num(s.get("accuracy")),
                        "scored_calls": n,
                        "sample_warning": ev.sample_warning(n, "scored calls"),
                    }
                )
                break

    # 3. everything they called
    overall = overall_record(profile, track, today)
    overall_acc = overall["accuracy"]
    ret = overall.get("return_vs_sp500")
    ret_period = (ret or {}).get("period", "career")
    always_up = overall.get("vs_always_saying_up")

    # 4. everyone else on this stock
    crowd = None
    if isinstance(consensus, dict):
        rank = None
        ranked = [
            f
            for f in (consensus.get("top_accurate_forecasters") or [])
            if isinstance(f, dict)
            and (num(f.get("ticker_predictions")) or 0) >= ticker_min_calls(consensus)
        ]
        for i, f in enumerate(ranked, 1):
            if f.get("id") == fid:
                rank = i
                break
        crowd = _drop_none(
            {
                "calls_tracked": num(consensus.get("total_predictions")),
                "up_pct": num(consensus.get("bullish_pct")),
                "down_pct": num(consensus.get("bearish_pct")),
                "rank_among_most_accurate_here": rank,
                "eidolum_url": ticker_url(ticker),
            }
        )

    # plain-language summary, narrow to wide
    parts: list[str] = []
    if stock is None:
        parts.append(f"The record of {name} on {ticker} alone is not available right now.")
    elif stock["scored_calls"] == 0:
        opened = stock.get("open_calls") or 0
        parts.append(
            f"{name} has no checked calls on {ticker} in Eidolum"
            + (f" ({int(opened)} still open)." if opened else ".")
            + " There is no record on this stock to judge."
        )
    else:
        # Under 5 calls a percentage says nothing: counts only.
        pct_txt = (
            f" ({stock['accuracy_pct']}% accuracy)" if stock.get("accuracy_pct") is not None else ""
        )
        parts.append(
            f"On {ticker}, {name} has {stock['scored_calls']} checked "
            f"{ev._plural(stock['scored_calls'], 'calls')}: {stock['right']} right, "
            f"{stock['close']} close, {stock['wrong']} wrong{pct_txt}."
        )
        if same_way is not None:
            if same_way["scored_calls"]:
                parts.append(
                    f"Of those, {same_way['scored_calls']} were {direction} "
                    f"{ev._plural(same_way['scored_calls'], 'calls')}: {same_way['right']} right, "
                    f"{same_way['close']} close, {same_way['wrong']} wrong."
                )
            else:
                parts.append(f"None of those were {direction} calls.")
        if stock["scored_calls"] < ev.STOCK_SMALL_SAMPLE:
            parts.append("That is too few calls to show skill on this stock.")
    if sector_block and sector_block.get("scored_calls"):
        parts.append(
            f"On {sector_block['sector']} stocks: {sector_block.get('accuracy_pct')}% accuracy "
            f"on {int(sector_block['scored_calls'])} "
            f"{ev._plural(int(sector_block['scored_calls']), 'calls')}."
        )
    if overall_acc.get("scored_calls"):
        parts.append(
            f"Overall: {overall_acc['accuracy_pct']}% accuracy on "
            f"{overall_acc['scored_calls']} scored "
            f"{ev._plural(int(overall_acc['scored_calls']), 'calls')}."
        )
    if ret and ret.get("avg_13_week_return_above_sp500_pct") is not None:
        parts.append(
            f"Overall, {ev.plain_return_words(ret)} ({ret['up_calls_measured']} calls, "
            f"{ret_period.replace('_', ' ')})."
        )
    if always_up and always_up.get("edge_pts") is not None:
        parts.append(
            f"Their up/down calls went the stated way {always_up['direction_right_pct']}% of the "
            f"time vs {always_up['always_up_pct']}% for always saying up."
        )

    return _drop_none(
        {
            "question": f"How have {name}'s calls on {ticker} turned out?"
            if direction is None
            else f"How have {name}'s calls on {ticker} turned out, especially {direction} calls?",
            "forecaster": _drop_none(
                {
                    "id": fid,
                    "name": profile.get("name"),
                    "source": source_label(profile.get("platform")),
                    "firm": _text(profile.get("firm")),
                    **activity(
                        profile.get("is_dormant"), profile.get("last_prediction_at"), today
                    ),
                    "last_call_date": day(profile.get("last_prediction_at")),
                    "eidolum_url": forecaster_url(fid),
                }
            ),
            "other_matches": other_matches or None,
            "stock": _drop_none(
                {
                    "ticker": ticker,
                    "company": company,
                    "sector": sector,
                    "eidolum_url": ticker_url(ticker),
                }
            ),
            "summary": " ".join(parts),
            **profile_record(profile, {"career": overall_acc},
                             ev.returns_by_period(track or {}, today)),
            "on_this_stock": stock,
            "in_this_sector": sector_block,
            "overall": overall,
            "everyone_on_this_stock": crowd,
            "how_to_read": CHECK_CALL_HOW_TO_READ,
            "note": DISCLAIMER,
        }
    )


# ── Wall St vs YouTube vs X: the same yardsticks, side by side ─────────────

SHOWDOWN_PERIODS = {"last_12_months": "12m", "last_2_years": "2y", "all_time": "all"}

SHOWDOWN_HOW_TO_READ = (
    "Each source is measured the same way. Accuracy: right = 1, close = 1/2, wrong = 0 "
    "over calls checked in the period. Up calls vs the S&P 500: each up call's 13-week "
    "return minus the S&P 500's over the same days, averaged over every call (the median "
    "is the middle call, so a few huge winners cannot carry it). Direction vs always up: "
    "how often up and down calls went the stated way, next to saying 'up' every time on "
    "the same stocks and dates. Forecasters beating the S&P 500: of those with 10+ "
    "measured up calls, how many averaged above it. Sources call different things (Wall "
    "St rates many large companies, YouTube and X fewer and bolder), and a source with a "
    "collection gap has fewer calls in those months, so compare the measures, not just "
    "the counts. A good record does not make the next call right."
)


def _showdown_side(key: str, raw: dict[str, Any]) -> dict[str, Any]:
    acc_raw = raw.get("accuracy") if isinstance(raw.get("accuracy"), dict) else {}
    acc = ev.accuracy_block(
        *(int(num(acc_raw.get(k)) or 0) for k in ("right", "close", "wrong"))
    )
    up = raw.get("up_vs_sp500") if isinstance(raw.get("up_vs_sp500"), dict) else {}
    d = raw.get("direction") if isinstance(raw.get("direction"), dict) else {}
    fv = raw.get("forecasters_vs_sp500") if isinstance(raw.get("forecasters_vs_sp500"), dict) else {}
    n_up = int(num(up.get("calls")) or 0)
    up_block = _drop_none(
        {
            "calls_measured": n_up,
            "avg_13_week_return_above_sp500_pct": num(up.get("avg_alpha")),
            "median_13_week_return_above_sp500_pct": num(up.get("median_alpha")),
            "sample_warning": ev.sample_warning(n_up, "up calls"),
        }
    )
    mine, base = num(d.get("right_pct")), num(d.get("always_up_pct"))
    dir_block = _drop_none(
        {
            "calls": int(num(d.get("calls")) or 0),
            "direction_right_pct": mine,
            "always_up_pct": base,
            "edge_pts": round(mine - base, 1)
            if isinstance(mine, (int, float)) and isinstance(base, (int, float))
            else None,
        }
    )
    measured, beat = int(num(fv.get("measured")) or 0), int(num(fv.get("beat_sp500")) or 0)
    return _drop_none(
        {
            "source": SOURCE_KEYS[key],
            "forecasters_checked": int(num(raw.get("forecasters")) or 0),
            "accuracy": acc,
            "up_calls_vs_sp500": up_block,
            "direction_vs_always_up": dir_block,
            "forecasters_beating_sp500": _drop_none(
                {
                    "measured": measured,
                    "beat_sp500": beat,
                    "share_pct": ev._round1(100 * beat / measured) if measured else None,
                }
            ),
        }
    )


def _best_of(sides: list[dict[str, Any]], value, count, even: float) -> str:
    """The source ahead on one measure, "about even" when the top two are
    within `even` points, or "too few calls" when fewer than two qualify."""
    ok = [
        (value(s), s["source"])
        for s in sides
        if isinstance(value(s), (int, float)) and (count(s) or 0) >= ev.SMALL_SAMPLE
    ]
    if len(ok) < 2:
        return "too few calls to compare"
    ok.sort(reverse=True)
    if ok[0][0] - ok[1][0] < even:
        return f"about even ({ok[0][1]} and {ok[1][1]})"
    return ok[0][1]


def source_showdown(
    body: dict[str, Any],
    period_name: str,
    sector_name: str | None,
    sector_note: str | None,
    freshness_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """GET /api/sources/showdown -> Wall St vs YouTube vs X."""
    raw = body.get("sources") if isinstance(body.get("sources"), dict) else {}
    sides = [_showdown_side(k, raw[k]) for k in SOURCE_KEYS if isinstance(raw.get(k), dict)]

    def acc(s):
        return s["accuracy"].get("accuracy_pct")

    def acc_n(s):
        return s["accuracy"].get("scored_calls")

    def ret(s):
        return s["up_calls_vs_sp500"].get("median_13_week_return_above_sp500_pct")

    def ret_n(s):
        return s["up_calls_vs_sp500"].get("calls_measured")

    def edge(s):
        return s["direction_vs_always_up"].get("edge_pts")

    def edge_n(s):
        return s["direction_vs_always_up"].get("calls")

    leaders = {
        "accuracy": _best_of(sides, acc, acc_n, EVEN_ACCURACY_PTS),
        "up_calls_vs_sp500_median": _best_of(sides, ret, ret_n, EVEN_RETURN_PTS),
        "vs_always_saying_up": _best_of(sides, edge, edge_n, EVEN_ACCURACY_PTS),
    }

    words = period_name.replace("_", " ")
    where = f" on {sector_name} stocks" if sector_name else ""
    parts = [f"Wall St vs YouTube vs X{where}, {words}:"]
    for s in sides:
        bits = []
        a = s["accuracy"]
        if a.get("scored_calls"):
            bits.append(f"{a['accuracy_pct']}% accuracy on {a['scored_calls']} checked calls")
        u = s["up_calls_vs_sp500"]
        if u.get("median_13_week_return_above_sp500_pct") is not None:
            bits.append(
                f"up calls {ev.fmt_pct(u['avg_13_week_return_above_sp500_pct'])} vs the S&P 500 "
                f"on average, {ev.fmt_pct(u['median_13_week_return_above_sp500_pct'])} for the "
                f"middle call ({u['calls_measured']} calls)"
            )
        d = s["direction_vs_always_up"]
        if d.get("edge_pts") is not None:
            bits.append(
                f"direction right {d['direction_right_pct']}% vs {d['always_up_pct']}% "
                "for always saying up"
            )
        f = s.get("forecasters_beating_sp500") or {}
        if f.get("measured"):
            bits.append(
                f"{f['beat_sp500']} of {f['measured']} forecasters beat the S&P 500 on average"
            )
        parts.append(f"{s['source']}: " + ("; ".join(bits) if bits else "no checked calls") + ".")
    parts.append(
        f"Ahead on accuracy: {leaders['accuracy']}. On up calls vs the S&P 500 (middle "
        f"call): {leaders['up_calls_vs_sp500_median']}. Against always saying up: "
        f"{leaders['vs_always_saying_up']}."
    )
    if sector_note:
        parts.append(sector_note)

    return _drop_none(
        {
            "period": _drop_none(
                {"name": period_name, "from": body.get("from"), "to": body.get("to")}
            ),
            "sector": sector_name,
            "sector_note": sector_note,
            "summary": " ".join(parts),
            "sources": sides,
            "leaders": leaders,
            "data_freshness": freshness_rows or None,
            "how_to_read": SHOWDOWN_HOW_TO_READ,
            "eidolum_url": board_url(sector=sector_name),
            "note": DISCLAIMER,
        }
    )


# ── decided soon: open calls whose check date is close ──────────────────────

DECIDED_SOON_HOW_TO_READ = (
    "These calls are still open: their result is not known yet. Each one is checked "
    "on its check date, so this lists who is about to be proven right or wrong, with "
    "each caller's checked record beside the call. It is not a forecast: a good past "
    "record does not make this call more likely to be right, and several callers on "
    "one stock is not a consensus. Records with 30+ checked calls are listed first, "
    "best accuracy first. Use eidolum_recently_scored after the date to see how they "
    "turned out."
)


def decided_soon(
    body: dict[str, Any], limit: int, today: date | None, freshness_rows: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """GET /api/activity/decided-soon -> open calls checked in the next N days."""
    by_source = body.get("by_source") if isinstance(body.get("by_source"), dict) else {}
    src = body.get("source")
    calls: list[dict[str, Any]] = []
    for c in body.get("calls") or []:
        if not isinstance(c, dict) or not _text(c.get("ticker")):
            continue
        rec = c.get("record") if isinstance(c.get("record"), dict) else {}
        right, close, wrong = (int(num(rec.get(k)) or 0) for k in ("right", "close", "wrong"))
        record = ev.accuracy_block(right, close, wrong)
        if record["scored_calls"] == 0:
            record = {"scored_calls": 0, "note": "No checked calls yet."}
        calls.append(
            _drop_none(
                {
                    "ticker": c["ticker"],
                    "company": company_name(c.get("ticker"), c.get("company_name")),
                    "direction": direction_label(c.get("direction")),
                    "call_date": day(c.get("prediction_date")),
                    "check_date": day(c.get("evaluation_date")),
                    "days_left": num(c.get("days_left")),
                    "window_days": num(c.get("window_days")),
                    "forecaster": _drop_none(
                        {
                            "id": c.get("forecaster_id"),
                            "name": _text(c.get("forecaster_name")),
                            "firm": _text(c.get("firm")),
                            "source": SOURCE_KEYS.get(c.get("source")),
                            "eidolum_url": forecaster_url(c.get("forecaster_id")),
                        }
                    ),
                    "forecaster_record": record,
                    "eidolum_url": call_url(c.get("id")),
                }
            )
        )
        if len(calls) >= limit:
            break

    total = int(num(body.get("open_calls_decided")) or 0)
    days = num(body.get("window_days"))
    label = SOURCE_KEYS.get(src or "") or "All sources"
    ticker = _text(body.get("ticker"))
    where = f" on {ticker}" if ticker else ""
    who = "" if label == "All sources" else f" {label}"
    if total == 0:
        summary = (
            f"No open{who} calls{where} reach their check date in the next {days} days "
            "in Eidolum's data."
        )
    else:
        summary = (
            f"{total} open{who} {ev._plural(total, 'calls')}{where} "
            f"{'reaches its' if total == 1 else 'reach their'} check date in "
            f"the next {days} days ({body.get('from')} to {body.get('to')})."
        )
        solid = [
            c for c in calls
            if (c["forecaster_record"].get("scored_calls") or 0) >= ev.SMALL_SAMPLE
        ]
        if solid:
            c = solid[0]
            r = c["forecaster_record"]
            summary += (
                f" The best record among them with 30+ checked calls: {c['forecaster'].get('name')} "
                f"({r['accuracy_pct']}% accuracy on {r['scored_calls']} checked calls), whose "
                f"{c['ticker']} {c.get('direction', '')} call is checked on {c.get('check_date')}."
            )
        summary += " Nothing here says which way a stock will go."
    notes = [f.get("freshness_note") for f in (freshness_rows or []) if f.get("freshness_note")]
    if notes:
        summary += (
            " Calls made while a source was thin are missing, so a quiet list can mean "
            "missing data, not few calls."
        )

    return _drop_none(
        {
            "period": _drop_none({"from": body.get("from"), "to": body.get("to"), "days": days}),
            "source": label,
            "ticker": ticker,
            "open_calls_decided": total,
            "by_source": None
            if src
            else [
                {"source": SOURCE_KEYS[k], "open_calls": int(num(by_source.get(k)) or 0)}
                for k in SOURCE_KEYS
            ],
            "summary": summary,
            "calls": calls,
            "data_freshness": freshness_rows or None,
            "how_to_read": DECIDED_SOON_HOW_TO_READ,
            "eidolum_url": ticker_url(ticker) if ticker else site_url("/activity"),
            "note": DISCLAIMER,
        }
    )


# ── paste a YouTube video: what was said in it, and how it turned out ─────

YOUTUBE_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|live/|embed/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])"
)
_BARE_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def youtube_video_id(raw: str) -> str | None:
    """The 11-character id from a YouTube link (watch, youtu.be, shorts, live,
    embed) or a bare id. None for anything else."""
    text = (raw or "").strip()
    if _BARE_YOUTUBE_ID_RE.match(text):
        return text
    m = YOUTUBE_ID_RE.search(text)
    return m.group(1) if m else None


VIDEO_HOW_TO_READ = (
    "Only calls clear enough to check (a stock, a direction, a time frame) are listed; "
    "vague or hedged remarks are left out, so the video may mention more stocks. A call "
    "is checked when its time window ends: 'open' means the result is not known yet. One "
    "video holds a handful of calls, so it shows what was said there, not whether the "
    "person is skilled: use the overall record for that. Eidolum only knows videos it "
    "has already checked; a video it does not have is saved to a list of requested "
    "videos and added later, not right away."
)

NOT_TRACKED_NOTE = (
    "Eidolum has no checked stock calls from this video. Either the channel is not one "
    "Eidolum tracks, the video is newer than Eidolum's YouTube data, or it holds no call "
    "clear enough to check. Eidolum does not watch new videos on the spot."
)


def video_check(
    body: dict[str, Any],
    profile: dict[str, Any] | None,
    track: dict[str, Any] | None,
    today: date,
    freshness_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """GET /api/simple/video-check (status found) plus the forecaster's
    profile and /track-record for the overall record. The video's title and
    link are not passed on: they belong to the channel."""
    expert = body.get("expert") if isinstance(body.get("expert"), dict) else {}
    fid = expert.get("id")
    prof = profile if isinstance(profile, dict) else {}
    name = _text(prof.get("name")) or _text(expert.get("name")) or "This forecaster"

    calls: list[dict[str, Any]] = []
    tally = {"right": 0, "close": 0, "wrong": 0, "open": 0}
    for c in body.get("calls") or []:
        if not isinstance(c, dict) or not _text(c.get("ticker")):
            continue
        result = result_label(c.get("outcome")) or "open"
        if result not in tally:
            result = "open"
        tally[result] += 1
        calls.append(
            _drop_none(
                {
                    "ticker": c["ticker"].strip().upper(),
                    "direction": direction_label(c.get("direction")),
                    "call_date": day(c.get("date")),
                    "result": result,
                    "is_open": result == "open",
                    "eidolum_url": call_url(c.get("id")),
                }
            )
        )
    checked = ev.accuracy_block(tally["right"], tally["close"], tally["wrong"])
    checked.pop("sample_warning", None)
    if 0 < checked["scored_calls"] < ev.STOCK_VERY_SMALL_SAMPLE:
        checked.pop("accuracy_pct", None)  # "2 of 3 right", never "67%"
    in_video = _drop_none(
        {
            "calls": len(calls),
            **checked,
            "open": tally["open"],
            "sample_warning": (
                "One video is a handful of calls: it shows what was said there, not skill."
                if calls
                else None
            ),
        }
    )

    overall = overall_record(prof, track, today) if prof else None
    if overall and not (overall.get("accuracy") or {}).get("scored_calls"):
        overall.pop("accuracy", None)

    published = day(body.get("published_at"))
    parts: list[str] = []
    when = f" (published {published})" if published else ""
    if not calls:
        parts.append(
            f"Eidolum knows this video from {name}{when} but found no call in it clear "
            "enough to check."
        )
    else:
        n = len(calls)
        bits = []
        if checked["scored_calls"]:
            bits.append(
                f"{tally['right']} right, {tally['close']} close, {tally['wrong']} wrong"
            )
        if tally["open"]:
            bits.append(f"{tally['open']} still open")
        tickers = ", ".join(f"{c['ticker']} {c.get('direction', '')}".strip() for c in calls[:6])
        more = f" and {n - 6} more" if n > 6 else ""
        parts.append(
            f"In this video{when}, {name} made {n} stock {ev._plural(n, 'calls')} Eidolum "
            f"could check ({tickers}{more}): {'; '.join(bits)}."
        )
        if checked["scored_calls"]:
            parts.append("One video is too few calls to judge skill.")
    if overall:
        parts.extend(overall_sentences(overall))

    return _drop_none(
        {
            "video": _drop_none(
                {
                    "youtube_video_id": _text(body.get("video_id")),
                    "published_date": published,
                }
            ),
            "found": True,
            "forecaster": _drop_none(
                {
                    "id": fid,
                    "name": name,
                    "source": source_label(prof.get("platform")) or "YouTube",
                    "firm": _text(prof.get("firm")) or _text(expert.get("firm")),
                    **activity(prof.get("is_dormant"), prof.get("last_prediction_at"), today),
                    "last_call_date": day(prof.get("last_prediction_at")),
                    "eidolum_url": forecaster_url(fid),
                }
            ),
            "summary": " ".join(parts),
            "in_this_video": in_video,
            "calls": calls,
            "overall": overall or None,
            "data_freshness": freshness_rows or None,
            "how_to_read": VIDEO_HOW_TO_READ,
            "eidolum_url": forecaster_url(fid) or site_url("/check"),
            "note": DISCLAIMER,
        }
    )


REQUESTED_NOTE = (
    "Eidolum has not checked this video yet. It was added to Eidolum's list of requested "
    "videos, which are added over time, most-asked first; it is not checked right away, "
    "so ask again in a few days."
)


def video_not_tracked(
    video_id: str,
    freshness_rows: list[dict[str, Any]] | None = None,
    requested: bool = False,
) -> dict[str, Any]:
    """The video is not in Eidolum: a plain answer, not an error. ``requested``
    when the server saved it on its list of requested videos."""
    return _drop_none(
        {
            "video": {"youtube_video_id": video_id},
            "found": False,
            "requested": True if requested else None,
            "summary": REQUESTED_NOTE if requested else NOT_TRACKED_NOTE,
            "data_freshness": freshness_rows or None,
            "how_to_read": VIDEO_HOW_TO_READ,
            "eidolum_url": site_url("/check"),
            "request_url": None if requested else _video_request_url(video_id),
            "request_note": None if requested else REQUEST_NOTE,
            "note": DISCLAIMER,
        }
    )


def _video_request_url(video_id: str) -> str | None:
    from .hosting import request_url

    return request_url("video", video_id)


# ── watchlist: what happened with the forecasters I follow ──────────────────

WATCHLIST_HOW_TO_READ = (
    "'checked' lists calls whose time window ended in the period, so their "
    "result became known then. 'new_calls' lists calls the forecaster made in "
    "the period (most are still open). A week is a small sample: it shows what "
    "just happened, not who is skilled. Use eidolum_get_forecaster for a full record."
)


def who_row(r: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """Name, source and link for a forecaster from a search row or a profile."""
    return _drop_none(
        {
            "id": r.get("id"),
            "name": r.get("name"),
            "source": source_label(r.get("platform")),
            "firm": _text(r.get("firm")),
            **activity(r.get("is_dormant"), r.get("last_prediction_at"), today),
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


def _activity_call(c: dict[str, Any], checked: bool) -> dict[str, Any]:
    return _drop_none(
        {
            "ticker": c.get("ticker"),
            "company": company_name(c.get("ticker"), c.get("company_name")),
            "direction": direction_label(c.get("direction")),
            "result": result_label(c.get("outcome")),
            "call_date": day(c.get("prediction_date")),
            "check_date": day(c.get("evaluation_date")) if checked else None,
            "window_days": num(c.get("window_days")),
            "eidolum_url": call_url(c.get("id")),
        }
    )


def _new_calls_block(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    count = int(num(raw.get("count")) or 0)
    return {
        "count": count,
        "up": int(num(raw.get("up")) or 0),
        "down": int(num(raw.get("down")) or 0),
        "calls": [_activity_call(c, False) for c in raw.get("calls") or [] if isinstance(c, dict)],
    }


def _checked_block(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    out = ev.accuracy_block(*(int(num(raw.get(k)) or 0) for k in ("right", "close", "wrong")))
    out["calls"] = [_activity_call(c, True) for c in raw.get("calls") or [] if isinstance(c, dict)]
    return out


def _list_tickers(calls: list[dict[str, Any]], limit: int = 4) -> str:
    seen: list[str] = []
    for c in calls:
        t = c.get("ticker")
        if t and t not in seen:
            seen.append(t)
    more = len(seen) - limit
    return ", ".join(seen[:limit]) + (f" and {more} more" if more > 0 else "")


def watchlist(
    entries: list[dict[str, Any]],
    not_found: list[str],
    days: int,
    summary_body: dict[str, Any] | None,
    today: date,
) -> dict[str, Any]:
    """Per followed forecaster: calls checked and calls made in the last `days` days.

    Each entry: {"query", "who" (search row or profile), "other_matches",
    "activity" (GET /api/forecaster/{id}/activity or None)}.
    """
    rows: list[dict[str, Any]] = []
    tot_r = tot_c = tot_w = tot_new = 0
    lines: list[str] = []
    period = None
    for e in entries:
        who = e["who"]
        name = who.get("name") or "This forecaster"
        act = e.get("activity")
        row: dict[str, Any] = {
            "asked_for": e["query"],
            "forecaster": who_row(who, today),
            "other_matches": e.get("other_matches") or None,
        }
        if not isinstance(act, dict):
            row["note"] = "Their latest activity is not available right now."
            lines.append(f"{name}: latest activity not available right now.")
            rows.append(_drop_none(row))
            continue
        w = act.get("window") if isinstance(act.get("window"), dict) else {}
        period = period or _drop_none(
            {"from": w.get("from"), "to": w.get("to"), "days": num(w.get("days"))}
        )
        checked = _checked_block(act.get("scored"))
        new = _new_calls_block(act.get("new_calls"))
        tot_r += checked["right"]
        tot_c += checked["close"]
        tot_w += checked["wrong"]
        tot_new += new["count"]
        row.update(
            checked=checked,
            new_calls=new,
            last_call_date=day(act.get("last_call_date")),
        )
        bits = []
        if checked["scored_calls"]:
            bits.append(
                f"{checked['scored_calls']} {ev._plural(checked['scored_calls'], 'calls')} got a "
                f"result ({checked['right']} right, {checked['close']} close, "
                f"{checked['wrong']} wrong: {_list_tickers(checked['calls'])})"
            )
        if new["count"]:
            bits.append(
                f"{new['count']} new {ev._plural(new['count'], 'calls')} "
                f"({new['up']} up, {new['down']} down"
                + (f", {hold} hold" if (hold := new["count"] - new["up"] - new["down"]) > 0 else "")
                + f": {_list_tickers(new['calls'])})"
            )
        if bits:
            lines.append(f"{name}: " + "; ".join(bits) + ".")
        else:
            last = row.get("last_call_date")
            row["note"] = "Nothing checked and no new calls in this period." + (
                f" Their latest call on record is from {last}." if last else ""
            )
            lines.append(f"{name}: nothing new" + (f" (latest call {last})." if last else "."))
        rows.append(_drop_none(row))

    n_checked = tot_r + tot_c + tot_w
    head = (
        f"Across {len(rows)} followed {ev._plural(len(rows), 'forecasters')}"
        + (f" from {period['from']} to {period['to']}" if period and period.get("from") else "")
        + f": {n_checked} {ev._plural(n_checked, 'calls')} got a result"
        + (f" ({tot_r} right, {tot_c} close, {tot_w} wrong)" if n_checked else "")
        + f" and {tot_new} new {ev._plural(tot_new, 'calls')} came in."
    )
    if not_found:
        lines.append("Not found in Eidolum: " + ", ".join(not_found) + ".")
    fresh = freshness(summary_body, today)
    return _drop_none(
        {
            "period": period or {"days": days},
            "summary": " ".join([head, *lines]),
            "forecasters": rows,
            "not_found": not_found or None,
            "data_freshness": fresh or None,
            "how_to_read": WATCHLIST_HOW_TO_READ,
            "note": DISCLAIMER,
        }
    )


# ── compare two forecasters ─────────────────────────────────────────────────

COMPARE_HOW_TO_READ = (
    "Each side's accuracy, return vs the S&P 500 and always-up comparison use "
    "the same rules as the leaderboard; with a sector they cover only calls on "
    "that sector's stocks. 'head_to_head' covers only stocks both of them made "
    "checked calls on, the fairest like-for-like view. A lead is called only "
    f"when both sides have at least {ev.VERY_SMALL_SAMPLE} calls behind the "
    "number and the gap is clear; otherwise it says too few calls or about even."
)

# Gaps smaller than these are reported as "about even".
EVEN_ACCURACY_PTS = 3.0
EVEN_RETURN_PTS = 1.0


def _lead(
    a_name: str, b_name: str, a_val: Any, b_val: Any, a_n: Any, b_n: Any, even: float
) -> str:
    if not isinstance(a_val, (int, float)) or not isinstance(b_val, (int, float)):
        return "not available for both"
    if (a_n or 0) < ev.VERY_SMALL_SAMPLE or (b_n or 0) < ev.VERY_SMALL_SAMPLE:
        return "too few calls to compare"
    if abs(a_val - b_val) < even:
        return "about even"
    return a_name if a_val > b_val else b_name


def _compare_side(
    who: dict[str, Any],
    side: dict[str, Any] | None,
    track: dict[str, Any] | None,
    sector_row: dict[str, Any] | None,
    sector: str | None,
    today: date,
    other_matches: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """One side: from the compare endpoint when available, else from the
    profile, /track-record and /sectors (no head-to-head then)."""
    counts = who.get("prediction_counts") or {}
    overall = ev.accuracy_block(
        *(int(num(counts.get(k)) or 0) for k in ("hits", "nears", "misses"))
    )
    out: dict[str, Any] = {"forecaster": who_row(who, today)}
    if isinstance(side, dict):
        rec = side.get("record") if isinstance(side.get("record"), dict) else {}
        acc = ev.accuracy_block(*(int(num(rec.get(k)) or 0) for k in ("right", "close", "wrong")))
        up = side.get("up_vs_sp500") if isinstance(side.get("up_vs_sp500"), dict) else {}
        n_up = num(up.get("calls"))
        ret = ev.return_block(
            num(up.get("avg_alpha")),
            int(n_up) if n_up is not None else None,
            num(up.get("avg_stock_return")),
            num(up.get("avg_sp500_return")),
        )
        if ret is not None:
            ret["period"] = "last_2_years"
            if ret.get("avg_13_week_return_above_sp500_pct") is None and ret["up_calls_measured"]:
                ret["note"] = (
                    f"Fewer than {ev.VERY_SMALL_SAMPLE} measured up calls, so no average is shown."
                )
        out.update(
            accuracy=acc,
            open_calls=num(side.get("open")),
            stocks_called=num(side.get("stocks_called")),
            return_vs_sp500=ret,
            vs_always_saying_up=ev.always_up_check(side),
        )
    else:
        if sector:
            r = sector_row or {}
            n = int(num(r.get("scored", r.get("count"))) or 0)
            acc = _drop_none(
                {
                    "scored_calls": n,
                    "accuracy_pct": accuracy_or_none(r.get("accuracy"), n),
                    "sample_warning": ev.sample_warning(n, "scored calls"),
                }
            )
        else:
            acc = overall
        ret = None
        returns = ev.returns_by_period(track or {}, today) or {}
        if returns.get("last_2_years"):
            ret = {"period": "last_2_years", **returns["last_2_years"]}
            if sector:
                ret["covers"] = "all of their up calls, not only this sector"
        out.update(
            accuracy=acc,
            open_calls=num(counts.get("pending")) if not sector else None,
            return_vs_sp500=ret,
            vs_always_saying_up=None if sector else ev.always_up_check(track),
        )
    if sector:
        out["all_sectors_accuracy"] = overall
    # One verdict on the whole history, the same as on every other card.
    out.update(profile_record(who, {"career": overall}, ev.returns_by_period(track or {}, today)))
    out["other_matches"] = other_matches or None
    return _drop_none(out)


def _h2h_block(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    out = ev.accuracy_block(*(int(num(raw.get(k)) or 0) for k in ("right", "close", "wrong")))
    return out


def compare(
    a: dict[str, Any],
    b: dict[str, Any],
    body: dict[str, Any] | None,
    sector: str | None,
    sector_note: str | None,
    today: date,
) -> dict[str, Any]:
    """Two forecasters side by side. ``a`` / ``b``: {"who" (profile),
    "other_matches", "track", "sectors"}; ``body``: GET /api/forecasters/compare
    or None when it is not available."""
    have = isinstance(body, dict)

    def sector_row(x: dict[str, Any]) -> dict[str, Any] | None:
        secs = (x.get("sectors") or {}).get("sector_strengths")
        for s in secs if isinstance(secs, list) else []:
            if isinstance(s, dict) and (s.get("sector") or "").lower() == (sector or "").lower():
                return s
        return None

    sides = [
        _compare_side(
            x["who"],
            (body or {}).get(k) if have else None,
            x.get("track"),
            sector_row(x),
            sector,
            today,
            x.get("other_matches"),
        )
        for k, x in (("a", a), ("b", b))
    ]
    na = sides[0]["forecaster"].get("name") or "The first forecaster"
    nb = sides[1]["forecaster"].get("name") or "The second forecaster"
    acc_a, acc_b = sides[0].get("accuracy") or {}, sides[1].get("accuracy") or {}
    ret_a, ret_b = sides[0].get("return_vs_sp500") or {}, sides[1].get("return_vs_sp500") or {}

    h2h = None
    if have and isinstance(body.get("shared"), dict):
        sh = body["shared"]
        h2h = _drop_none(
            {
                "stocks_both_called": num(sh.get("tickers")),
                "first": _h2h_block(sh.get("a")),
                "second": _h2h_block(sh.get("b")),
                "stocks": [
                    {
                        "ticker": t.get("ticker"),
                        "first": _h2h_block(t.get("a")),
                        "second": _h2h_block(t.get("b")),
                        "eidolum_url": ticker_url(t["ticker"]),
                    }
                    for t in sh.get("top") or []
                    if isinstance(t, dict) and isinstance(t.get("ticker"), str)
                ],
            }
        )

    leads = _drop_none(
        {
            "accuracy": _lead(
                na, nb, acc_a.get("accuracy_pct"), acc_b.get("accuracy_pct"),
                acc_a.get("scored_calls"), acc_b.get("scored_calls"), EVEN_ACCURACY_PTS,
            ),
            "return_vs_sp500": _lead(
                na, nb,
                ret_a.get("avg_13_week_return_above_sp500_pct"),
                ret_b.get("avg_13_week_return_above_sp500_pct"),
                ret_a.get("up_calls_measured"), ret_b.get("up_calls_measured"),
                EVEN_RETURN_PTS,
            ),
            "head_to_head_accuracy": _lead(
                na, nb, h2h["first"].get("accuracy_pct"), h2h["second"].get("accuracy_pct"),
                h2h["first"].get("scored_calls"), h2h["second"].get("scored_calls"),
                EVEN_ACCURACY_PTS,
            )
            if h2h and h2h.get("stocks_both_called")
            else None,
        }
    )

    where = f"{sector} stocks" if sector else "all stocks"
    parts = [f"{na} vs {nb} on {where}."]

    def acc_txt(name: str, x: dict[str, Any]) -> str:
        if not x.get("scored_calls"):
            return f"{name} has no checked calls"
        return f"{name} {x.get('accuracy_pct')}% on {x['scored_calls']} {ev._plural(x['scored_calls'], 'calls')}"

    parts.append(f"Accuracy: {acc_txt(na, acc_a)}; {acc_txt(nb, acc_b)}.")

    def ret_txt(name: str, x: dict[str, Any]) -> str:
        v = x.get("avg_13_week_return_above_sp500_pct")
        if v is None:
            return f"{name} not enough measured up calls"
        return f"{name} {ev.fmt_pct(v)} ({x['up_calls_measured']} calls)"

    if ret_a or ret_b:
        parts.append(
            f"Up calls vs the S&P 500 over 13 weeks, last 2 years: {ret_txt(na, ret_a)}; "
            f"{ret_txt(nb, ret_b)}."
        )
    if h2h and h2h.get("stocks_both_called"):
        f, s = h2h["first"], h2h["second"]
        parts.append(
            f"On the {h2h['stocks_both_called']} stocks both called: {na} {f.get('accuracy_pct')}% "
            f"on {f['scored_calls']} calls, {nb} {s.get('accuracy_pct')}% on {s['scored_calls']}."
        )
    elif h2h is not None:
        parts.append("They have no checked calls on the same stocks.")
    parts.append(
        "Lead: accuracy "
        + leads.get("accuracy", "n/a")
        + ", return "
        + leads.get("return_vs_sp500", "n/a")
        + (", head-to-head " + leads["head_to_head_accuracy"] if "head_to_head_accuracy" in leads else "")
        + "."
    )
    if any(
        (x.get("scored_calls") or 0) < ev.SMALL_SAMPLE for x in (acc_a, acc_b)
    ):
        parts.append("Caution: at least one side rests on few calls.")

    out = {
        "question": f"Who has the better checked record on {where}: {na} or {nb}?",
        "sector": sector,
        "sector_note": sector_note,
        "summary": " ".join(parts),
        "compared": sides,
        "leads": leads,
        "head_to_head": h2h,
        "head_to_head_note": None
        if have
        else "The stocks-both-called comparison is not available right now.",
        "how_to_read": COMPARE_HOW_TO_READ,
        "note": DISCLAIMER,
    }
    return _drop_none(out)


# ── final guard ──────────────────────────────────────────────────────────────


class UnsafeOutput(AssertionError):
    pass


def assert_safe(obj: Any, path: str = "$") -> None:
    """Raise if a forbidden field or a non-Eidolum link slipped into an output."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_KEYS:
                raise UnsafeOutput(f"forbidden field {path}.{k}")
            assert_safe(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            assert_safe(v, f"{path}[{i}]")
    elif (
        isinstance(obj, str)
        and "://" in obj
        and not (obj == SITE_BASE or obj.startswith(SITE_BASE + "/"))
        and not _request_link(obj)
    ):
        raise UnsafeOutput(f"non-Eidolum link at {path}")


def _request_link(text: str) -> bool:
    """The plug-in's own "ask Eidolum to add it" page (Part I3), and only
    that page, with what to add after '#'."""
    from .hosting import request_base

    return text.startswith(request_base() + "#") and " " not in text


# ── portfolio check: who said what about each holding ───────────────────────

# Holdings one portfolio check looks up (one stock-page request each).
PORTFOLIO_MAX = 15
# Ranked names per holding: Wall St first (what the card shows), then the
# best of YouTube / X when there are any.
PORTFOLIO_WALL_ST_ROWS = 3
PORTFOLIO_OTHER_ROWS = 2

PORTFOLIO_HOW_TO_READ = (
    "For each holding: the forecasters with the best checked record on that stock "
    "(10+ checked calls on it, or 5+ on a thinly covered stock, which is flagged), how "
    "their calls on it ended, and the newest call each of them made on it, with its date. "
    "This says who said what and how their earlier calls on the stock turned out. It is "
    "not a forecast: Eidolum's own test found that a good record on one stock does not "
    "make that person's next call on it more likely to be right. Do not turn it into a "
    "buy / sell / hold view, a score for the portfolio, or 'the experts expect this stock "
    "to rise / fall'. Say plainly which holdings Eidolum has no data on. Give the dates: "
    "a call made months ago may be outdated, and data_freshness says how far each source "
    "is updated. Wall St names come with whoever called the stock in the last year first "
    "(best_wall_st_record_overall is the best record of all when that person has not). "
    "When over_a_year_ago is true, say the person has made no call on the stock since "
    "that date: their record is old and says nothing about now."
)

NOT_IN_EIDOLUM_NOTE = (
    "Eidolum has no calls on {t}. It covers mainly US-listed stocks: index funds, mutual "
    "funds and shares listed outside the US are often missing. If this is a company name, "
    "pass the ticker symbol instead."
)
TASE_NOTE = "Eidolum does not cover shares listed in Tel Aviv, so there is nothing on {t}."


def _is_tase(sym: str) -> bool:
    return sym.endswith(".TA") or sym.isdigit()


def _compact_ranked(r: dict[str, Any]) -> dict[str, Any]:
    keep = (
        "id", "name", "firm", "source", "accuracy_on_this_ticker_pct",
        "scored_calls_on_this_ticker", "right", "close", "wrong", "sample_warning",
        "latest_call_on_this_ticker", "eidolum_url",
    )
    row = {k: r[k] for k in keep if k in r}
    n = num(row.get("scored_calls_on_this_ticker"))
    # Under 5 calls a percentage says nothing (the stock rule): counts only.
    if n is not None and n < ev.STOCK_VERY_SMALL_SAMPLE:
        row.pop("accuracy_on_this_ticker_pct", None)
    return row


# A newest call older than this is shown as "no call on it since ...": the
# person may no longer cover the stock, and the call says little about now.
OLD_CALL_DAYS = 365


def _mark_old_calls(h: dict[str, Any], today: date | None) -> None:
    if today is None:
        return
    cutoff = today - timedelta(days=OLD_CALL_DAYS)
    for key in ("most_accurate_wall_st", "most_accurate_other_sources"):
        for r in h.get(key) or []:
            lc = r.get("latest_call_on_this_ticker")
            d = ev._parse_day((lc or {}).get("call_date"))
            if lc and d:
                lc["over_a_year_ago"] = d < cutoff


def _said(lc: dict[str, Any] | None, ticker: str) -> str:
    if not lc:
        return ""
    if lc.get("over_a_year_ago"):
        return (
            f"; no call on {ticker} since {lc.get('call_date')} (then {lc.get('direction') or 'a call'}"
            + (f", turned out {lc['result']}" if lc.get("result") and not lc.get("is_open") else "")
            + ")"
        )
    bits = f"; newest call on {ticker}: {lc.get('direction') or 'a call'} on {lc.get('call_date')}"
    if lc.get("is_open"):
        return bits + (f", still open (checked on {lc['check_date']})" if lc.get("check_date") else ", still open")
    return bits + (f", turned out {lc['result']}" if lc.get("result") else "")


def _record_words(r: dict[str, Any]) -> str:
    n, right = num(r.get("scored_calls_on_this_ticker")), num(r.get("right"))
    who = r.get("name") or "?"
    if r.get("firm"):
        who += f" ({r['firm']})"
    if n is None:
        return who
    if right is not None:
        return f"{who}, {int(right)} of {int(n)} checked calls right"
    acc = num(r.get("accuracy_on_this_ticker_pct"))
    return f"{who}, {acc}% on {int(n)} checked calls" if acc is not None else f"{who}, {int(n)} checked calls"


def _recent_first(rows: list[dict[str, Any]], today: date | None) -> list[dict[str, Any]]:
    """Analysts who called the stock in the last year first, each group in the
    ranking's order. The best record often belongs to someone who stopped
    covering the stock years ago (live: AAPL's best record, last call 2019);
    a holder wants the best record among the people still calling it."""
    if today is None:
        return rows
    cutoff = today - timedelta(days=OLD_CALL_DAYS)

    def recent(r: dict[str, Any]) -> bool:
        d = ev._parse_day((r.get("latest_call_on_this_ticker") or {}).get("call_date"))
        return bool(d and d >= cutoff)

    return [r for r in rows if recent(r)] + [r for r in rows if not recent(r)]


def portfolio_holding(
    asked: str,
    sym: str | None,
    body: Any,
    error: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """One holding of a portfolio check, from GET /api/asset/{ticker}/consensus."""
    label = sym or asked.strip()
    if sym is None:
        return {
            "ticker": label,
            "coverage": "not_a_symbol",
            "coverage_note": f"'{label}' is not a ticker symbol. Pass symbols such as 'AAPL'.",
        }
    if error:
        return {"ticker": sym, "coverage": "could_not_load", "coverage_note": error}
    if not isinstance(body, dict) or not num(body.get("total_predictions")):
        return {
            "ticker": sym,
            "coverage": "not_in_eidolum",
            "coverage_note": (TASE_NOTE if _is_tase(sym) else NOT_IN_EIDOLUM_NOTE).format(t=sym),
        }
    full = ticker_calls(body, 25, include_open=False)
    t = full.get("ticker") or sym
    ranked = full.get("most_accurate_on_this_ticker") or []
    # Every ranked Wall St analyst (not only the stock card's five), so one
    # who still calls the stock can come first.
    all_wall = (
        [r for r in ranked if r.get("source") == "Wall St"]
        if full.get("wall_st_most_accurate_on_this_ticker") is not None
        else []
    )
    for r in all_wall:
        lc = r.get("latest_call_on_this_ticker")
        d = ev._parse_day((lc or {}).get("call_date"))
        if lc and d and today:
            lc["over_a_year_ago"] = d < today - timedelta(days=OLD_CALL_DAYS)
    ordered = _recent_first(all_wall, today)
    wall = [_compact_ranked(r) for r in ordered][:PORTFOLIO_WALL_ST_ROWS]
    best_overall = (
        _compact_ranked(all_wall[0]) if all_wall and ordered and ordered[0] is not all_wall[0] else None
    )
    others = [
        _compact_ranked(r) for r in ranked if r.get("source") and r.get("source") != "Wall St"
    ][:PORTFOLIO_OTHER_ROWS]
    min_calls = full.get("most_accurate_min_calls") or MIN_TICKER_CALLS

    if wall:
        coverage = "thin" if min_calls < MIN_TICKER_CALLS else "solid"
        note = (
            full.get("most_accurate_list_note")
            or f"Only {min_calls}+ checked calls per person on {t}: not proven yet."
        ) if coverage == "thin" else None
    elif ranked:
        coverage = "no_wall_st"
        note = (
            f"No Wall St analyst has {min_calls} or more checked calls on {t}; only YouTube / X "
            "records reach that."
        )
    else:
        coverage = "no_ranked_forecasters"
        note = (
            f"Eidolum has calls on {t}, but nobody has {MIN_TICKER_CALLS_FLOOR} or more checked "
            "calls on it, so nobody's record on it can be shown."
        )

    dates = [c.get("call_date") for c in full.get("recent_checked_calls") or [] if c.get("call_date")]
    open_dates = [
        day(c.get("prediction_date"))
        for c in body.get("pending_predictions") or []
        if isinstance(c, dict) and day(c.get("prediction_date"))
    ]
    cc = full.get("call_counts") or {}
    return _drop_none(
        {
            "ticker": t,
            "asked_as": sym if sym != t else None,
            "company": full.get("company"),
            "sector": full.get("sector"),
            "coverage": coverage,
            "coverage_note": note,
            "call_counts": _drop_none(
                {k: cc.get(k) for k in ("total", "up_pct", "down_pct", "neutral_pct", "open")}
            ) or None,
            "newest_checked_call_date": max(dates) if dates else None,
            "newest_open_call_date": max(open_dates) if open_dates else None,
            "most_accurate_wall_st": wall or None,
            # Shown first: the best record among analysts who called it in the
            # last year, when there is one; else the best record of all.
            "wall_st_order": (
                "called_it_in_the_last_year_first" if wall and today else None
            ),
            "best_wall_st_record_overall": best_overall,
            "most_accurate_other_sources": others or None,
            "min_calls_used": min_calls if ranked else None,
            "eidolum_url": full.get("eidolum_url"),
        }
    )


def portfolio(
    holdings: list[dict[str, Any]],
    not_checked: list[str],
    summary_body: dict[str, Any] | None,
    today: date | None,
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for h in holdings:
        counts[h["coverage"]] = counts.get(h["coverage"], 0) + 1
        _mark_old_calls(h, today)
    no_data = [h["ticker"] for h in holdings if h["coverage"] in ("not_in_eidolum", "not_a_symbol")]
    parts = [f"Checked {len(holdings)} {ev._plural(len(holdings), 'holdings')}"]
    if counts.get("solid"):
        parts.append(f"{counts['solid']} with Wall St analysts who have 10+ checked calls on the stock")
    if counts.get("thin"):
        parts.append(f"{counts['thin']} with thinner Wall St records (5 to 9 calls)")
    if counts.get("no_wall_st"):
        parts.append(f"{counts['no_wall_st']} with no ranked Wall St analyst")
    if counts.get("no_ranked_forecasters"):
        parts.append(f"{counts['no_ranked_forecasters']} with too few checked calls to rank anyone")
    if no_data:
        parts.append(f"{len(no_data)} not in Eidolum ({', '.join(no_data)})")
    if counts.get("could_not_load"):
        parts.append(f"{counts['could_not_load']} could not be loaded this time")
    head = parts[0] + ": " + "; ".join(parts[1:]) + "." if len(parts) > 1 else parts[0] + "."
    fresh = freshness(summary_body, today)
    return _drop_none(
        {
            "portfolio": _drop_none(
                {
                    "holdings_checked": len(holdings),
                    "solid": counts.get("solid"),
                    "thin": counts.get("thin"),
                    "no_wall_st": counts.get("no_wall_st"),
                    "no_ranked_forecasters": counts.get("no_ranked_forecasters"),
                    "not_in_eidolum": len(no_data) or None,
                    "could_not_load": counts.get("could_not_load"),
                }
            ),
            # The counts only (D5): each holding's own line is in the text
            # the assistant reads (portfolio_text), not repeated here.
            "summary": head,
            "holdings": holdings,
            "not_checked": not_checked or None,
            "data_freshness": fresh or None,
            "how_to_read": PORTFOLIO_HOW_TO_READ,
            "note": DISCLAIMER,
        }
    )


# ── portfolio check with a window: what happened on each holding lately (G1) ──
# "My weekly check": the same holdings, plus what changed in the last 7, 14 or
# 30 days. Eidolum keeps no list: the symbols come in with every call.

PORTFOLIO_WINDOWS = (7, 14, 30)
# When nothing is due inside the window, look this far ahead for the next date.
DUE_LOOKAHEAD_DAYS = 60
WINDOW_ROWS = 3  # named calls per holding in each part of the window
TEXT_NAMES = 2  # of those, named in the one-line summary
# Holdings Eidolum has calls on; the others get no window.
WINDOW_COVERAGE = ("solid", "thin", "no_wall_st", "no_ranked_forecasters")


def window_all_sources() -> bool:
    """The one switch for YouTube and X in the weekly window (red team GR1).

    Off (the default): the window counts and names Wall St calls only, because
    a YouTube or X call's date is still the day Eidolum read it, not the day
    it was said (PR 151). Turn on with EIDOLUM_WINDOW_ALL_SOURCES=1 once PR
    151's date fix is live."""
    return os.environ.get("EIDOLUM_WINDOW_ALL_SOURCES") == "1"


def window_source_param() -> dict[str, str]:
    """The source filter for the window's server reads."""
    return {} if window_all_sources() else {"source": "wallst"}


def _name_firm(name: Any, firm: Any) -> str:
    who = _text(name) or "?"
    return f"{who} ({_text(firm)})" if _text(firm) else who


def _counts_words(right: Any, close: Any, wrong: Any) -> str:
    parts = [f"{int(num(right) or 0)} right"]
    if num(close):
        parts.append(f"{int(num(close))} close")
    parts.append(f"{int(num(wrong) or 0)} wrong")
    return ", ".join(parts)


def _call_id(v: Any) -> int | None:
    n = num(v)
    return int(n) if n is not None and n == int(n) and n > 0 else None


def _call_id_from_url(u: Any) -> int | None:
    m = re.match(r"^https://www\.eidolum\.com/prediction/(\d{1,12})$", u) if isinstance(u, str) else None
    return int(m.group(1)) if m else None


def _soon_rows(body: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for c in (body or {}).get("calls") or [] if isinstance(body, dict) else []:
        if not isinstance(c, dict) or not day(c.get("evaluation_date")):
            continue
        rec = c.get("record") if isinstance(c.get("record"), dict) else {}
        right, close, wrong = (int(num(rec.get(k)) or 0) for k in ("right", "close", "wrong"))
        rows.append(
            _drop_none(
                {
                    "name": _text(c.get("forecaster_name")),
                    "firm": _text(c.get("firm")),
                    "source": SOURCE_KEYS.get(c.get("source") or ""),
                    "direction": direction_label(c.get("direction")),
                    "call_date": day(c.get("prediction_date")),
                    "check_date": day(c.get("evaluation_date")),
                    # The call's own number, so its seal is added (PR 157).
                    "call_id": _call_id(c.get("id")),
                    "checked_calls": right + close + wrong,
                    "right": right,
                    "close": close,
                    "wrong": wrong,
                }
            )
        )
    return rows


def holding_window(
    ranked: list[dict[str, Any]],
    soon: Any,
    soon_next: Any,
    days: int,
    today: date,
) -> dict[str, Any]:
    """New calls by ranked forecasters and calls due, for one holding.

    ``ranked`` is the stock page's ranking (ticker_calls rows, each with its
    newest call on the stock); ``soon`` is GET /api/activity/decided-soon for
    this stock and window, ``soon_next`` the same for DUE_LOOKAHEAD_DAYS when
    nothing is due inside the window. Calls decided are added later, from one
    request for every holding (portfolio_window_totals)."""
    start = today - timedelta(days=days - 1)
    new_calls = []
    wall_only = not window_all_sources()
    for r in ranked:
        if wall_only and r.get("source") != "Wall St":
            continue
        lc = r.get("latest_call_on_this_ticker") or {}
        d = ev._parse_day(lc.get("call_date"))
        if not d or d < start or d > today:
            continue
        new_calls.append(
            _drop_none(
                {
                    "name": r.get("name"),
                    "firm": r.get("firm"),
                    "source": r.get("source"),
                    "direction": lc.get("direction"),
                    "call_date": lc.get("call_date"),
                    "check_date": lc.get("check_date") if lc.get("is_open") else None,
                    "result": None if lc.get("is_open") else lc.get("result"),
                    "checked_calls_on_this_ticker": r.get("scored_calls_on_this_ticker"),
                    "right": r.get("right"),
                    "close": r.get("close"),
                    "wrong": r.get("wrong"),
                    "eidolum_url": r.get("eidolum_url"),
                    "call_id": _call_id_from_url(lc.get("eidolum_url")),
                }
            )
        )
    new_calls.sort(key=lambda c: c.get("call_date") or "", reverse=True)

    out: dict[str, Any] = {"new_calls_by_ranked": new_calls}
    if not isinstance(soon, dict):
        out["due_note"] = "Calls due could not be loaded this time."
        return out
    due_total = int(num(soon.get("open_calls_decided")) or 0)
    due_rows = _soon_rows(soon)
    out["due"] = _drop_none(
        {
            "calls": due_total,
            "to": _text(soon.get("to")),
            # The first date is exact only when every due call is listed.
            "first_check_date": min(r["check_date"] for r in due_rows)
            if due_rows and due_total <= len(due_rows) else None,
            "listed": due_rows[:WINDOW_ROWS] or None,
        }
    )
    if due_total == 0 and isinstance(soon_next, dict):
        later = int(num(soon_next.get("open_calls_decided")) or 0)
        later_rows = _soon_rows(soon_next)
        if later and later_rows and later <= len(later_rows):
            out["next_check_date"] = min(r["check_date"] for r in later_rows)
        elif later:
            out["due_in_next_60_days"] = later
        else:
            out["nothing_due_in_next_60_days"] = True
    return out


def _decided_rows(rows: list[Any], ticker: str) -> list[dict[str, Any]]:
    out = []
    for c in rows:
        if not isinstance(c, dict) or c.get("ticker") != ticker:
            continue
        out.append(
            _drop_none(
                {
                    "name": _text(c.get("forecaster_name")),
                    "source": SOURCE_KEYS.get(c.get("source") or ""),
                    "direction": direction_label(c.get("direction")),
                    "result": result_label(c.get("outcome")),
                    "call_date": day(c.get("call_day")),
                    "check_date": day(c.get("check_day")),
                    "call_id": _call_id(c.get("id")),
                }
            )
        )
    return out


def _window_line(t: str, w: dict[str, Any], days: int, decided_known: bool) -> str:
    """One true sentence about the window on one holding. Never padded.
    While the window is Wall St only (GR1), it says so."""
    wall = "" if window_all_sources() else "Wall St "
    who = "forecaster" if window_all_sources() else "analyst"
    bits: list[str] = []
    dec = w.get("decided")
    if dec and dec.get("calls"):
        n = int(dec["calls"])
        bits.append(
            f"{n} {wall}{ev._plural(n, 'calls')} decided ({_counts_words(dec.get('right'), dec.get('close'), dec.get('wrong'))})"
        )
    new = sorted(w.get("new_calls_by_ranked") or [], key=lambda c: c.get("source") != "Wall St")
    if new:
        named = "; ".join(
            f"{_name_firm(c.get('name'), c.get('firm'))}"
            + (f" [{c['source']}]" if c.get("source") and c.get("source") != "Wall St" else "")
            + f" said {c.get('direction') or 'something'} on {c.get('call_date')}"
            for c in new[:TEXT_NAMES]
        )
        more = f" and {len(new) - TEXT_NAMES} more" if len(new) > TEXT_NAMES else ""
        bits.append(f"new {wall}calls by ranked {who}s: {named}{more}")
    due = w.get("due") or {}
    if due.get("calls"):
        n = int(due["calls"])
        first = f", the first on {due['first_check_date']}" if due.get("first_check_date") else ""
        bits.append(f"{n} open {wall}{ev._plural(n, 'calls')} due by {due.get('to')}{first}")
    if bits:
        return f"Last {days} days on {t}: " + "; ".join(bits) + "."
    # A quiet window: say so once, with the next date when there is one.
    quiet = (
        f"Nothing new on {t} in the last {days} days: no {wall}calls decided, no new {wall}call "
        f"by a ranked {who}, no {wall}call due"
        if decided_known
        else f"No new {wall}call on {t} by a ranked {who} in the last {days} days, and no "
        f"{wall}call due"
    )
    quiet += f" in the next {days} days"
    if w.get("next_check_date"):
        quiet += f". Next call due: {w['next_check_date']}"
    elif w.get("due_in_next_60_days"):
        quiet += f". {w['due_in_next_60_days']} open {wall}calls are due within {DUE_LOOKAHEAD_DAYS} days"
    elif w.get("nothing_due_in_next_60_days"):
        quiet += f", nor in the next {DUE_LOOKAHEAD_DAYS}"
    return quiet + "."


def add_window(
    out: dict[str, Any], decided: Any, days: int, today: date
) -> dict[str, Any]:
    """Fold GET /api/activity/decided (one request, every holding) into each
    holding's window and add the top line. ``decided`` is None when the
    server does not offer that read yet; the answer then says so once."""
    start = today - timedelta(days=days - 1)
    per = {}
    rows: list[Any] = []
    if isinstance(decided, dict):
        per = {
            r.get("ticker"): r for r in decided.get("tickers") or [] if isinstance(r, dict)
        }
        rows = decided.get("calls") or []
    known = isinstance(decided, dict)
    tot = {"calls": 0, "right": 0, "close": 0, "wrong": 0}
    new_total = due_total = with_new = 0
    for h in out.get("holdings") or []:
        w = h.get("this_window")
        if not isinstance(w, dict):
            continue
        t = h["ticker"]
        if known:
            c = per.get(t) or {}
            n = int(num(c.get("decided")) or 0)
            w["decided"] = _drop_none(
                {
                    "calls": n,
                    "right": int(num(c.get("right")) or 0),
                    "close": int(num(c.get("close")) or 0),
                    "wrong": int(num(c.get("wrong")) or 0),
                    "newest": _decided_rows(rows, t)[:WINDOW_ROWS] or None,
                }
            )
            for k in tot:
                tot[k] += int(w["decided"].get(k) or 0)
        new = len(w.get("new_calls_by_ranked") or [])
        new_total += new
        with_new += 1 if new else 0
        due_total += int((w.get("due") or {}).get("calls") or 0)
        w["line"] = _window_line(t, w, days, known)
    n_h = sum(1 for h in out.get("holdings") or [] if isinstance(h.get("this_window"), dict))
    wall = "" if window_all_sources() else "Wall St "
    who = "forecasters" if window_all_sources() else "analysts"
    parts = []
    if known:
        parts.append(
            f"{tot['calls']} {wall}{ev._plural(tot['calls'], 'calls')} decided"
            + (f" ({_counts_words(tot['right'], tot['close'], tot['wrong'])})" if tot["calls"] else "")
        )
    parts.append(
        f"{new_total} new {wall}{ev._plural(new_total, 'calls')} by ranked {who}"
        + (f" on {with_new} {ev._plural(with_new, 'holdings')}" if new_total else "")
    )
    parts.append(f"{due_total} open {wall}{ev._plural(due_total, 'calls')} due in the next {days} days")
    line = f"Last {days} days ({start.isoformat()} to {today.isoformat()}), {n_h} {ev._plural(n_h, 'holdings')} with data: " + "; ".join(parts) + "."
    out["window"] = _drop_none(
        {
            "days": days,
            "from": start.isoformat(),
            "to": today.isoformat(),
            # GR1: which calls the window counts ("Wall St" until PR 151).
            "sources": "all" if window_all_sources() else "Wall St",
            "calls_decided": tot["calls"] if known else None,
            "right": tot["right"] if known else None,
            "close": tot["close"] if known else None,
            "wrong": tot["wrong"] if known else None,
            "new_calls_by_ranked": new_total,
            "holdings_with_new_calls": with_new,
            "open_calls_due": due_total,
            "line": line,
        }
    )
    return out


# ── the portfolio answer as short text for the assistant (D5) ────────────────
# The card reads the structured answer; the assistant reads this. 26 KB of
# JSON for 8 holdings became a few lines per holding (6 KB for 10 at most).

PORTFOLIO_TEXT_HOW_TO_READ = (
    "How to read: the name on each holding is the best Wall St record on that stock among "
    "analysts who called it in the last 12 months (else the best of all), with how their "
    "calls on it ended. Not a forecast or a rating: in Eidolum's own test a good record on "
    "a stock did not make the next call more likely right. No buy / sell / hold, no score "
    "for the portfolio. Name holdings with no data and give dates."
)


def _holding_text(h: dict[str, Any]) -> str:
    t, cov = h.get("ticker"), h.get("coverage")
    if cov in ("not_in_eidolum", "not_a_symbol", "could_not_load"):
        return f"{t}: {h.get('coverage_note')}"
    head = t + (f" ({h['company']})" if h.get("company") else "")
    wall = h.get("most_accurate_wall_st") or []
    if wall:
        top = wall[0]
        lc = top.get("latest_call_on_this_ticker") or {}
        # Who is named is said once, in the how-to-read line.
        line = f"{head}: {_record_words(top)}" + _said_short(lc)
        if cov == "thin":
            line += " (few checked calls: not proven yet)"
        old = h.get("best_wall_st_record_overall")
        if old:
            olc = old.get("latest_call_on_this_ticker") or {}
            line += f"; best record of all: {_record_words(old)}" + (
                f", last call on it {olc['call_date']}" if olc.get("call_date") else ""
            )
    else:
        line = f"{head}: {h.get('coverage_note')}"
        oth = h.get("most_accurate_other_sources") or []
        if oth:
            line = line.rstrip(". ") + f". Best other record: {_record_words(oth[0])} ({oth[0].get('source')})"
    cc = h.get("call_counts") or {}
    line = line.rstrip(". ")
    if num(cc.get("total")) and num(cc.get("neutral_pct")) == 100:
        line += f". All {int(cc['total'])} calls on it said hold"
    elif num(cc.get("up_pct")) is not None and num(cc.get("total")):
        line += f". {int(cc['total'])} calls on it, {cc['up_pct']}% up"
    return line + "."


def _said_short(lc: dict[str, Any]) -> str:
    if not lc.get("call_date"):
        return ""
    what = lc.get("direction") or "a call"
    if lc.get("over_a_year_ago"):
        return f"; no call on it since {lc['call_date']} (then {what})"
    if lc.get("is_open"):
        return f"; newest call: {what} on {lc['call_date']}, open" + (
            f" until {lc['check_date']}" if lc.get("check_date") else ""
        )
    return f"; newest call: {what} on {lc['call_date']}" + (
        f", turned out {lc['result']}" if lc.get("result") else ""
    )


def portfolio_text(out: dict[str, Any]) -> str:
    """Model-facing text of a portfolio answer: the top line, one or two lines
    per holding, the data dates, how to read it. No per-row links."""
    lines = []
    head = (out.get("summary") or "").strip()
    if out.get("window"):
        lines.append(out["window"]["line"])
    if head:
        lines.append(head)
    for h in out.get("holdings") or []:
        lines.append(_holding_text(h))
        w = h.get("this_window")
        if isinstance(w, dict) and w.get("line"):
            lines.append("  " + w["line"])
    if out.get("not_checked"):
        lines.append(
            f"Only the first {PORTFOLIO_MAX} holdings were checked; ask again for: "
            + ", ".join(out["not_checked"]) + "."
        )
    fresh = [f for f in out.get("data_freshness") or [] if f.get("updated_through")]
    if fresh:
        lines.append(
            "Updated through: "
            + "; ".join(
                f"{f.get('source')} {f['updated_through']}"
                + (f" (few calls collected {', '.join(f['thin_coverage_months'])})"
                   if f.get("thin_coverage_months") else "")
                for f in fresh
            )
            + "."
        )
    lines.append(PORTFOLIO_TEXT_HOW_TO_READ)
    if _site_links_on():
        # No pattern for links that fail while the site is dark (CR3).
        lines.append(f"Stock pages: {SITE_BASE}/asset/ followed by the symbol.")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def _site_links_on() -> bool:
    from .hosting import site_links_on

    return site_links_on()


_URL_RE = re.compile(r"https?://[^\s)\]]+")


def assert_safe_text(text: str) -> None:
    """The same link rule as assert_safe, for every link inside a text."""
    for u in _URL_RE.findall(text):
        assert_safe(u.rstrip(".,;"))


# ── what the top-ranked forecasters are calling now ──────────────────────────
# "What is the best stock to buy right now?" Eidolum never answers "buy X". It
# answers with what it has: which stocks the forecasters with the best checked
# records have open calls on, and how those people did before.

TOP_NOW_DEFAULT_ROWS = 5
TOP_NOW_MAX_ROWS = 15
TOP_NOW_NAMES = 4  # forecasters listed per stock

TOP_NOW_HOW_TO_READ = (
    "These are the stocks on which the forecasters at the top of Eidolum's ranking (people "
    "whose up calls beat the S&P 500 on average over 13 weeks, in the last 2 years) have "
    "calls still open, made in the last {days} days; each person counts once per stock "
    "(their newest call). It answers 'what are the people with the best checked record "
    "saying now', not 'what should I buy'. Every forecaster listed passed one bar, a proven "
    "record (record: 'proven', see record_bar): say so plainly once, with no small-sample "
    "hedging. The verdict is about their record, never about the stock. Do not present any stock as a recommendation, "
    "a safe pick or one that will rise / fall, and do not suggest how much to put in it. "
    "Say how many top forecasters are behind each stock (one person is one opinion), give "
    "each person's accuracy AND return vs the S&P 500 with the number of calls behind them, "
    "and give the call dates. Say that a good past record does not make the next call right: "
    "Eidolum's own tests found that following top forecasters' calls beat other analysts "
    "but did not reliably beat simply holding the S&P 500 in recent years. If the user "
    "asked about something Eidolum does not track (risk, dividends, valuation, price "
    "targets, how much to invest, day trading), say so plainly and answer only the part "
    "Eidolum covers."
)

TOP_NOW_EMPTY = {
    "up": "None of the top-ranked forecasters has an open up call{where} right now.",
    "down": "None of the top-ranked forecasters has an open down call{where} right now.",
    "split": "The top-ranked forecasters do not disagree on any stock{where} right now: "
    "where two or more of them called the same stock, they called it the same way.",
}

_TOP_NOW_TITLES = {
    "up": "Stocks the top-ranked forecasters are calling up now",
    "down": "Stocks the top-ranked forecasters are calling down now",
    "split": "Stocks the top-ranked forecasters disagree on now",
}


def _source_key(platform: Any) -> str | None:
    label = source_label(platform if isinstance(platform, str) else None)
    return {"Wall St": "wallst", "YouTube": "youtube", "X": "x"}.get(label or "")


def _expert_row(e: dict[str, Any], today: date | None) -> dict[str, Any]:
    """A best expert in leaderboard_row's words (accuracy and return side by side)."""
    board = {
        "rank": e.get("rank"),
        "id": e.get("id"),
        "name": e.get("name"),
        "platform": e.get("platform"),
        "accuracy_rate": e.get("accuracy_rate"),
        "evaluated_predictions": e.get("scored_count"),
        "hits": e.get("hits"),
        "nears": e.get("nears"),
        "misses": e.get("misses"),
        "alpha": e.get("alpha"),
        "alpha_calls": e.get("alpha_calls"),
        "avg_stock_return_13w": e.get("avg_stock_return_13w"),
        "avg_sp500_return_13w": e.get("avg_sp500_return_13w"),
    }
    row = leaderboard_row(board, today)
    keep = ("rank", "id", "name", "source", "accuracy_pct", "scored_calls", "right", "close",
            "wrong", "return_vs_sp500", "sample_warnings", "eidolum_url")
    out = {k: row[k] for k in keep if k in row}
    if "rank" in out:
        out["rank_on_eidolum_board"] = out.pop("rank")
    firm = _text(e.get("firm"))
    if firm and firm != e.get("name"):
        out["firm"] = firm
    return out


def _stock_sector_matches(raw: Any, wanted: str) -> bool:
    name = normalize_sector(raw) if isinstance(raw, str) and raw.strip() else None
    return name == wanted


# A "top-ranked forecaster" needs this many up calls with a 13-week result
# (Nimrod, 2026-12-15: "bar 30", as on the site's Best board).
TOP_NOW_MIN_UP_CALLS = 30
# ... and this many checked calls behind the accuracy shown, right at least
# half the time (Nimrod, 2026-12-16: one "proven record" bar, no warnings (first called "strong record")).
TOP_NOW_MIN_CHECKED = 30
TOP_NOW_MIN_ACCURACY = 50.0
RECENTLY_SCORED_HOW_TO_READ = (
    "These are calls whose time window ended in the period, so their result "
    "became known then. One week is a small sample: it shows what just "
    "happened, not who is skilled. Use eidolum_get_forecaster for a full record."
)
# Standing sentences with numbers in them (tight.py matches them by these).
TOP_NOW_HOW_CHOSEN = (
    "Top-ranked forecasters = the {n} highest on Eidolum's ranking whose up calls beat the "
    "S&P 500 on average over 13 weeks (last 2 years), each on at least {up} up calls and at "
    "least {checked} checked calls, right at least half the time. Only their calls still open "
    "and made in the last {days} days count, one per person per stock. A stock is listed for "
    "up or down when at least two thirds of the top forecasters who called it agree."
)
TOP_RANKED_HOW_CHOSEN = (
    "Top-ranked = the top of Eidolum's ranking whose up calls beat the S&P 500 on average "
    "over 13 weeks (last 2 years, at least {up} up calls, right at least half the time); "
    "eidolum_top_calls_now lists their records. Their newest open call on the stock counts. "
    "This is what they say, not a forecast: say how many people it is and give the dates."
)

PROVEN_RECORD = (
    f"Proven record: over their whole history, {TOP_NOW_MIN_CHECKED}+ checked calls, right at "
    "least half the time, and the stocks they said would rise beat the S&P 500 over 3 months."
)


def top_calls_now(
    body: dict[str, Any],
    *,
    direction: str = "up",
    sector: str | None = None,
    sector_note: str | None = None,
    source: str = "all",
    limit: int = TOP_NOW_DEFAULT_ROWS,
    today: date | None = None,
    summary_body: dict[str, Any] | None = None,
    complete: bool = True,
) -> dict[str, Any]:
    """GET /api/simple/best-experts-now, filtered and ranked for one question.

    ``complete`` is False when the API only had the home page's top picks
    (up calls agreed on by 2+, top 10): then fewer stocks can show up.
    """
    days = num(body.get("open_call_days")) or 180
    # Same floor as the API (simple_views.BEST_MIN_CALLS), so an API from
    # before that change cannot list a record that rests on a handful of calls.
    experts: dict[Any, dict[str, Any]] = {
        e["id"]: e for e in (body.get("experts") or [])
        if isinstance(e, dict) and e.get("id") is not None
        and (num(e.get("alpha_calls")) is None or num(e.get("alpha_calls")) >= TOP_NOW_MIN_UP_CALLS)
        and (num(e.get("scored_count")) is None or num(e.get("scored_count")) >= TOP_NOW_MIN_CHECKED)
        and (num(e.get("accuracy_rate")) is None or num(e.get("accuracy_rate")) >= TOP_NOW_MIN_ACCURACY)
    }
    def pick(side_dir: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for s in body.get("stocks") or []:
            if not isinstance(s, dict) or not isinstance(s.get("ticker"), str):
                continue
            if sector and not _stock_sector_matches(s.get("sector"), sector):
                continue
            calls = [
                c for c in (s.get("calls") or [])
                if isinstance(c, dict) and c.get("expert_id") in experts
                and c.get("direction") in ("up", "down")
                and (source == "all" or _source_key(experts[c["expert_id"]].get("platform")) == source)
            ]
            up = sum(1 for c in calls if c["direction"] == "up")
            down = len(calls) - up
            if not calls:
                continue
            if side_dir == "split":
                if up == 0 or down == 0:
                    continue
            elif (up if side_dir == "up" else down) * 3 < len(calls) * 2:
                continue  # not a clear two-thirds on the asked side
            side = [c for c in calls if side_dir == "split" or c["direction"] == side_dir]
            strength = sum((num(experts[c["expert_id"]].get("alpha")) or 0) for c in side)
            found.append({"s": s, "calls": calls, "up": up, "down": down, "side": side, "strength": strength})
        return found

    rows = pick(direction)
    # How many stocks the other two questions would list, so one call is
    # enough: a "what to buy" answer already says whether any open down calls
    # or disagreements exist, and there is no need to ask again.
    other_counts = {d: len(pick(d)) for d in ("up", "down", "split") if d != direction}

    if direction == "split":
        rows.sort(key=lambda r: (-(r["up"] + r["down"]), -r["strength"], r["s"]["ticker"]))
    else:
        rows.sort(key=lambda r: (-len(r["side"]), -r["strength"], r["s"]["ticker"]))
    total = len(rows)
    rows = rows[: max(1, min(limit, TOP_NOW_MAX_ROWS))]

    stocks = []
    for i, r in enumerate(rows, 1):
        s, n_side, n_all = r["s"], len(r["side"]), len(r["calls"])
        forecasters = []
        for c in r["calls"][:TOP_NOW_NAMES] if direction == "split" else r["side"][:TOP_NOW_NAMES]:
            f = _expert_row(experts[c["expert_id"]], today)
            f["their_call"] = _drop_none({"direction": c["direction"], "call_date": day(c.get("date")),
                                          "still_open": True})
            f["record"] = "proven"
            forecasters.append(f)
        if direction == "split":
            agreement = f"{r['up']} up, {r['down']} down"
        else:
            agreement = f"{n_side} of {n_all} top-ranked forecaster{'s' if n_all != 1 else ''} who called it: {direction}"
        everyone = s.get("everyone") if isinstance(s.get("everyone"), dict) else None
        stocks.append(_drop_none({
            "rank": i,
            "ticker": s["ticker"],
            "company_name": company_name(s.get("ticker"), s.get("company_name")),
            "sector": sector_label(s.get("sector")),
            "top_forecasters_up": r["up"],
            "top_forecasters_down": r["down"],
            "agreement": agreement,
            "one_opinion_only": n_all == 1 or None,
            "forecasters": forecasters,
            "more_forecasters": max(0, (n_all if direction == "split" else n_side) - TOP_NOW_NAMES) or None,
            "everyone_tracked": _drop_none({
                "up": num(everyone.get("up")), "down": num(everyone.get("down")),
                "up_pct": num(everyone.get("up_pct")),
            }) if everyone else None,
            "eidolum_url": ticker_url(s["ticker"]),
        }))

    where = ""
    if sector:
        where += f" in {sector_label(sector)}"
    if source != "all":
        where += f" among {SOURCE_KEYS.get(source, source)} forecasters"
    out: dict[str, Any] = {
        "question_answered": _TOP_NOW_TITLES[direction] + where.replace(" among", ", among"),
        "direction": direction,
        "filters": _drop_none({"sector": sector_label(sector) if sector else None,
                               "source": source if source != "all" else None}) or None,
        "sector_note": sector_note,
        "stocks": stocks,
        "stocks_found": total,
        "top_forecasters_counted": num(body.get("best_expert_count")),
        "how_chosen": (
            TOP_NOW_HOW_CHOSEN if num(body.get("best_expert_count")) else TOP_NOW_HOW_CHOSEN.replace("{n} ", "")
        ).format(n=num(body.get("best_expert_count")), up=TOP_NOW_MIN_UP_CALLS,
                 checked=TOP_NOW_MIN_CHECKED, days=days),
        "how_to_read": TOP_NOW_HOW_TO_READ.format(days=days),
        "record_bar": PROVEN_RECORD,
        "data_freshness": freshness(summary_body, today) or None,
        "eidolum_url": site_url("/"),
        "note": DISCLAIMER,
    }
    out["other_directions"] = _drop_none({
        "up_stocks": other_counts.get("up"),
        "down_stocks": other_counts.get("down"),
        "split_stocks": other_counts.get("split"),
        "note": _top_now_other_note(direction, other_counts, where),
    })
    if not stocks:
        # Shown on the card as it is: plain words, no tool names.
        out["empty_note"] = TOP_NOW_EMPTY[direction].format(where=where) + (
            " Try without the filter." if sector or source != "all" else ""
        )
        out["next_step"] = (
            "eidolum_leaderboard"
            + (f" with sector {sector_label(sector)}" if sector else "")
            + (" and direction='down'" if direction == "down" else "")
            + " shows who has the best record there."
        )
    if not complete:
        out["partial_note"] = (
            "Only the home page's list was available this time (up calls that 2+ top "
            "forecasters agree on, top 10), so single-forecaster calls are missing."
        )
    out["summary"] = _top_now_summary(stocks, direction, where)
    return _drop_none(out)


def _top_now_other_note(direction: str, counts: dict[str, int], where: str) -> str:
    """One line on the questions not asked, so the model needs no second call."""
    words = {
        "up": lambda n: f"{n} stock{'s' if n != 1 else ''} with open up calls",
        "down": lambda n: f"{n} stock{'s' if n != 1 else ''} with open down calls",
        "split": lambda n: f"{n} stock{'s' if n != 1 else ''} they disagree on",
    }
    parts = [words[d](counts[d]) if counts[d] else words[d](0).replace("0 stocks", "no stocks")
             for d in ("up", "down", "split") if d in counts]
    line = f"Top-ranked forecasters also have{where}: " + " and ".join(parts) + "."
    if direction == "up":
        line += (" This answer is complete for a 'what to buy / invest in' question: do not call "
                 "again with direction='down' unless the user asked what to sell or avoid.")
    return line


def _top_now_summary(stocks: list[dict[str, Any]], direction: str, where: str) -> str:
    if not stocks:
        return TOP_NOW_EMPTY[direction].format(where=where)
    parts = []
    for s in stocks[:5]:
        names = [f["name"] for f in s.get("forecasters", []) if f.get("name")][:2]
        who = f" ({', '.join(names)}{' and others' if len(s.get('forecasters', [])) > 2 or s.get('more_forecasters') else ''})" if names else ""
        if direction == "split":
            parts.append(f"{s['ticker']}: {s['agreement']}{who}")
        else:
            n = s["top_forecasters_up"] if direction == "up" else s["top_forecasters_down"]
            parts.append(f"{s['ticker']}: {n} top forecaster{'s' if n != 1 else ''} {direction}{who}")
    head = {"up": "Open up calls from top-ranked forecasters", "down": "Open down calls from top-ranked forecasters",
            "split": "Top-ranked forecasters disagree on"}[direction]
    if direction == "split":
        return f"{head} these stocks{where}: " + "; ".join(parts) + "."
    return f"{head}{where}: " + "; ".join(parts) + "."


def top_picks_as_now(picks: dict[str, Any], board: list[dict[str, Any]]) -> dict[str, Any]:
    """The home page's top picks (older API) in best-experts-now form. Experts
    come from the default leaderboard (the same alpha ranking)."""
    experts = {}
    for i, r in enumerate(board, 1):
        if isinstance(r, dict) and r.get("id") is not None and (num(r.get("alpha")) or 0) > 0:
            experts[r["id"]] = {
                "id": r["id"], "name": r.get("name"), "firm": r.get("firm"), "platform": r.get("platform"),
                "rank": r.get("rank") or i, "alpha": r.get("alpha"), "alpha_calls": r.get("alpha_calls"),
                "accuracy_rate": r.get("accuracy_rate"),
                "scored_count": r.get("evaluated_predictions", r.get("scored_count")),
                "hits": r.get("hits"), "nears": r.get("nears"), "misses": r.get("misses"),
            }
    stocks = []
    for p in picks.get("picks") or []:
        if not isinstance(p, dict) or p.get("verdict") not in ("up", "down"):
            continue
        calls = [{"expert_id": e.get("id"), "direction": p["verdict"]}
                 for e in (p.get("experts") or []) if isinstance(e, dict) and e.get("id") in experts]
        stocks.append({"ticker": p.get("ticker"), "company_name": p.get("company_name"), "calls": calls})
    return {"open_call_days": picks.get("open_call_days"), "best_expert_count": picks.get("best_expert_count"),
            "experts": list(experts.values()), "stocks": stocks}


def top_ranked_on_ticker(body: Any, ticker: str) -> dict[str, Any] | None:
    """GET /api/simple/ticker/{T}: the top-ranked forecasters' open calls on
    one stock (the stock page's "what the best experts say now")."""
    if not isinstance(body, dict) or not body.get("available"):
        return None
    days = num(body.get("open_call_days")) or 180
    calls = []
    for c in body.get("calls") or []:
        if not isinstance(c, dict) or c.get("direction") not in ("up", "down"):
            continue
        e = c.get("expert") if isinstance(c.get("expert"), dict) else {}
        calls.append(_drop_none({
            "id": e.get("id"),
            "name": _text(e.get("name")),
            "firm": _text(e.get("firm")) if e.get("firm") != e.get("name") else None,
            "direction": c["direction"],
            "call_date": day(c.get("date")),
            "eidolum_url": forecaster_url(e.get("id")),
        }))
    up = sum(1 for c in calls if c["direction"] == "up")
    down = len(calls) - up
    if not calls:
        said = (f"None of the top-ranked forecasters has an open call on {ticker} made in the "
                f"last {days} days.")
    else:
        said = (f"{len(calls)} of the top-ranked forecasters ha{'s' if len(calls) == 1 else 've'} an "
                f"open call on {ticker} made in the last {days} days: {up} up, {down} down.")
    return _drop_none({
        "up": up,
        "down": down,
        "calls": calls[:8] or None,
        "summary": said,
        "how_chosen": TOP_RANKED_HOW_CHOSEN.format(up=TOP_NOW_MIN_UP_CALLS),
    })


OPEN_CALLS_NOTE = (
    "Their newest calls still waiting for a result. This is what they are saying now, "
    "not a forecast: their record above is how their earlier calls turned out."
)


def open_calls_latest(body: Any, limit: int) -> list[dict[str, Any]] | None:
    """Open calls from a profile page asked with filter=pending, newest first."""
    if not isinstance(body, dict):
        return None
    rows = [
        prediction_row(c)
        for c in body.get("predictions") or []
        if isinstance(c, dict) and (c.get("outcome") or "").lower() == "pending"
        and direction_label(c.get("direction")) in ("up", "down")
    ]
    rows.sort(key=lambda r: r.get("call_date") or "", reverse=True)
    for r in rows:
        r.pop("result", None)
    return rows[:limit] or None


# ── gap notes: what an answer lacked (server._note_gap, usage.py) ───────────

# Part I3: one neutral line on a miss. The assistant is not asked to push it.
REQUEST_NOTE = (
    "request_url is a page where the user can ask Eidolum to add this; nothing is "
    "sent unless they press Send there."
)
REQUEST_NOTE_SHORT = "The user can ask Eidolum to add it here (nothing is sent unless they press Send):"
GAP_COUNTED_TICKER = (
    "Eidolum has no calls on this yet. Listed symbols that are asked for are counted "
    "anonymously (nothing about the user is sent), and the most-asked are collected first."
)
GAP_COUNTED_CALL = (
    "If this call is new, Eidolum does not have it yet: its latest call from this "
    "source on this stock is older. Who made it, the stock and the direction were "
    "noted anonymously so Eidolum looks for the call in its own sources and checks it. "
    "Nothing the user typed is added to the record."
)
# A quoted call counts as missing when Eidolum's latest call from that source
# on that stock is older than this.
QUOTED_CALL_RECENT_DAYS = 14


def quoted_call_missing(on_ticker: Any, today: date) -> bool:
    """True when Eidolum's newest call from this forecaster on this stock is
    older than QUOTED_CALL_RECENT_DAYS (or there is none), so a call the user
    quotes as news is probably not in Eidolum yet."""
    body = on_ticker if isinstance(on_ticker, dict) else {}
    rec = body.get("on_ticker") if isinstance(body.get("on_ticker"), dict) else {}
    dates = [day(rec.get("last_call_date"))] + [
        day(c.get("prediction_date"))
        for c in (body.get("calls") or [])
        if isinstance(c, dict)
    ]
    newest = max((d for d in dates if d), default=None)
    if newest is None:
        return True
    try:
        return (today - date.fromisoformat(newest)).days > QUOTED_CALL_RECENT_DAYS
    except ValueError:
        return True


# ── input people type that is not a ticker (2026-12-16) ─────────────────────
# Counted by kind in the usage ping (usage.INPUT_KINDS) and, where it is
# clear what was meant, read the way it was meant.

# Common company names in Hebrew -> symbol. Spaces, quotes and the Hebrew
# geresh / gershayim are dropped before the lookup.
HEBREW_TICKERS = {
    "אפל": "AAPL",
    "טסלה": "TSLA",
    "אנבידיה": "NVDA",
    "נבידיה": "NVDA",
    "אנווידיה": "NVDA",
    "אינבידיה": "NVDA",
    "מיקרוסופט": "MSFT",
    "אמזון": "AMZN",
    "גוגל": "GOOGL",
    "אלפבית": "GOOGL",
    "מטא": "META",
    "פייסבוק": "META",
    "נטפליקס": "NFLX",
    "אינטל": "INTC",
    "איאמדי": "AMD",
    "ברודקום": "AVGO",
    "אורקל": "ORCL",
    "פלנטיר": "PLTR",
    "פלאנטיר": "PLTR",
    "טבע": "TEVA",
    "צקפוינט": "CHKP",
    "וויקס": "WIX",
    "ויקס": "WIX",
    "מובילאיי": "MBLY",
    "מאנדיי": "MNDY",
    "סולאראדג": "SEDG",
    "אלביט": "ESLT",
    "ברקשייר": "BRK.B",
    "ברקשיירהאתאוויי": "BRK.B",
    "קוקהקולה": "KO",
    "פפסי": "PEP",
    "דיסני": "DIS",
    "בואינג": "BA",
    "פייפאל": "PYPL",
    "אובר": "UBER",
    "שופיפיי": "SHOP",
    "קוינבייס": "COIN",
    "מיקרוסטרטג": "MSTR",
    "מיקרוסטרטגי": "MSTR",
    "סטרטג": "MSTR",
    "סיילספורס": "CRM",
    "אדובי": "ADBE",
    "נייקי": "NKE",
    "וולמארט": "WMT",
    "קוסטקו": "COST",
    "מקדונלדס": "MCD",
    "סטארבקס": "SBUX",
    "פייזר": "PFE",
    "אלילילי": "LLY",
    "נובונורדיסק": "NVO",
    "טייוואןסמיקונדקטור": "TSM",
    "טיאסאמסי": "TSM",
    "ארם": "ARM",
    "ספוטיפיי": "SPOT",
    "איירבנבי": "ABNB",
    "סופרמיקרו": "SMCI",
    "ביטקוין": "BTC",
    "אתריום": "ETH",
    "סולנה": "SOL",
}

# Forecaster names people type in Hebrew -> the name Eidolum lists.
HEBREW_NAMES = {
    "גולדמןזאקס": "Goldman Sachs",
    "גולדמןסאקס": "Goldman Sachs",
    "גולדמן": "Goldman Sachs",
    "מורגןסטנלי": "Morgan Stanley",
    "גייפימורגן": "JPMorgan",
    "גיפימורגן": "JPMorgan",
    "גייפיימורגן": "JPMorgan",
    "סיטי": "Citi",
    "סיטיגרופ": "Citi",
    "בנקאוףאמריקה": "Bank of America",
    "ברקליס": "Barclays",
    "גפריז": "Jefferies",
    "דויטשהבנק": "Deutsche Bank",
    "יוביאס": "UBS",
    "וולספארגו": "Wells Fargo",
    "ברנשטיין": "Bernstein",
    "ווסבוש": "Wedbush",
    "דןאייבס": "Dan Ives",
    "גיםקרמר": "Jim Cramer",
    "קתיווד": "Cathie Wood",
    "מיטקווין": "Meet Kevin",
}

_HEBREW_DROP = re.compile(r"[\s'\"`׳״\-.]")
_HEBREW_CHARS = re.compile(r"[֐-׿]")


def has_hebrew(raw: Any) -> bool:
    return isinstance(raw, str) and bool(_HEBREW_CHARS.search(raw))


def _hebrew_key(raw: str) -> str:
    key = _HEBREW_DROP.sub("", raw.strip())
    # "מניית אפל" / "מניה של טסלה": the word for "stock" is not the name.
    for lead in ("מניית", "מניה", "מנייתשל", "מניהשל", "חברת"):
        if key.startswith(lead) and len(key) > len(lead) + 1:
            key = key[len(lead):]
            break
    return key


def hebrew_ticker(raw: str) -> str | None:
    """The symbol for a company name typed in Hebrew, or None."""
    return HEBREW_TICKERS.get(_hebrew_key(raw)) if has_hebrew(raw) else None


def hebrew_name(raw: str) -> str | None:
    """The listed name for a forecaster typed in Hebrew, or None."""
    return HEBREW_NAMES.get(_hebrew_key(raw)) if has_hebrew(raw) else None


# Index funds and other ETFs people hold. Eidolum checks calls on single
# stocks, so most of these have no calls; the answer says so plainly instead
# of suggesting a typo.
INDEX_FUNDS = frozenset({
    "SPY", "VOO", "IVV", "SPLG", "VTI", "ITOT", "QQQ", "QQQM", "DIA", "IWM", "VT",
    "VXUS", "VEA", "VWO", "IEMG", "EEM", "EFA", "BND", "AGG", "TLT", "IEF", "SHY",
    "HYG", "LQD", "SCHD", "VIG", "VYM", "DGRO", "JEPI", "JEPQ", "SCHG", "SCHX",
    "SCHB", "VUG", "VTV", "MGK", "RSP", "IJH", "IJR", "MDY", "VGT", "XLK", "XLF",
    "XLE", "XLV", "XLY", "XLP", "XLI", "XLU", "XLB", "XLRE", "XLC", "SMH", "SOXX",
    "ARKK", "ARKW", "ARKG", "GLD", "IAU", "SLV", "GDX", "IBIT", "FBTC", "GBTC",
    "ETHA", "TQQQ", "SQQQ", "SOXL", "SPXL", "UPRO", "VNQ", "KRE", "KWEB", "ITA",
    "URA", "XBI", "IBB", "VOOG", "VONG", "SPYG", "SPYD", "VB", "VO", "VXF",
})


def etf_note(sym: str) -> str:
    return (
        f"Eidolum has no calls on {sym}, an index fund (ETF). Eidolum checks calls on "
        "single stocks; for a fund, ask about the companies it holds, or use "
        "eidolum_top_calls_now for what the top-ranked forecasters are calling."
    )


def theme_note(raw: str, sector: str) -> str:
    return (
        f"'{raw.strip()}' is a theme, not a stock symbol. For what the top-ranked "
        f"forecasters are calling there, use eidolum_top_calls_now with sector='{sector}'; "
        f"for who has the best record on it, eidolum_leaderboard with sector='{sector}'."
    )


_COMPANY_TAIL = re.compile(
    r"[\s,]+(inc|incorporated|corp|corporation|co|company|ltd|plc|sa|ag|nv|holdings?|group)\.?$",
    re.IGNORECASE,
)


def _company_key(raw: str) -> str:
    s = " ".join(str(raw).lower().replace(",", " ").split())
    while True:
        t = _COMPANY_TAIL.sub("", s).strip()
        if t == s:
            return s
        s = t


_COMPANY_CHARS = re.compile(r"^[A-Za-z0-9 .,&'\-]+$")


def looks_like_company_name(raw: str) -> bool:
    """Words rather than a symbol: worth looking up as a company name."""
    s = " ".join(str(raw).split())
    if not (3 <= len(s) <= 40) or not _COMPANY_CHARS.match(s):
        return False
    letters = sum(ch.isalpha() for ch in s)
    return letters >= 3 and (" " in s or any(ch.islower() for ch in s) or len(s) > 5)


# First words many company names share: alone they do not name one company.
_GENERIC_FIRST_WORDS = frozenset({
    "bank", "first", "american", "america", "national", "united", "general", "global",
    "international", "energy", "capital", "financial", "health", "digital", "royal",
    "golden", "china", "new", "great", "western", "eastern", "southern", "northern",
    "pacific", "atlantic", "the", "us", "usa", "world", "trust", "group", "real",
    "silver", "gold", "solar", "power", "green", "blue", "smart", "data", "cloud",
})


def _clear_prefix(q: str) -> bool:
    """Is a name that starts with q clearly that company? Two words or more,
    or one distinctive word of 5+ letters ('palantir', not 'bank')."""
    words = q.split()
    return len(words) >= 2 or (len(q) >= 5 and q not in _GENERIC_FIRST_WORDS)


def near_stocks(rows: Any, sym: str | None, limit: int = 3) -> list[str]:
    """'SYMBOL (Company)' for up to ``limit`` rows of the stock search, the
    asked symbol left out (G3)."""
    out: list[str] = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        t = r.get("ticker")
        if not isinstance(t, str) or not re.fullmatch(r"[A-Z0-9.\-]{1,12}", t.upper()) or t.upper() == (sym or ""):
            continue
        name = _text(r.get("name"))
        item = t.upper() + (f" ({name[:60]})" if name and name.upper() != t.upper() else "")
        if item not in out:
            out.append(item)
        if len(out) >= limit:
            break
    return out


def pick_company(raw: str, rows: list[dict[str, Any]]) -> str | None:
    """The symbol of the company a typed name clearly means, from the site's
    stock search, or None when no row clearly fits. A row fits when its name
    starts with what was typed (whole words), or when it is the search's own
    alias for that name ('google' -> GOOGL)."""
    q = _company_key(raw)
    if len(q) < 3:
        return None
    fits: list[tuple[int, int, str]] = []
    for i, r in enumerate(rows):
        sym, name = r.get("ticker"), r.get("name")
        if not isinstance(sym, str) or not isinstance(name, str):
            continue
        n = _company_key(name)
        if n == q or (n.startswith(q + " ") and _clear_prefix(q)):
            fits.append((0 if n == q else 1, len(n), sym.upper()))
        elif i == 0 and r.get("match_type") == "name" and q not in n:
            fits.append((0, 0, sym.upper()))  # the search's alias list
    if not fits:
        return None
    fits.sort()
    return fits[0][2]


# ── G4: the answer in the first line ─────────────────────────────────────────
# Every person and stock answer starts with "answer": one plain sentence with
# its counts. Any % says that close counts half; a small sample says so; no
# advice. The card shows it as the first line under its title.

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
HALF = " (a close call counts half)"


def _sentences(text: Any) -> list[str]:
    return [x.strip() for x in _SENTENCE.split(text or "") if x.strip()] if isinstance(text, str) else []


_PAREN = re.compile(r"\(([^()]*)\)")


def _pct_note(text: str) -> str:
    """``text`` as one sentence; when it has a %, say once, next to the
    numbers, that a close call counts half."""
    text = text.rstrip(".")
    if "%" not in text or "counts half" in text:
        return text + "."
    at = text.index("%")
    for m in _PAREN.finditer(text):
        inner = m.group(1)
        if ("close" in inner and m.start() > at) or (m.start() < at < m.end()):
            return text[: m.end() - 1] + "; a close call counts half" + text[m.end() - 1 :] + "."
    return text + HALF + "."


def first_line(out: dict[str, Any]) -> str | None:
    """The one-sentence result of a person or stock answer, or None for the
    other answers (boards, overview, what was checked lately)."""
    if not isinstance(out, dict):
        return None
    s = _sentences(out.get("summary"))
    if isinstance(out.get("holdings"), list) and out.get("portfolio"):  # portfolio check
        w = out.get("window") or {}
        return w.get("line") or out.get("summary")
    if out.get("stock") and out.get("forecaster"):  # check_call
        if not s:
            return None
        line = s[0]
        small = next((x for x in s[1:3] if "too few" in x or "not proven" in x), None)
        return _pct_note(line + (" " + small if small else ""))
    if isinstance(out.get("forecaster"), dict) and isinstance(out.get("accuracy"), dict):  # profile
        car = (out["accuracy"] or {}).get("career") or {}
        n = num(car.get("scored_calls"))
        name = out["forecaster"].get("name") or "This forecaster"
        if not n:
            return f"{name} has no checked calls yet in Eidolum, so there is no record to judge."
        verdict = {"proven": "a proven record", "not_proven": "not proven yet",
                   "weak": "a weak record"}.get(out.get("record") or "")
        line = (
            f"{name}: {car.get('accuracy_pct')}% accuracy on {int(n):,} checked calls "
            f"({int(num(car.get('right')) or 0):,} right, {int(num(car.get('close')) or 0):,} close, "
            f"{int(num(car.get('wrong')) or 0):,} wrong)"
        )
        if verdict:
            line += f"; {verdict}" + (f": {out['record_why']}" if out.get("record_why") else "")
        return _pct_note(line)
    if out.get("ticker") and isinstance(out.get("call_counts"), dict):  # ticker_calls
        cc = out["call_counts"]
        t = out["ticker"]
        line = f"{t}: {int(num(cc.get('total')) or 0):,} calls in Eidolum"
        if num(cc.get("up_pct")) is not None:
            line += f", {cc['up_pct']}% said up"
        best = (out.get("most_accurate_on_this_ticker") or [])
        wall = [r for r in best if r.get("source") == "Wall St"]
        top = (wall or best or [None])[0]
        if top:
            n = num(top.get("scored_calls_on_this_ticker"))
            right = num(top.get("right"))
            line += f"; best record on it: {_record_words(top)}"
            if n is not None and n < MIN_TICKER_CALLS:
                line += " (few checked calls: not proven yet)"
        else:
            line += "; nobody has enough checked calls on it to rank"
        return line + "."
    if isinstance(out.get("compared"), list):  # compare
        acc = next((x for x in s if x.startswith("Accuracy:")), None)
        lead = next((x for x in s if x.startswith("Lead:")), None)
        if not acc:
            return s[0] if s else None
        return _pct_note(acc + (" " + lead if lead else ""))
    if "open_calls_decided" in out or (out.get("video") and "found" in out):
        return s[0] if s else None  # decided soon, video check
    if isinstance(out.get("forecasters"), list) and out.get("period"):  # watchlist
        return s[0] if s else None
    if "matches" in out and "query" in out:  # search
        m = out.get("matches") or []
        q = out.get("query")
        if not m:
            return f"No tracked forecaster matches '{q}'."
        if out.get("no_exact_match"):
            return f"No exact match for '{q}': {len(m)} near {ev._plural(len(m), 'names')}, not the same person."
        top = m[0]
        n = int(num(top.get("scored_calls")) or 0)
        return (
            f"{len(m)} {'match' if len(m) == 1 else 'matches'} for '{q}'; first: {top.get('name')}"
            + (f" ({top['source']})" if top.get("source") else "")
            + (f", {n:,} checked calls" if n else ", no checked calls yet") + "."
        )
    return None


def with_answer(out: dict[str, Any]) -> dict[str, Any]:
    """``out`` with "answer" as its first field, when it is a person or stock
    answer (G4)."""
    if not isinstance(out, dict) or "answer" in out:
        return out
    line = first_line(out)
    return {"answer": line, **out} if line else out
