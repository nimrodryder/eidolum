"""Does each stored call still match its own words? (2026-12-25) READ-ONLY.

Why: hand reads kept finding stored rows that disagree with the very text
they were made from, and nothing compared the two after extraction:

  * 2026-12-22, 42 rows of one YouTube creator: targets that are not in the
    stored passage (LLY 1600, PFE 80, MU 263), a direction opposite to the
    words and to the row's own "Bullish on X" label (SOFI 613804, TSM
    613816), one sentence stored as eleven calls (613305-613315).
  * 2026-12-22, exam hand read: DLNG stored for a quote about Duolingo
    (606824), SAND for SanDisk (614301).
  * 2026-12-23, Wall St check: direction fields against their own rating
    words (S 30123, TOL 275178, "Accumulate" stored neutral).

The pure functions below take one row's stored fields and say whether the
fields agree with the row's text. jobs/replay_check.check_row_text runs them
every night over every call still shown on the site and keeps counts and
sample ids for the health email. Nothing here writes to the database; a
flagged row is a row for a person to read, never something to hide
automatically.

Checks (each returns a short reason code, or None when the row passes):

  target    the stored target is not a number in the stored quote
            ("target_missing"), or is one only after moving the decimal point
            ("target_scale", the XRP "195" for $1.95 case). A target that
            equals the entry moved by a percent or a multiple the quote says
            ("up 20%", "a 10x") passes, so does the middle of a range.
  direction the stored direction disagrees with the row's own label
            ("Name: Bullish on X"), with a first-person "I'm bullish/bearish"
            in the quote, with the Wall St rating word in the stored context,
            or with its own target ("bullish" with a target below the entry
            price).
  ticker    the row's label or Wall St context names another symbol, or the
            quote never names the stored stock but does name another listed
            company (DLNG for "Duolingo").
  label     the stored quote is a generated label, not spoken words (counted;
            the site should show spoken words, owner's rule 2026-12-23).
  same second  one video second (or one quote) stored as calls on more than
            MAX_TICKERS_PER_MOMENT different stocks.
"""
from __future__ import annotations

import html
import re
from collections import defaultdict

TOL = 0.011                 # 1.1%: a said number and the stored one agree
SIDE_TOL = 0.03             # "bullish" with a target 3%+ below the entry
PCT_TOL = 0.02              # target vs entry moved by the said percent
MAX_TICKERS_PER_MOMENT = 3

# A generated label in place of spoken words: "Everything Money: Bullish on
# RCL", "Bullish on SOFI". Wall St contexts are "Firm: Bullish — Upgraded to
# Buy on AAPL. Target: $250.00" (jobs/context_formatter.format_context).
# Since 12-27 a label may carry the converted target and the index level:
# "Name: Bullish on SPY. target $753.23 (S&P 500 at 7,500 to 7,600)"
# (services.index_level.relabel); the old pattern stopped at the symbol, so
# those labels went unchecked.
_LABEL_TAIL = r"(?:\s*\.\s*target\s+\$?[\d,]+(?:\.\d+)?(?:\s*\([^)\n]{0,80}\))?)?"
LABEL = re.compile(r"^\s*(?:[^:\n]{1,80}:\s*)?(bullish|bearish|neutral)\s+on\s+\$?([A-Za-z0-9.\-^=]{1,15})"
                   + _LABEL_TAIL + r"\s*\.?\s*$", re.I)
# The same label at the head of ``context``, followed by the quote
# ("The Patient Investor: Bullish on SPY. <spoken words>"). The name before
# the colon is required here, and the symbol must end the sentence, so a
# spoken "bullish on NVDA because" never counts as a label.
LABEL_HEAD = re.compile(r"^\s*[^:\n]{1,80}:\s*(bullish|bearish|neutral)\s+on\s+\$?([A-Za-z0-9.\-^=]{1,15})"
                        + _LABEL_TAIL + r"\s*(?:\.|$)", re.I)
WALLST_CONTEXT = re.compile(
    r"^[^:\n]{1,120}:\s*(bullish|bearish|neutral)\s*[—–-]\s*(.*?)\s+on\s+([A-Za-z0-9.\-^=]{1,15})\.(?:\s*Target:\s*\$([\d,]+(?:\.\d+)?))?",
    re.I)

