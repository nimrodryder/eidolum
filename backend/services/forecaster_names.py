"""Recognise when two analyst names are the same person.

Rating feeds spell one analyst several ways over the years: "Ken Goldman"
and "Kenneth Goldman", "Mike Mayo" and "Michael Mayo", "John A. Smith" and
"John Smith". Name lookups in jobs/news_scraper.find_forecaster matched the
exact string only, so each spelling became its own forecaster with its own
(split) track record.

``person_key`` reduces a name to "<formal first name> <last name>":
accents, punctuation, case, suffixes (Jr., CFA, PhD) and middle names are
dropped and common nicknames map to the formal name. Two names with the same
key are treated as one person. A bare first initial ("K. Goldman") never
matches: too many people share an initial and a surname.

Firm names ("Goldman Sachs", "Loop Capital") get no key, so firms are never
folded together by this rule.
"""
from __future__ import annotations

import re
import unicodedata

_NICKNAMES = {
    "kenneth": "ken kenny", "michael": "mike mick mikey", "william": "bill will billy willy",
    "robert": "rob bob bobby robbie", "james": "jim jimmy jamie", "thomas": "tom tommy",
    "david": "dave davey", "christopher": "chris", "matthew": "matt", "joseph": "joe joey",
    "daniel": "dan danny", "steven": "steve stephen", "andrew": "andy drew",
    "anthony": "tony", "nicholas": "nick nicolas", "alexander": "alex",
    "benjamin": "ben benji", "samuel": "sam sammy", "joshua": "josh", "jeffrey": "jeff jeffery",
    "gregory": "greg", "patrick": "pat", "timothy": "tim timmy", "richard": "rick ric rich ricky dick",
    "edward": "ed eddie", "frederick": "fred freddie", "jonathan": "jon", "katherine": "kate katie kathy",
    "elizabeth": "liz beth betsy lizzie", "jennifer": "jen jenny", "zachary": "zach zack",
    "nathaniel": "nate", "charles": "charlie chuck", "lawrence": "larry", "douglas": "doug",
    "raymond": "ray", "ronald": "ron ronnie", "donald": "don donnie", "gerald": "gerry",
    "philip": "phil phillip", "peter": "pete", "jacob": "jake", "vincent": "vince",
    "walter": "walt", "victor": "vic", "stuart": "stu", "theodore": "ted teddy theo",
    "susan": "sue susie", "deborah": "deb debbie debra", "rebecca": "becky",
    "margaret": "maggie peggy meg", "patricia": "patty trish tricia", "jessica": "jess jessie",
    "abraham": "abe", "mitchell": "mitch", "maxwell": "max", "terrence": "terry terence",
    "bradley": "brad", "harold": "hal", "henry": "hank", "louis": "lou", "eugene": "gene",
    "leonard": "len lenny", "jeremy": "jem", "kimberly": "kim", "pamela": "pam",
    "cynthia": "cindy", "jacqueline": "jackie", "christine": "chris chrissy", "victoria": "vicky tori",
    "alexandra": "alex alexa", "stephanie": "steph", "samantha": "sam", "nathan": "nate",
}
NICKNAMES: dict[str, str] = {}
for _formal, _alts in _NICKNAMES.items():
    NICKNAMES[_formal] = _formal
    for _a in _alts.split():
        # First mapping wins, so an ambiguous short form (chris, alex, sam,
        # nate) keeps one formal name; both spellings still meet on it.
        NICKNAMES.setdefault(_a, _formal)

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "cfa", "phd", "md", "cpa", "mba", "esq"}

# Words that mean the name is a firm, fund or desk, not a person.
_FIRM_WORDS = {
    "capital", "securities", "research", "group", "partners", "bank", "markets",
    "financial", "advisors", "advisers", "management", "investments", "investment",
    "llc", "inc", "ltd", "plc", "co", "corp", "company", "associates", "global",
    "sachs", "stanley", "chase", "fargo", "america", "suisse", "brothers", "fund",
    "asset", "equity", "equities", "wealth", "trust", "holdings", "the", "and",
    "street", "invest", "strategies", "analytics", "insights", "report", "news",
}


def name_tokens(name: str | None) -> list[str]:
    """Lower-case ASCII word tokens of a name, without suffixes or
    bracketed notes."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = s.replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z&\s\-.]", " ", s)
    toks = [t for t in re.split(r"[\s\-.]+", s) if t]
    return [t for t in toks if t not in _SUFFIXES]


def person_key(name: str | None) -> str | None:
    """"<formal first> <last>" for a person's name, or None when the name
    is not clearly a person (one word, a firm word, '&', or an initial as
    the first name)."""
    raw = (name or "").strip()
    if not raw or "&" in raw or "/" in raw:
        return None
    toks = name_tokens(raw)
    if len(toks) < 2 or len(toks) > 5:
        return None
    if any(t in _FIRM_WORDS for t in toks):
        return None
    first, last = toks[0], toks[-1]
    if len(first) < 2 or len(last) < 2:
        return None
    return f"{NICKNAMES.get(first, first)} {last}"


def last_name(name: str | None) -> str | None:
    toks = name_tokens(name)
    return toks[-1] if len(toks) >= 2 else None


def find_same_person(db, name: str, platforms=("institutional", "article")):
    """Return the one existing forecaster that is the same person as
    ``name`` under a different spelling, or None.

    Only forecasters on the given platforms are considered (analyst feeds;
    never insiders, YouTubers or X accounts). If two or more different
    forecasters share the key, nothing is returned: that is a real clash
    a human should look at, not something to guess.
    """
    key = person_key(name)
    if not key:
        return None
    last = key.split(" ", 1)[1]
    from sqlalchemy import text as sql_text
    rows = db.execute(sql_text(
        "SELECT id, name FROM forecasters "
        "WHERE platform = ANY(:pl) AND LOWER(name) LIKE :pat"
    ), {"pl": list(platforms), "pat": f"%{last}%"}).fetchall()
    hits = [r[0] for r in rows if person_key(r[1]) == key]
    if len(hits) != 1:
        return None
    from models import Forecaster
    return db.get(Forecaster, hits[0])
