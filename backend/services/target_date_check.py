"""Does a YouTube / X call keep the target and the end date its own words give? (2026-12-27) READ-ONLY.

Why: the 27 Dec hand measure of 100 shown YouTube and 100 shown X calls
(/mnt/project-files/data-error-check/REPORT.md, one reader) found the stored
target missing or wrong in 19 YouTube / 11 X rows and the scored end more than
14 days from the time the speaker gave in 16 / 15. Typical rows:

  * "I think is going to be $10 by the end of this year" stored with no target;
  * "$ASTS is a $200 stock by EOY" scored at the 90-day default;
  * "bounce till qO (78.2k)" stored as a 78.2 target on bitcoin;
  * "$400 per share in early to mid 2025" scored on 30 Dec 2025.

services/row_text_check already flags a stored target that is not in the
words (target_missing) or is there only with the decimal point moved
(target_scale). This module adds the other side and the date:

  target_unstored        no stored target, but the words give a price the
                         stock will reach ("$10 by the end of this year",
                         "a $200 stock", "70k" on a coin, "six figure").
  target_unstored_change no stored target, the words give the move as a
                         percent or a multiple ("33% upside until EOY",
                         "double up over the next 24 months"). His point B
                         (percent target) is not ruled: counted apart.
  target_is_trigger      the stored target (or, with none stored, the only
                         price said) is a buy or trigger level ("buy at 260",
                         "WAIT for acceptance above $236", "once it clears
                         $103"). His point A is not ruled: counted apart.
  window_mismatch        the words name a time (a year, "end of year", "EOY",
                         a month, a quarter, "next week", "3 to 6 months",
                         "next year", "summer of 2025") and the scored end is
                         more than WINDOW_TOL_DAYS from every reading of it.
  window_edge            off by exactly WINDOW_TOL_DAYS + 1 (15 days): his
                         point C is not ruled, counted apart.

Every flag is a row for a person to read, never something to change
automatically: a percent may be the speaker's own gain, a year may be a
revenue year, a long post may name several times.
"""
from __future__ import annotations

import calendar
import html
import re
from datetime import date, datetime, timedelta

WINDOW_TOL_DAYS = 14          # the measure's rule: >14 days from the time said is wrong
X_WINDOW_V2 = False           # v2 FAILED its fresh-row test 2026-12-27 (catch 8/24); kept for later, off. Any change needs a new fresh draw.
PRICE_LO, PRICE_HI = 0.1, 20.0  # a said price counts as a level for the stock only within these multiples of the entry

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS.pop("may", None)       # "may" is mostly the verb; "May" is matched in capitals below
_MONTH_RE = "|".join(sorted((m for m in MONTHS if len(m) > 3 or m in ("jan", "feb", "mar", "apr", "jun", "jul",
                                                                          "aug", "sep", "oct", "nov", "dec")),
                            key=len, reverse=True))

_WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
             "ten": 10, "eleven": 11, "twelve": 12, "eighteen": 18, "twenty": 20, "twenty-four": 24, "a": 1, "an": 1,
             "a couple of": 2, "a couple": 2, "couple of": 2, "couple": 2, "few": 3, "a few": 3}
_NUMW = r"(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|eighteen|twenty-four|twenty|a couple of|a couple|couple of|a few|few|an|a)"
_UNIT_DAYS = {"day": 1, "week": 7, "month": 30.44, "quarter": 91.3, "year": 365.25}

# A year written next to a money/accounting word is a calculation year, not a deadline (his 12:52 ruling C19).
_CALC_AFTER = re.compile(r"^\s*(?:'s\s+)?(?:revenue|revenues|sales|earnings|eps|ebitda|estimates?|guidance|fiscal|"
                         r"free cash flow|fcf|profit|numbers|results|forecasts?|dividend)", re.I)


def _norm(text: str | None) -> str:
    t = html.unescape(text or "").replace("\u2019", "'").replace("\u2013", "-").replace("\u2014", "-")
    return t.replace("\u2011", "-")


def _num(s: str) -> float | None:
    s = s.strip().lower()
    if s in _WORD_NUM:
        return float(_WORD_NUM[s])
    try:
        return float(s)
    except ValueError:
        return None