# Rating words -> direction. Same lists as the ingest jobs
# (jobs/massive_benzinga._get_direction), plus the fmp words found on
# 2026-12-23 ("Accumulate", "Add" = up; "Reduce" = down).
_BULL = ("strong buy", "buy", "outperform", "overweight", "positive", "accumulate", "add", "top pick",
         "market outperform", "sector outperform", "conviction buy")
_BEAR = ("strong sell", "sell", "underperform", "underweight", "negative", "reduce", "avoid",
         "market underperform", "sector underperform")
_NEUTRAL = ("hold", "neutral", "market perform", "equal weight", "equal-weight", "sector perform", "in line",
            "in-line", "peer perform", "market weight", "sector weight", "mixed", "fair value")

_NUM = re.compile(r"(?<![\w.])\$?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|grand|m|mm|million|b|billion|t|trillion)?(?![\w])",
                  re.I)
_MULT = {"k": 1e3, "thousand": 1e3, "grand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6,
         "b": 1e9, "billion": 1e9, "t": 1e12, "trillion": 1e12}
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)", re.I)
_TIMES = re.compile(r"(\d+(?:\.\d+)?)\s*(?:x|times|bagger)\b|\b(double|triple|quadruple|half)\b", re.I)
_WORD_MULT = {"double": 2.0, "triple": 3.0, "quadruple": 4.0, "half": 0.5}
# Filler words a speaker puts inside a range ("between like $27 and
# probably like 33", 785479, 12-27) are skipped.
_FILLER = r"(?:(?:like|probably|maybe|about|around|roughly|say|perhaps|possibly|even|up|under|below|just|over|above)\s+){0,3}"
_RANGE = re.compile(r"\$?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand)?\s*(?:to|-|–|and|or)\s*" + _FILLER
                    + r"\$?(\d[\d,]*(?:\.\d+)?)\s*(k|thousand)?", re.I)
# Spoken number forms with no digits for the whole value (all found by the
# 27 Dec night read on rows whose stored target was right):
#   "six figure Bitcoin" = 100,000 (630692; "sixf figure" in the captions)
#   "2 and a quarter" = 2.25
#   "95 to a dollar five" = 95 to 105 (785314); "a dollar five" may also be 1.05
_FIGURES = re.compile(r"\b(four|five|six|seven|eight|nine)\w?[\s-]*figures?\b", re.I)
_FIGURE_VALUE = {"four": 1e3, "five": 1e4, "six": 1e5, "seven": 1e6, "eight": 1e7, "nine": 1e8}
_AND_PART = re.compile(r"(?<![\w.])(\d+)\s+and\s+(a\s+quarter|a\s+half|three\s+quarters)\b", re.I)
_PART_VALUE = {"a quarter": 0.25, "a half": 0.5, "three quarters": 0.75}
_SMALL = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30,
          "forty": 40, "fifty": 50}
_SMALL_RE = r"(\d{1,2}|" + "|".join(sorted((k.replace(" ", r"[\s-]") for k in _SMALL), key=len, reverse=True)) + r")"
_DOLLAR_N = re.compile(r"\b(?:a|one)\s+(?:dollar|buck|hundred)(?:\s+and)?\s+" + _SMALL_RE + r"\b", re.I)
_DOLLAR_RANGE = re.compile(r"(?<![\w.])\$?(\d{2,3}(?:\.\d+)?)\s*(?:to|-|–|and|or)\s*" + _FILLER
                           + r"(?:a|one)\s+(?:dollar|buck|hundred)(?:\s+and)?\s+" + _SMALL_RE + r"\b", re.I)


def _small(word: str) -> int:
    w = " ".join(re.split(r"[\s-]+", word.lower()))
    return int(w) if w.isdigit() else _SMALL[w]

# First-person stance in the speaker's own words. Only plain statements:
# "I'm bullish on", "I've been bearish", "I remain very bullish".
_STANCE = re.compile(
    r"\b(?:i'?m|i am|i've been|i have been|i remain|i'm still|i am still|i'm very|i'm super|i'm extremely)\s+"
    r"(?:(?:very|super|extremely|incredibly|really|so|still|quite|pretty|also)\s+)*"
    r"(bullish|bearish)\b", re.I)
