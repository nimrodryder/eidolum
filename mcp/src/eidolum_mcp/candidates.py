"""Eidolum's own list of well-known channels it does not track yet (Part I2).

Why: when someone asks about a well-known finance YouTuber or X account that
Eidolum has no record for, the plug-in can say so plainly and count the ask,
without sending or keeping the name that was typed. The match happens here,
in the plug-in, and only on an exact alias after normalising (case, spaces,
punctuation, a leading @). The ping then carries only our id ("c12"), which
the API checks against its own copy of the ids
(backend/data/mcp_candidate_ids.json). A name that matches no entry is
counted only as "not found", as before.

The list is written by Eidolum from public rankings of finance creators
(source and the day it was read on each entry). Public channels and public
figures only. It is not a board and shows no record. Some names on it make
no stock calls; they are kept as a measure of what people ask about, so the
answer never promises to add anyone. Ids are stable: a name taken off the
list retires its id (RETIRED_IDS), which is never given to another name.
"""

from __future__ import annotations

import unicodedata
from typing import NamedTuple


class Candidate(NamedTuple):
    id: str
    name: str
    aliases: tuple[str, ...]
    platform: str  # "youtube" | "x"
    source: str  # where the name came from
    source_read: str  # the day that list was read (YYYY-MM-DD)


# Ids taken off the list. An id is never reused, so a count kept under it
# always means the same name. Red team IR4 (2026-12-20): these names are not
# clearly the channel first ("Steve Miller" is first a musician and a White
# House aide; the others are common phrases).
RETIRED_IDS: frozenset[str] = frozenset({"c21", "c27", "c29", "c30"})