def _end_of_month(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def _as_date(v) -> date | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.fromisoformat(str(v)[:19]).date()
    except ValueError:
        try:
            return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None


# ── stated time ───────────────────────────────────────────────────────────────

def stated_windows(text: str | None, call_date) -> list[tuple[date, date, str]]:
    """Every time the words give, as (earliest end, latest end, matched words).
    A range said ("3 to 6 months", "this year or next") gives both ends; one
    point gives the same date twice. Past years and calculation years are
    skipped. Empty list = no time said (the 90-day default is then not judged
    here; the definition puts such calls on the no-date line)."""
    c = _as_date(call_date)
    if not text or not c:
        return []
    t = _norm(text)
    low = t.lower()
    out: list[tuple[date, date, str]] = []
    used: list[tuple[int, int]] = []

    def add(m, lo, hi):
        if lo is None or hi is None:
            return
        if hi < lo:
            lo, hi = hi, lo
        if hi <= c:                                  # a time already past at the call is not a deadline
            return
        used.append(m.span())
        out.append((lo, hi, m.group(0).strip()))

    def free(m):
        a, b = m.span()
        return not any(a < y and x < b for x, y in used)

    y0 = c.year
    eoy = lambda y: date(y, 12, 31)

    for m in re.finditer(r"\b(?:a year out|one[- ]year(?: target| price target| view| horizon)|12[- ]month(?: price)? target|"
                         r"twelve[- ]month(?: price)? target|(?:over|for|in|within) the next year|the next twelve months|"
                         r"this next year|over this next year|in a year|a year from now|next one year|the next 12 months)\b", low):
        add(m, c + timedelta(days=365), c + timedelta(days=365))

    # "this year or next", "this year or next year", "either this year or next year"
    for m in re.finditer(r"\bthis year or (?:the )?next(?: year)?\b|\bend of (?:the|this) year or (?:early |into )?next year\b",
                         low):
        if "into" in m.group(0) or "early" in m.group(0):
            add(m, eoy(y0), eoy(y0 + 1))
        else:                                        # "this year or next": the later one is the deadline
            add(m, eoy(y0 + 1), eoy(y0 + 1))
    # "into next year" after an end-of-year phrase is handled above; a bare one is open-ended
    # "end of next year", "by next year", "next year"
    for m in re.finditer(r"\b(?:by |in |during |through |sometime in |sometime |for |into )?(?:the )?(?:end of |beginning of |start of |early |late |mid[- ]?)?next year\b",
                         low):
        if not free(m):
            continue
        w = m.group(0)
        if "beginning of" in w or "start of" in w or "early" in w:
            add(m, date(y0 + 1, 1, 1), date(y0 + 1, 3, 31))
        elif "mid" in w:
            add(m, date(y0 + 1, 6, 30), date(y0 + 1, 6, 30))
        else:
            add(m, eoy(y0 + 1), eoy(y0 + 1))
    # "end of (this|the) year", "by year end", "year-end", "EOY", "by the end of the year", "this year"
    for m in re.finditer(r"\b(?:by |until |till |before |into )?(?:the )?(?:end of (?:this|the) year|end of year|year[- ]end|eoy|"
                         r"rest of (?:the|this) year|this year)\b", low):
        if not free(m):
            continue
        add(m, eoy(y0), eoy(y0))
    # quarters: "Q2 of 2025", "Q3 2026", "in Q4", "second quarter of 2025"
    for m in re.finditer(r"\b(?:q([1-4])|(first|second|third|fourth) quarter)(?:\s+(?:of\s+)?(?:'|20)?(\d{2}))?\b", low):
        if not free(m):
            continue
        q = int(m.group(1)) if m.group(1) else ("first", "second", "third", "fourth").index(m.group(2)) + 1
        y = 2000 + int(m.group(3)) if m.group(3) else (y0 if _end_of_month(y0, q * 3) >= c else y0 + 1)
        add(m, _end_of_month(y, q * 3), _end_of_month(y, q * 3))
    # seasons / parts of a year: "summer of 2025", "early to mid 2025", "mid 2025", "late 2026", "early 2027"
    for m in re.finditer(r"\b(early|mid|late|end)(?:[- ]?(?:to|or)[- ]?(early|mid|late|end))?[- ]?(?:of\s+)?(20\d{2})\b", low):
        if not free(m):
            continue
        y = int(m.group(3))
        part_end = {"early": date(y, 3, 31), "mid": date(y, 6, 30), "late": eoy(y), "end": eoy(y)}
        a = part_end[m.group(1)]
        b = part_end[m.group(2)] if m.group(2) else a
        add(m, a, b)
    for m in re.finditer(r"\b(spring|summer|fall|autumn|winter)(?:\s+of)?\s+(20\d{2})\b", low):
        if not free(m):
            continue
        y = int(m.group(2))
        lo, hi = {"spring": (date(y, 3, 1), date(y, 6, 20)), "summer": (date(y, 6, 1), date(y, 9, 22)),
                  "fall": (date(y, 9, 1), date(y, 12, 21)), "autumn": (date(y, 9, 1), date(y, 12, 21)),
                  "winter": (date(y, 12, 1), date(y + 1, 3, 20))}[m.group(1)]
        add(m, lo, hi)
    # year ranges "2027-2028", "2027 to 2028"
    for m in re.finditer(r"\b(20\d{2})\s*(?:-|to)\s*(20\d{2})\b", low):
        if not free(m):
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a < b <= a + 5:
            add(m, eoy(a), eoy(b))
    # a bare year: "in 2026", "by end of 2022", "for 2022 and beyond", "into 2024", "2025"
    for m in re.finditer(r"\b(?:by (?:the )?end of |end of |in |by |for |into |during |through )?(20\d{2})\b(?!\s*(?:-|to)\s*20\d{2})",
                         low):
        if not free(m):
            continue
        y = int(m.group(1))
        if y < y0 or y > y0 + 10 or _CALC_AFTER.match(low[m.end():]):
            continue
        add(m, eoy(y), eoy(y))
    # named month: "by March", "in June", "by mid June", "end of January", "June and July"
    mon_pat = r"\b(?:by |in |until |till |before |into |for |end of |by the end of |by mid[- ]?|mid[- ]?|early |late )?(" + _MONTH_RE + r")\b(?:\s+(?:and|or|to)\s+(" + _MONTH_RE + r")\b)?(?:\s+(\d{1,2})(?:st|nd|rd|th)?)?(?:,?\s+(20\d{2}))?"
    for m in re.finditer(mon_pat, t, flags=re.I):
        if not free(m):
            continue
        word = m.group(1).lower()
        if word not in MONTHS:
            continue
        if word in ("mar", "jan", "jun", "jul", "aug", "sep", "oct", "nov", "dec", "feb", "apr") and m.group(1)[0].islower():
            continue                                     # "mar" etc. only as Mar / MAR
        mo = MONTHS[m.group(2).lower()] if m.group(2) and m.group(2).lower() in MONTHS else MONTHS[word]
        if m.group(4):
            y = int(m.group(4))
        else:
            y = y0 if _end_of_month(y0, mo) >= c else y0 + 1
        if m.group(3):
            try:
                d = date(y, mo, int(m.group(3)))
            except ValueError:
                continue
            add(m, d, d)
            continue
        lead = m.group(0).lower()
        if "mid" in lead:
            d = date(y, mo, 15)
            add(m, d, d)
        elif "early" in lead:
            add(m, date(y, mo, 1), date(y, mo, 10))
        else:
            add(m, _end_of_month(y, mo) - timedelta(days=0), _end_of_month(y, mo))
    # "May" only in capitals (the month); "by May", "in May 2026"
    for m in re.finditer(r"\b(?:by|in|until|end of|mid)\s+May\b(?:\s+(20\d{2}))?", t):
        if not free(m):
            continue
        y = int(m.group(1)) if m.group(1) else (y0 if date(y0, 5, 31) >= c else y0 + 1)
        add(m, date(y, 5, 15) if "mid" in m.group(0) else date(y, 5, 31), date(y, 5, 31))
    # spans: "next 3 to 6 months", "in 6 to 12 months", "over the next two years", "a year out", "12-month", "one-year"
    span = re.compile(r"\b(?:in |within |over |for |during |the )?(?:the )?(?:next |coming |following )?" + _NUMW +
                      r"(?:\s*(?:-|to|or)\s*" + _NUMW + r")? ?(day|week|month|quarter|year)s?\b(?!\s+ago)", re.I)
    for m in span.finditer(low):
        if not free(m):
            continue
        pre = low[max(0, m.start() - 12):m.start()]
        if re.search(r"(?:past|last|since|over the past|for the past)\s*$", pre) or "ago" in low[m.end():m.end() + 5]:
            continue
        a = _num(m.group(1))
        b = _num(m.group(2)) if m.group(2) else a
        if a is None or b is None:
            continue
        whole = m.group(0)
        # "6 to 12 months" needs a time cue or "next"; a lone "3 years" in a backstory is often past
        if not re.search(r"next|coming|following|within|in |over|out|from now", whole + low[m.end():m.end() + 10]):
            if not re.search(r"\b(?:in|within|over|next|for)\s*$", pre):
                continue
        u = _UNIT_DAYS[m.group(3)]
        add(m, c + timedelta(days=round(a * u)), c + timedelta(days=round(b * u)))
    for m in re.finditer(r"\b(?:next|this coming|the coming) week(?:\s+or two)?\b|\bthis week\b|\bweek or two\b", low):
        if not free(m):
            continue
        w = m.group(0)
        if "or two" in w:
            add(m, c + timedelta(days=7), c + timedelta(days=14))
        elif w.startswith("this week"):
            add(m, c + timedelta(days=1), c + timedelta(days=7))
        else:
            add(m, c + timedelta(days=7), c + timedelta(days=14))
    for m in re.finditer(r"\bnext (?:quarter|month)\b", low):
        if not free(m):
            continue
        add(m, c + timedelta(days=30 if "month" in m.group(0) else 91), c + timedelta(days=60 if "month" in m.group(0) else 120))
    return out


# ── X posts (version 2, 12-27) ──────────────────────────────────────────────
# Version 1 failed on X (1 of 4 caught, 4 of 46 false alarms): it missed option
# expiry dates and read event dates and past remarks in long posts as deadlines.
_OPT_DATE_FIRST = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/\d{2,4})?\s+\$?\d+(?:\.\d+)?\s*(?:c|p|calls?|puts?)\b", re.I)
_OPT_STRIKE_FIRST = re.compile(r"\b\$?\d+(?:\.\d+)?\s*(?:c|p|calls?|puts?)\s+(?:for|exp(?:iring|iry|\.)?|expiration)?\s*"
                               r"(\d{1,2})/(\d{1,2})\b", re.I)