_NEGATED = re.compile(r"\b(?:not|never|no longer|isn't|aren't|wasn't|less)\s+(?:\w+\s+){0,2}(?:bullish|bearish)\b",
                      re.I)

# One-word company names that are also everyday words. A quote that says
# "target" or "block" is not about Target Corp or Block Inc.
_COMMON_NAMES = {
    "target", "block", "snap", "match", "gap", "shell", "unity", "square", "zoom", "dollar", "general",
    "american", "first", "united", "national", "global", "energy", "health", "capital", "digital", "royal",
    "pacific", "atlantic", "central", "public", "southern", "western", "progressive", "equity", "realty",
    "trust", "partners", "holdings", "group", "bank", "financial", "pioneer", "frontier", "liberty", "summit",
    "vista", "horizon", "apex", "zenith", "nexus", "ally", "arch", "core", "edge", "news", "life", "home",
    "data", "cloud", "solar", "gold", "silver", "copper", "lithium", "uranium", "bitcoin", "ethereum",
    "lucid", "affirm", "upstart", "carter", "monday", "genius", "rocket", "opendoor", "palo", "ares",
    "compass", "brightview", "chemours", "stride", "insight", "evolution", "grail", "nano", "vital",
    "sprout", "fortress", "harmony", "beyond", "smart",
}


def _norm(text: str | None) -> str:
    return html.unescape(text or "").replace("\u2019", "'")


def is_label(text: str | None) -> bool:
    """True when the stored quote is a generated label ("Name: Bullish on X")."""
    return bool(text) and LABEL.match(_norm(text)) is not None


def label_head_direction(text: str | None) -> str | None:
    """Direction of a generated label at the head of ``text`` (the context
    field: label, then the quote), else None."""
    if not text:
        return None
    m = LABEL_HEAD.match(_norm(text))
    return m.group(1).lower() if m else None


def numbers_in(text: str) -> list[float]:
    t = _norm(text)
    out = []
    for m in _NUM.finditer(t):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        out.append(v * _MULT.get((m.group(2) or "").lower(), 1.0))
    out += [_FIGURE_VALUE[m.group(1).lower()] for m in _FIGURES.finditer(t)]
    out += [float(m.group(1)) + _PART_VALUE[" ".join(m.group(2).lower().split())] for m in _AND_PART.finditer(t)]
    for m in _DOLLAR_N.finditer(t):
        n = _small(m.group(1))
        out += [100.0 + n, 1.0 + n / 100.0]
    return out


def _range_middles(text: str) -> list[float]:
    t = _norm(text)
    out = []
    for m in _RANGE.finditer(t):
        try:
            a = float(m.group(1).replace(",", "")) * _MULT.get((m.group(2) or m.group(4) or "").lower(), 1.0)
            b = float(m.group(3).replace(",", "")) * _MULT.get((m.group(4) or "").lower(), 1.0)
        except ValueError:
            continue
        if a > 0 and b > 0 and max(a, b) / min(a, b) > 3 and "." in m.group(1) and not m.group(2) \
                and re.fullmatch(r"\d{1,3}", m.group(3)) and not m.group(4):
            # "0.10-12$" = 0.10 to 0.12 (632164): the second end repeats only
            # the digits after the point.
            try:
                b = float(m.group(1).split(".")[0] + "." + m.group(3))
            except ValueError:
                continue
        if a > 0 and b > 0 and max(a, b) / min(a, b) <= 3:
            out.append((a + b) / 2)
    for m in _DOLLAR_RANGE.finditer(t):
        a, b = float(m.group(1)), 100.0 + _small(m.group(2))
        if a < b <= 3 * a:
            out.append((a + b) / 2)
    return out


def _close(a: float, b: float, tol: float = TOL) -> bool:
    return b > 0 and abs(a - b) <= tol * b