CANDIDATES: tuple[Candidate, ...] = (
    Candidate('c1', 'Mark Tilbury', ('Mark Tilbury',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c2', 'Erika Kullberg', ('Erika Kullberg',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c3', 'Nischa', ('Nischa',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c4', 'Humphrey Yang', ('Humphrey Yang',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c5', "Nate O'Brien", ("Nate O'Brien",), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c6', 'Casper Capital', ('Casper Capital',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c7', 'Investing Simplified - Professor G', ('Investing Simplified - Professor G', 'Investing Simplified'), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c8', 'Savvy Finance', ('Savvy Finance',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c9', 'The Finance Storyteller', ('The Finance Storyteller',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c10', 'Nick Invests', ('Nick Invests',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c11', 'Finance with Alex & Allen', ('Finance with Alex & Allen',), 'youtube', 'vloggingpro.com, "best finance YouTubers 2026"', '2026-12-20'),
    Candidate('c12', 'Pushkar Raj Thakur', ('Pushkar Raj Thakur',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c13', 'Asset Yogi', ('Asset Yogi',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c14', 'Ross Cameron - Warrior Trading', ('Ross Cameron - Warrior Trading', 'Ross Cameron', 'Warrior Trading'), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c15', 'Sunil Minglani', ('Sunil Minglani',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c16', 'Ricky Gutierrez', ('Ricky Gutierrez',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c17', 'Patrick Wieland', ('Patrick Wieland',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c18', 'Rakesh Bansal', ('Rakesh Bansal',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c19', 'Trading Chanakya', ('Trading Chanakya',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c20', 'Timothy Sykes', ('Timothy Sykes',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c22', 'Akash Prasad', ('Akash Prasad',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c23', 'Pankaj Jain', ('Pankaj Jain',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c24', 'Sasha the Options Coach', ('Sasha the Options Coach',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c25', 'Brian Shannon', ('Brian Shannon',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c26', 'Balraj Trading Tech', ('Balraj Trading Tech',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c28', 'D K SINHA', ('D K SINHA',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c31', 'Charting Wealth', ('Charting Wealth',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c32', 'Denis Stelmak', ('Denis Stelmak',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c33', 'Anne-Marie Baiynd', ('Anne-Marie Baiynd',), 'youtube', 'videos.feedspot.com, "stock market YouTube channels"', '2026-12-20'),
    Candidate('c34', 'Aswath Damodaran', ('Aswath Damodaran',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c35', 'Claudia Sahm', ('Claudia Sahm',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c36', 'Lyn Alden', ('Lyn Alden',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c37', 'Mohamed El-Erian', ('Mohamed El-Erian',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c38', 'Morgan Housel', ('Morgan Housel',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c39', 'Meb Faber', ('Meb Faber',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c40', 'Nouriel Roubini', ('Nouriel Roubini',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c41', 'Liz Ann Sonders', ('Liz Ann Sonders',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c42', 'Kyla Scanlon', ('Kyla Scanlon',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c43', 'The Secret CFO', ('The Secret CFO',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c44', 'Barry Ritholtz', ('Barry Ritholtz',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c45', 'Joe Weisenthal', ('Joe Weisenthal',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c46', 'Tracy Alloway', ('Tracy Alloway',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c47', 'Cullen Roche', ('Cullen Roche',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c48', 'OnlyCFO', ('OnlyCFO',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c49', 'Jim Bianco', ('Jim Bianco',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c50', 'Michael Batnick', ('Michael Batnick',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c51', 'Ben Carlson', ('Ben Carlson',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c52', 'Jason Zweig', ('Jason Zweig',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c53', 'Justin Wolfers', ('Justin Wolfers',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c54', 'Brian Feroldi', ('Brian Feroldi',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c55', 'Jared Dillian', ('Jared Dillian',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c56', 'Matt Turck', ('Matt Turck',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c57', 'Dave Kellogg', ('Dave Kellogg',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c58', 'Ian Shepherdson', ('Ian Shepherdson',), 'x', 'thecfoclub.com, "top finance Twitter accounts 2026"', '2026-12-20'),
    Candidate('c59', 'Paul Kedrosky', ('Paul Kedrosky',), 'x', 'wallstreetmojo.com, finance Twitter profiles', '2026-12-20'),
    Candidate('c60', 'David Schawel', ('David Schawel',), 'x', 'wallstreetmojo.com, finance Twitter profiles', '2026-12-20'),
    Candidate('c61', 'Dheeraj Vaidya', ('Dheeraj Vaidya',), 'x', 'wallstreetmojo.com, finance Twitter profiles', '2026-12-20'),
)


def normalise(text: str) -> str:
    """Case-folded letters and digits only; a leading @ and all spaces and
    punctuation are dropped ("Nate O'Brien" and "@nateobrien" are equal)."""
    if not isinstance(text, str):
        return ""
    folded = unicodedata.normalize("NFKC", text).strip().lstrip("@").casefold()
    return "".join(ch for ch in folded if ch.isalnum())


_BY_ALIAS: dict[str, Candidate] = {}
for _c in CANDIDATES:
    for _a in (_c.name, *_c.aliases):
        _key = normalise(_a)
        if _key and _key not in _BY_ALIAS:
            _BY_ALIAS[_key] = _c


def match(typed: str) -> Candidate | None:
    """The candidate whose name or alias equals what was typed after
    normalising; None otherwise (no fuzzy or partial match)."""
    key = normalise(typed)
    return _BY_ALIAS.get(key) if len(key) >= 3 else None


def ids() -> frozenset[str]:
    return frozenset(c.id for c in CANDIDATES)


PLATFORM_LABEL = {"youtube": "YouTube", "x": "X"}


def not_tracked_note(c: Candidate) -> str:
    """Says only what is true: Eidolum has no record for this name and counts
    how often such names are asked for. No promise to add it (the person may
    mean someone else by that name, and some on the list make no stock
    calls), and the platform is always named."""
    return (
        f"{c.name} ({PLATFORM_LABEL[c.platform]}) is not in Eidolum yet. Eidolum counts how "
        "often well-known names are asked for, to decide what to add."
    )