_OPT_FRIDAY = re.compile(r"\b(?:fri(?:day)?|this week'?s?|weekly)\s+(?:expiration|expiry|exp)\b|\b0dte\b", re.I)
_EVENT = re.compile(r"\b(?:earnings|reports?|reporting|er\b|fomc|cpi|ppi|jobs report|meeting|conference|"
                    r"needs? to show|print|guidance|ipo|launch(?:es)?|deployment)\b", re.I)
_FORECAST_CUE = re.compile(r"\b(?:will|won'?t|expect\w*|anticipat\w*|target\w*|tp\d?|pt|by|see you|going to|gonna|"
                           r"to hit|hit|should|could|until|till|within|next|over the|in the|eoy|year[- ]end|end of|"
                           r"timeline|before|deadline|horizon|is a \$)\b|🎯", re.I)
_TIME_LINE = re.compile(r"^\W*(?:timeline|time ?frame|eta|horizon|deadline)\b", re.I)   # "Timeline: 2027-2028"
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+|\s{2,}")


def _next_md(c: date, mo: int, d: int) -> date | None:
    try:
        x = date(c.year, mo, d)
    except ValueError:
        return None
    if x < c:
        try:
            x = date(c.year + 1, mo, d)
        except ValueError:
            return None
    return x


def option_dates(text: str | None, call_date) -> list[tuple[date, date, str]]:
    """Expiry dates of option contracts named in a post ("7/2 150C", "110C for
    7/10", "Fri expiration" = the Friday of the call's week or the next)."""
    c = _as_date(call_date)
    if not text or not c:
        return []
    out = []
    for rx in (_OPT_DATE_FIRST, _OPT_STRIKE_FIRST):
        for m in rx.finditer(text):
            x = _next_md(c, int(m.group(1)), int(m.group(2)))
            if x and x <= c + timedelta(days=800):
                out.append((x, x, m.group(0).strip()))
    for m in _OPT_FRIDAY.finditer(text):
        x = c + timedelta(days=(4 - c.weekday()) % 7)
        out.append((x, x, m.group(0).strip()))
    return out