def _index_levels(target: float, ticker, when) -> list[float]:
    """The index level a converted fund target stands for (12-27: index
    levels said in the quote were stored as the fund price, e.g. SPY 753.23
    for "S&P 500 at 7,550"; services.index_level.convert). Same monthly ratio
    table as the conversion, so the level comes back to the rounding."""
    try:
        from services.index_level import FUND_INDEX, INDEX_LEVEL_FLOOR, ratio
    except Exception:
        return []
    fund = (ticker or "").upper().lstrip("$")
    if fund not in FUND_INDEX or when is None or target >= INDEX_LEVEL_FLOOR.get(fund, float("inf")):
        return []
    r, _month = ratio(fund, when)
    return [target / r] if r else []


def target_verdict(target, text: str | None, entry=None, ticker=None, when=None) -> str | None:
    """None when the target is said in ``text`` (or follows from a said
    percent / multiple / range), "target_scale" when it is said only with
    the decimal point moved, "target_missing" when it is not said at all.
    Rows with no target or no text are not judged (None). With ``ticker``
    and ``when`` (the call date), a fund target converted from an index
    level is checked as that level."""
    try:
        t = float(target) if target is not None else None
    except (TypeError, ValueError):
        t = None
    if not t or t <= 0 or not text or is_label(text):
        return None
    nums = numbers_in(text)
    middles = _range_middles(text)
    for c in [t] + _index_levels(t, ticker, when):
        if any(_close(n, c) for n in nums) or any(_close(m, c) for m in middles):
            return None
    try:
        e = float(entry) if entry is not None else None
    except (TypeError, ValueError):
        e = None
    if e and e > 0:
        for m in _PCT.finditer(_norm(text)):
            p = float(m.group(1)) / 100.0
            if any(_close(t, e * f, PCT_TOL) for f in (1 + p, 1 - p)):
                return None
        for m in _TIMES.finditer(_norm(text)):
            f = float(m.group(1)) if m.group(1) else _WORD_MULT[m.group(2).lower()]
            if _close(t, e * f, PCT_TOL):
                return None
        # "target levels around 76.4" on bitcoin at 79,287 (634111): a price
        # said in thousands, when the entry is in the thousands too. The XRP
        # "195" for $1.95 case is the other way round and still flagged.
        for n in nums:
            if _close(n * 1000, t) and 0.5 <= e / (n * 1000) <= 2:
                return None
    for n in nums:
        for k in (1, 2, 3, 4, 5, 6):
            if _close(n, t * 10 ** k) or _close(n * 10 ** k, t):
                return "target_scale"
    return "target_missing"


def rating_direction(words: str) -> str | None:
    """Direction a rating phrase stands for ("Upgraded to Accumulate" ->
    bullish), None when no rating word is found. Longest phrase wins, so
    "market perform" is not read as "perform" and "strong sell" not as
    "sell"."""
    w = " " + re.sub(r"[_\s]+", " ", (words or "").lower()) + " "
    best = None
    for d, phrases in (("neutral", _NEUTRAL), ("bearish", _BEAR), ("bullish", _BULL)):
        for p in phrases:
            if re.search(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])", w):
                if best is None or len(p) > best[1]:
                    best = (d, len(p))
    return best[0] if best else None


def direction_verdict(direction: str | None, *, quote: str | None = None, label: str | None = None,
                      wallst_context: str | None = None, target=None, entry=None) -> str | None:
    """Reason code when the stored direction disagrees with the row's own
    text or numbers, else None.

      direction_vs_label   "Name: Bullish on X" label says the other way
      direction_vs_rating  Wall St context's rating word says otherwise
      direction_vs_words   the quote says "I'm bullish" / "I'm bearish" and
                           never the other, and the row says the other way
      target_other_side    bullish with a target 3%+ below the entry, or
                           bearish with one 3%+ above
    """
    d = (direction or "").lower()
    if d not in ("bullish", "bearish", "neutral"):
        return None
    if label:
        m = LABEL.match(_norm(label))
        if m and m.group(1).lower() != d:
            return "direction_vs_label"
    if wallst_context:
        m = WALLST_CONTEXT.match(_norm(wallst_context))
        if m:
            said = rating_direction(m.group(2))
            if said and said != d:
                return "direction_vs_rating"
    if quote and not is_label(quote) and d in ("bullish", "bearish"):
        q = _norm(quote)
        stances = {s.lower() for s in _STANCE.findall(q)}
        if len(stances) == 1 and not _NEGATED.search(q):
            said = stances.pop()
            if said != d:
                return "direction_vs_words"
    try:
        t = float(target) if target is not None else None
        e = float(entry) if entry is not None else None
    except (TypeError, ValueError):
        t = e = None
    if t and e and t > 0 and e > 0:
        if d == "bullish" and t < e * (1 - SIDE_TOL):
            return "target_other_side"
        if d == "bearish" and t > e * (1 + SIDE_TOL):
            return "target_other_side"
    return None