_X_SPAN = re.compile(r"\b(\d{1,2})\s*(?:-|to|or)\s*(\d{1,2})\s*(day|week|month)s?\b"
                     r"|\b(\d{1,2})\s*(day|week|month)s?\s+or\s+(\d{1,2})\b", re.I)


def x_spans(text: str | None, call_date) -> list[tuple[date, date, str]]:
    """"1-3 weeks", "could take 1 week or 3", "2 to 4 months" in a post's
    claim sentences (forward spans; "ago" and past remarks are left out by
    the sentence choice)."""
    c = _as_date(call_date)
    if not text or not c:
        return []
    out = []
    for m in _X_SPAN.finditer(text):
        if re.search(r"\bago\b", text[m.end():m.end() + 8], re.I):
            continue
        if m.group(1):
            a, b, unit = int(m.group(1)), int(m.group(2)), m.group(3).lower()
        else:
            a, unit, b = int(m.group(4)), m.group(5).lower(), int(m.group(6))
        if not 0 < a <= b <= 36:
            continue
        k = _UNIT_DAYS[unit]
        out.append((c + timedelta(days=round(a * k)), c + timedelta(days=round(b * k)), m.group(0)))
    return out


def _has_number(sentence: str, target) -> bool:
    try:
        t = float(target)
    except (TypeError, ValueError):
        return False
    return any(abs(p["value"] - t) <= 0.011 * t for p in price_mentions(sentence, None))


def x_claim_text(text: str | None, target=None) -> str:
    """The sentences of an X post that can carry the time of its claim: the
    sentence(s) holding the stored target when it is in the words, else the
    sentences with a forecast cue; sentences about an event day (earnings,
    "Apr 29 just needs to show") are left out unless they hold the target."""
    sents = [x for x in _SENT_SPLIT.split(_norm(text)) if x and x.strip()]
    if target not in (None, ""):
        own = [x for x in sents if _has_number(x, target) or _TIME_LINE.match(x)]
        if any(_has_number(x, target) for x in own):
            return "  ".join(own)
    keep = [x for x in sents if _FORECAST_CUE.search(x) and not _EVENT.search(x)]
    return "  ".join(keep)


def window_verdict(text: str | None, call_date, scored_end, source: str | None = None,
                   target=None) -> tuple[str | None, list]:
    """("window_mismatch" | "window_edge" | None, the readings). None when
    no time is said, or the scored end is within WINDOW_TOL_DAYS of at least
    one reading. ``source="x"``: version 2 reading for X posts (option expiry
    dates; only the claim's own sentences; event days left out)."""
    c, e = _as_date(call_date), _as_date(scored_end)
    if not c or not e:
        return None, []
    if source == "x":
        claim = x_claim_text(text, target)
        wins = option_dates(text, c) + stated_windows(claim, c) + x_spans(claim, c)
    else:
        wins = stated_windows(text, c)
    if not wins:
        return None, []
    gaps = []
    for lo, hi, _ in wins:
        if lo - timedelta(days=WINDOW_TOL_DAYS) <= e <= hi + timedelta(days=WINDOW_TOL_DAYS):
            return None, wins
        gaps.append(min(abs((e - lo).days), abs((e - hi).days)))
    if min(gaps) == WINDOW_TOL_DAYS + 1:
        return "window_edge", wins
    return "window_mismatch", wins


# ── target said but not stored ────────────────────────────────────────────────

_MULT = {"k": 1e3, "thousand": 1e3, "grand": 1e3}
# A price: "$86", "86 dollars", "$1,500", "2,900", "78.2k", "$16,84" (comma decimal), "70k"
_PRICE = re.compile(r"(?<![\w.$])(\$)?\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)\s*(k|thousand|grand)?\b(?!\s*(?:%|percent|x\b|times|"
                    r"b\b|bn|billion|m\b|mm\b|million|t\b|trillion|months?|years?|weeks?|days?|hours?|minutes?|seconds?|"
                    r"quarters?|stocks|companies|reasons|shares\b|strike|dma|wma|ema|sma|day\b|rsi|cents))", re.I)
_TARGET_CUE = re.compile(r"(?:price target|target|pt|tp\d?|objective|going to|gonna|go(?:es)? to|goes back to|go back to|head(?:s|ed|ing)? to|"
                         r"hit|hits|reach|reaches|see|sees|seeing|be a|be at|be|rip to|run to|move to|push to|rally to|bounce (?:till|to)|"
                         r"back to|towards?|up to|down to|correct to|drop to|fall(?:ing)? to|retrace (?:back )?(?:even )?to|"
                         r"worth|make it back to|trade below|trade above|land at|end (?:the year )?at|close at|aiming for|targeting|"
                         r"looking for|expect(?:ing)?|test|unlock|follows is|re-?test)\W*(?:\w+\W+){0,3}$", re.I)
_TRIGGER_CUE = re.compile(r"(?:buy(?:ing)? (?:at|below|under|around|on)|buy zone|entry|enter(?: at)?|stop(?: loss)?|\bsl\b|"
                          r"support(?: at| level| zone| around)?|above|below|over|under|reclaim(?: of)?|clears?|break(?:s|ing)? (?:above|below)|"
                          r"breakout (?:above|over)|flip(?:s|ping)?|hold above|pivot(?: point)?(?: to watch)?(?: is)?|trigger|"
                          r"invalidation|if (?:we|it|price) (?:re-?test|get|lose|break)s?|re-?test(?:ing)?|pullbacks? (?:certainly )?(?:south|north) of|"
                          r"south of|north of|pop to|short (?:on|at)|closes? (?:above|below)|acceptance above|crush the)"
                          r"\W*(?:\w+\W+){0,2}$", re.I)