def _symbol_said(text: str, ticker: str) -> bool:
    return re.search(r"(?<![A-Za-z0-9])\$?" + re.escape(ticker) + r"(?![A-Za-z0-9])", text) is not None


def _name_found(text: str, name: str, low: str) -> bool:
    """Whole-word match. Multi-word names in any case; a one-word name only
    in Title Case or capitals ("Duolingo", "NVIDIA"), since captions write
    everyday words in lower case. One-word names that are everyday words
    ("target", "block") are not in the index at all (_COMMON_NAMES)."""
    if " " in name:
        return re.search(r"(?<![a-z0-9])" + re.escape(name).replace(r"\ ", r"\s+") + r"(?![a-z0-9])", low) is not None
    for m in re.finditer(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", text, flags=re.I):
        if m.group(0)[:1].isupper():
            return True
    return False


class NameIndex:
    """Company names of listed stocks, for "the quote names another
    company". Built once per run from ticker_sectors (ticker, company_name).
    Only distinctive names are kept: the cleaned full name, at least 5
    letters, and not an everyday word (_COMMON_NAMES)."""

    def __init__(self, pairs=()):
        from services.article_ticker import names_from_company
        self.own: dict[str, list[str]] = {}
        by_name: dict[str, set] = defaultdict(set)
        for ticker, company in pairs:
            t = (ticker or "").upper()
            names = names_from_company(company or "")
            if not t or not names:
                continue
            self.own[t] = names
            full = names[0]
            if len(full.replace(" ", "")) >= 5 and full not in _COMMON_NAMES:
                by_name[full].add(t)
        # A name shared by several symbols (share classes, listings) points
        # to all of them; any of them counts as "own".
        self.names = {n: ts for n, ts in by_name.items()}
        # First letters -> names, so each quote is checked against few names.
        self._first: dict[str, list[str]] = defaultdict(list)
        for n in self.names:
            self._first[n.split()[0]].append(n)

    def own_names(self, ticker: str) -> list[str]:
        from services.article_ticker import COMPANY_NAMES
        t = (ticker or "").upper()
        return list(dict.fromkeys(self.own.get(t, []) + COMPANY_NAMES.get(t, [])))

    def other_companies(self, text: str, ticker: str) -> list[str]:
        """Tickers of other companies the text names (whole words)."""
        t = (ticker or "").upper()
        low = text.lower()
        words = set(re.findall(r"[a-z0-9][a-z0-9&'.\-]*", low))
        found = []
        for w in words:
            for n in self._first.get(w, ()):
                ts = self.names[n]
                if t in ts:
                    continue
                if _name_found(text, n, low):
                    found.extend(sorted(ts))
        return sorted(set(found))


def ticker_verdict(ticker: str, *, quote: str | None = None, label: str | None = None,
                   wallst_context: str | None = None, index: NameIndex | None = None,
                   is_coin: bool = False) -> str | None:
    """Reason code when the row's own text points at another stock.

      ticker_vs_label    "Bullish on XYZ" label names another symbol
      ticker_vs_context  Wall St context "... on XYZ." names another symbol
      other_company      the quote never names the stored stock (symbol or
                         company name) but names another listed company
    """
    t = (ticker or "").upper().lstrip("$")
    if not t:
        return None
    if label:
        m = LABEL.match(_norm(label))
        if m and m.group(2).upper().lstrip("$") != t:
            return "ticker_vs_label"
    if wallst_context:
        m = WALLST_CONTEXT.match(_norm(wallst_context))
        if m and m.group(3).upper() != t:
            return "ticker_vs_context"
    if quote and index is not None and not is_coin and not is_label(quote):
        q = _norm(quote)
        if _symbol_said(q, t):
            return None
        low = q.lower()
        if any(_name_found(q, n, low) or (" " not in n and re.search(
                r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", low)) for n in index.own_names(t)):
            return None
        from services.article_ticker import explicit_symbols
        if index.other_companies(q, t) or [s for s in explicit_symbols(q) if s != t]:
            return "other_company"
    return None


def wallst_target_verdict(target, wallst_context: str | None) -> str | None:
    """"target_vs_context" when the Wall St context says "Target: $X" and the
    stored target is another number (the context is written at ingest from
    the same feed row, so a later change of one field shows here)."""
    m = WALLST_CONTEXT.match(_norm(wallst_context)) if wallst_context else None
    if not m or not m.group(4):
        return None
    said = float(m.group(4).replace(",", ""))
    try:
        t = float(target) if target is not None else None
    except (TypeError, ValueError):
        t = None
    if not t:
        return "target_vs_context"
    return None if _close(t, said, 0.005) else "target_vs_context"


def check_spoken(row: dict, index: NameIndex | None) -> list[str]:
    """Reasons for one YouTube / X / other spoken-word row. ``row`` keys:
    ticker, direction, target, entry, quote (the quote the site shows),
    label_text (exact_quote, where old rows keep a generated label),
    context (optional; a generated label at its head is read for the
    direction), is_coin, when (optional call date; a fund target converted
    from an index level is checked as that level)."""
    out = []
    quote, label = row.get("quote"), row.get("label_text")
    lab = label if is_label(label) else (quote if is_label(quote) else None)
    if is_label(quote):
        out.append("quote_is_label")
    r = target_verdict(row.get("target"), quote, row.get("entry"), row.get("ticker"), row.get("when"))
    if r:
        out.append(r)
    r = direction_verdict(row.get("direction"), quote=quote, label=lab,
                          target=row.get("target"), entry=row.get("entry"))
    if r is None:
        # The label at the head of the context (12-27: 606878 stored bearish,
        # context "The Patient Investor: Bullish on SPY. ..."; nothing read it).
        said = label_head_direction(row.get("context"))
        d = (row.get("direction") or "").lower()
        if said and d in ("bullish", "bearish", "neutral") and said != d:
            r = "direction_vs_label"
    if r:
        out.append(r)
    r = ticker_verdict(row.get("ticker"), quote=quote, label=lab, index=index, is_coin=row.get("is_coin"))
    if r:
        out.append(r)
    return out


def check_wallst(row: dict) -> list[str]:
    """Reasons for one Wall St feed row (fmp_grades / massive_benzinga):
    the stored direction, ticker and target against the context line the
    same feed row produced at ingest."""
    ctx = row.get("context")
    out = []
    for r in (direction_verdict(row.get("direction"), wallst_context=ctx),
              ticker_verdict(row.get("ticker"), wallst_context=ctx),
              wallst_target_verdict(row.get("target"), ctx)):
        if r:
            out.append(r)
    return out


_VID = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})")


def moment_key(source_type, source_url, platform_id, second, quote, tweet_id=None):
    """(video or post, second or quote) for the "one moment, many stocks"
    check, or None when the row has no source to group by."""
    st = (source_type or "").lower()
    if st == "youtube":
        m = _VID.search(source_url or "")
        vid = m.group(1) if m else None
        if not vid and platform_id and str(platform_id).startswith("yt_"):
            vid = str(platform_id)[3:14]
        if not vid:
            return None
        if second is not None:
            return ("yt", vid, int(second))
        q = re.sub(r"\W+", " ", _norm(quote).lower()).strip()
        return ("yt", vid, q) if q else None
    if st in ("x", "twitter") and tweet_id:
        return ("x", str(tweet_id), "")
    return None


def many_tickers(groups: dict, limit: int = MAX_TICKERS_PER_MOMENT) -> dict:
    """groups: key -> {ticker: [row ids]}. Keeps the keys with more than
    ``limit`` different stocks."""
    return {k: v for k, v in groups.items() if len(v) > limit}