# Prices that describe now or the past: never a target, never a trigger.
_NOW_CUE = re.compile(r"(?:cost basis(?: of)?|basis of|bought at|currently|price sits|sits(?: at| near)?|trading(?: down)? at|"
                      r"is at a|was(?: around)?|were|all time high|ath(?: was| is)?(?: now| around)?|high of|low of|from|since|"
                      r"closed at|bouncing (?:intraday )?to|up to \$?\d|lows around|held at|price is|today)\W*(?:\w+\W+){0,2}$", re.I)
_AFTER_TARGET = re.compile(r"^\s*(?:\+\s*)?(?:dollars?(?: per share| a share)?|per share|a share|share price|price target|"
                           r"target|pt\b|stock\b|\(?pmh\)?)", re.I)
_AFTER_NOW = re.compile(r"^\W{0,3}(?:all[- ]time high|ath\b|high\b|low\b|cost basis|support|resistance|strike|"
                        r"previous|liquidity\b|imbalance|pwl|pml|pwh|max pain|vwap)", re.I)
_CHANGE = re.compile(r"(?:(\d+(?:\.\d+)?)\s*%\+?\s*(?:upside|gains?|return|rise|move|higher|up|more|target|from here)|"
                     r"(?:upside|target|return|gain)s?\s*(?:of|:)?\s*\+?(\d+(?:\.\d+)?)\s*%|"
                     r"\+(\d+(?:\.\d+)?)\s*%\s*(?:target|upside)|"
                     r"\b(double|triple|quadruple)(?:s|d)?(?: up)?\b|\b(\d+)\s*x\b(?!\s*(?:lev|leverage))|"
                     r"\$(\d+(?:\.\d+)?)\s+(?:rise|gain|move|increase|jump))", re.I)
_SIX_FIG = re.compile(r"\bsix[- ]?f(?:igure|igures)\b|\bsixf figure\b", re.I)
_TRIPLE_DIGITS = re.compile(r"\btriple digits\b", re.I)
_WORD_PRICE = re.compile(r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\s+(thousand|hundred)\s+dollars\b", re.I)


def _year_like(v: float, has_dollar: bool) -> bool:
    return (not has_dollar) and 1990 <= v <= 2100 and float(v).is_integer()


def price_mentions(text: str | None, entry=None, is_coin: bool = False) -> list[dict]:
    """Prices in the words that could be a level for this stock: each with
    value, whether a target cue precedes it, whether a trigger cue precedes it."""
    t = _norm(text)
    if not t:
        return []
    try:
        e = float(entry) if entry is not None else None
    except (TypeError, ValueError):
        e = None
    out = []
    for m in _PRICE.finditer(t):
        raw = m.group(2)
        dollar = bool(m.group(1))
        if re.fullmatch(r"\d+,\d{1,2}", raw):           # "$16,84" European decimal
            raw = raw.replace(",", ".")
        try:
            v = float(raw.replace(",", ""))
        except ValueError:
            continue
        v *= _MULT.get((m.group(3) or "").lower(), 1.0)
        if v <= 0 or _year_like(v, dollar):
            continue
        after = t[m.end():m.end() + 12].lower()
        before = t[max(0, m.start() - 45):m.start()]
        if re.match(r"\s*(?:-|to)\s*\d", after) is None and re.search(r"\d\s*(?:-|to)\s*\$?\s*$", before):
            pass
        if e and e > 0 and not (PRICE_LO <= v / e <= PRICE_HI):
            continue
        if not dollar and not m.group(3) and e is None:
            continue
        sent_start = max(t.rfind(".", 0, m.start()), t.rfind("\n", 0, m.start()), t.rfind("?", 0, m.start()),
                         t.rfind("!", 0, m.start()))
        sentence = t[sent_start + 1:m.start()].strip().lower()
        conditional = bool(re.match(r"(?:if|once|when|should|unless|as long as)\b", sentence))
        now = bool(_NOW_CUE.search(before)) or bool(_AFTER_NOW.match(t[m.end():m.end() + 25]))
        tcue = bool(_TARGET_CUE.search(before)) or bool(_AFTER_TARGET.match(t[m.end():m.end() + 20]))
        trig = bool(_TRIGGER_CUE.search(before)) and not re.search(r"target", before[-40:], re.I)
        out.append({"value": v, "dollar": dollar, "target_cue": tcue and not now, "trigger_cue": trig and not now,
                    "now": now, "conditional": conditional, "span": m.span(), "words": m.group(0).strip()})
    for m in _WORD_PRICE.finditer(t):
        v = float(_WORD_NUM[m.group(1).lower()]) * (1000 if m.group(2).lower() == "thousand" else 100)
        if not e or PRICE_LO <= v / e <= PRICE_HI:
            out.append({"value": v, "dollar": True, "target_cue": True, "trigger_cue": False, "span": m.span(),
                        "words": m.group(0)})
    if _SIX_FIG.search(t) and e and e > 10000:
        out.append({"value": 100000.0, "dollar": True, "target_cue": True, "trigger_cue": False, "span": (0, 0),
                    "words": "six figure"})
    if _TRIPLE_DIGITS.search(t) and e and e < 100:
        out.append({"value": 100.0, "dollar": True, "target_cue": True, "trigger_cue": False, "span": (0, 0),
                    "words": "triple digits"})
    return out


def target_unstored_verdict(target, text: str | None, entry=None, direction: str | None = None,
                            is_coin: bool = False) -> tuple[str | None, list]:
    """For rows with NO stored target: "target_unstored" when the words give
    a price the stock will reach, "target_unstored_change" when they give
    the move as a percent or multiple only, "target_is_trigger" when the
    only price said sits after a buy/trigger cue. (reason, evidence)."""
    try:
        t = float(target) if target not in (None, "") else None
    except (TypeError, ValueError):
        t = None
    if t or not text:
        return None, []
    prices = price_mentions(text, entry, is_coin)
    d = (direction or "").lower()
    try:
        e = float(entry) if entry is not None else None
    except (TypeError, ValueError):
        e = None

    def right_side(v):
        if not e:
            return True
        if d == "bullish":
            return v > e * 1.0
        if d == "bearish":
            return v < e * 1.0
        return True

    levels = [p for p in prices if p["target_cue"] and not p["trigger_cue"] and not p.get("conditional")
              and right_side(p["value"])]
    if levels:
        return "target_unstored", levels
    m = _CHANGE.search(_norm(text))
    if m:
        return "target_unstored_change", [m.group(0)]
    trig = [p for p in prices if p["trigger_cue"]]
    if trig and not [p for p in prices if not p["trigger_cue"] and not p.get("now")]:
        return "target_is_trigger", trig
    return None, []


def stored_target_is_trigger(target, text: str | None, entry=None) -> bool:
    """True when the stored target appears in the words only after a buy or
    trigger cue and never after a target cue (his open point A)."""
    try:
        t = float(target) if target not in (None, "") else None
    except (TypeError, ValueError):
        t = None
    if not t or not text:
        return False
    hits = [p for p in price_mentions(text, entry) if abs(p["value"] - t) <= 0.011 * t]
    return bool(hits) and all(p["trigger_cue"] and not p["target_cue"] for p in hits)


def coin_thousands_lost(target, entry) -> bool:
    """A coin target that lost its thousands: stored under 1/100 of an entry
    above 1,000 (BTC 70.0 for "70k")."""
    try:
        t, e = float(target), float(entry)
    except (TypeError, ValueError):
        return False
    return e >= 1000 and 0 < t < e / 100


_WORD_DIGIT = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
               "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "fifteen": "15", "twenty": "20"}


def prep_said_numbers(text: str | None) -> str:
    """Spoken forms of a price written as digits, so the existing "stored
    target is in the words" check (row_text_check.target_verdict) can find
    them: "the 200s" -> 200, "into the $440s" -> $440, "triple digits" -> 100,
    "breach of three" -> 3, caption "a,000" -> 1,000, "60-70k" -> 60k-70k,
    "six figure" -> 100k."""
    t = _norm(text)
    t = re.sub(r"(\$?\d{2,5})s\b", r"\1", t)
    t = re.sub(r"\btriple digits\b", "100", t, flags=re.I)
    t = re.sub(r"\bsix[- ]?f(?:igure)?s?\b|\bsixf figure\b", "100k", t, flags=re.I)
    t = re.sub(r"\ba,000\b", "1,000", t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*k\b", r"\1k-\2k", t, flags=re.I)
    t = re.sub(r"\b(of|to|at|above|below|hit|hits|breach of|over|under|reach)\s+(" + "|".join(_WORD_DIGIT) + r")\b",
               lambda m: m.group(1) + " " + _WORD_DIGIT[m.group(2).lower()], t, flags=re.I)
    return t


def stored_target_said(target, text: str | None, entry=None) -> str | None:
    """row_text_check.target_verdict on the text with spoken numbers written
    as digits: "target_missing" / "target_scale" / None."""
    from services import row_text_check as rtc
    return rtc.target_verdict(target, prep_said_numbers(text), entry)


def check_row(row: dict, with_stored_not_said: bool = False) -> list[str]:
    """Reason codes for one shown YouTube / X row. Keys: target, entry,
    direction, quote, call_date (prediction_date), scored_end
    (evaluation_date), is_coin. ``with_stored_not_said`` also runs the
    "stored target not in the words" check (nightly check 5 already does,
    so the nightly line here leaves it off; intake turns it on)."""
    out = []
    q = row.get("quote")
    if row.get("target") not in (None, ""):
        if coin_thousands_lost(row.get("target"), row.get("entry")):
            out.append("target_scale")
        elif stored_target_is_trigger(row.get("target"), q, row.get("entry")):
            out.append("target_is_trigger")
        elif with_stored_not_said:
            r = stored_target_said(row.get("target"), q, row.get("entry"))
            if r:
                out.append(r)
    else:
        r, _ = target_unstored_verdict(None, q, row.get("entry"), row.get("direction"), row.get("is_coin", False))
        if r:
            out.append(r)
    w, _ = window_verdict(q, row.get("call_date"), row.get("scored_end"),
                          "x" if row.get("source") == "x" and X_WINDOW_V2 else None, row.get("target"))
    if w:
        out.append(w)
    return out


# ── Use at intake (YouTube classifier, X scraper) ───────────────────────────
# Test half of 27 Dec (/mnt/project-files/target-date-check/, tool-run, labels
# by one reader): YouTube target and window and X target caught most wrong
# rows with few false alarms; the X window reading did NOT (1 of 4 caught,
# 4 of 46 false alarms: option expiry dates, earnings dates in long posts).
# So at intake an X row is never held for its window, only counted.
MAIN_CODES = ("target_unstored", "target_scale", "target_missing", "window_mismatch")
UNRULED_CODES = ("target_is_trigger", "target_unstored_change", "window_edge")   # his points A, B, C


def intake_mode() -> str:
    """TARGET_DATE_CHECK = off | shadow (default: count and log only) | hold."""
    import os
    m = (os.environ.get("TARGET_DATE_CHECK") or "shadow").strip().lower()
    return m if m in ("off", "shadow", "hold") else "shadow"


def intake_hold(row: dict, source: str) -> tuple[str | None, list[str]]:
    """(code to hold the new row with, all codes). A row is held only for a
    main code, and an X row never for its window. Codes of his unruled points
    A/B/C are returned for counting but never hold. Never raises."""
    try:
        codes = check_row(dict(row, source=source), with_stored_not_said=True)
    except Exception:
        return None, []
    for c in codes:
        if c in MAIN_CODES and not (source == "x" and c == "window_mismatch"):
            return c, codes
    return None, codes


def apply_at_intake(pred, quote: str | None, source: str, stats: dict | None = None, log=None) -> str | None:
    """Run the check on a Prediction object about to be added. In hold mode
    a flagged row that is not already held gets evaluation_deferred and the
    reason 'rechecking:target_date:<code>' (shown as "being re-checked", not
    scored) so a person reads it; a row already held keeps its own reason.
    Returns the hold code or None. Never raises."""
    mode = intake_mode()
    if mode == "off":
        return None
    try:
        tg = getattr(pred, "target_price", None)
        ticker = (getattr(pred, "ticker", "") or "").upper()
        try:
            from crypto_prices import COLLISION_SYMBOLS, is_crypto
            coin = is_crypto(ticker) and ticker not in COLLISION_SYMBOLS
        except Exception:
            coin = False
        pd_ = getattr(pred, "prediction_date", None)
        ev = getattr(pred, "evaluation_date", None)
        row = {"target": tg, "entry": getattr(pred, "entry_price", None),
               "direction": getattr(pred, "direction", None), "quote": quote,
               "call_date": pd_.date() if isinstance(pd_, datetime) else pd_,
               "scored_end": ev.date() if isinstance(ev, datetime) else ev, "is_coin": coin}
        code, codes = intake_hold(row, source)
        if stats is not None:
            for c in codes:
                stats[f"target_date_{c}"] = int(stats.get(f"target_date_{c}", 0)) + 1
        if code and log is not None:
            log.info("[target_date_check] %s %s %s codes=%s", mode, source, ticker, ",".join(codes))
        if code and mode == "hold" and not getattr(pred, "evaluation_deferred", False):
            pred.evaluation_deferred = True
            pred.evaluation_deferred_reason = f"rechecking:target_date:{code}"
        return code
    except Exception:
        return None
