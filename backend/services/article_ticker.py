"""Is a news headline actually about the stock it was filed under?

Found 2026-12-14: the Alpha Vantage news job asks the feed for one ticker
(``tickers=NVDA``) and filed EVERY returned article under that ticker. The
feed returns any article whose ticker list includes NVDA, often with low
relevance, so calls about Hormel, Ecolab, Intel or Equinix ended up on the
NVDA page. This module is the check used both at ingest
(jobs/rss_scrapers.py) and by the one-off cleanup script
(scripts/flag_alphavantage_mistags_2026_12_14.py).

A headline is about ``ticker`` when it names the company (or the symbol)
in a way that is not just the bank making the call: "Goldman Sachs raises
Nvidia target" names Goldman, but as the analyst, so it is NOT a Goldman
Sachs (GS) call.
"""
import re

# Company names for the tickers the Alpha Vantage job asks about, plus a few
# common spellings. Matched as whole words, case-insensitive.
COMPANY_NAMES = {
    "AAPL": ["apple"],
    "MSFT": ["microsoft"],
    "GOOGL": ["alphabet", "google"],
    "GOOG": ["alphabet", "google"],
    "AMZN": ["amazon"],
    "NVDA": ["nvidia"],
    "TSLA": ["tesla"],
    "META": ["meta platforms", "meta", "facebook"],
    "AMD": ["amd", "advanced micro devices", "advanced micro"],
    "NFLX": ["netflix"],
    "AVGO": ["broadcom"],
    "CRM": ["salesforce"],
    "ADBE": ["adobe"],
    "INTC": ["intel"],
    "QCOM": ["qualcomm"],
    "JPM": ["jpmorgan chase", "jpmorgan", "jp morgan", "j.p. morgan"],
    "BAC": ["bank of america", "bofa"],
    "GS": ["goldman sachs", "goldman"],
    "UNH": ["unitedhealth", "united health", "unitedhealthcare"],
    "LLY": ["eli lilly", "lilly"],
    "NKE": ["nike"],
    "BA": ["boeing"],
    "DIS": ["walt disney", "disney"],
    "COIN": ["coinbase"],
    "PLTR": ["palantir"],
    "XOM": ["exxonmobil", "exxon mobil", "exxon"],
}

# Tickers whose company is also a research desk that makes calls on other
# stocks. Only for these is a mention checked for "is it the analyst?".
ANALYST_FIRM_TICKERS = {"JPM", "BAC", "GS"}

# Words that, right after a bank's name, mean the bank is the one making the
# call ("Goldman Sachs raises ...", "JPMorgan analysts say ...").
_ANALYST_ACTION = (
    r"(?:\s*&\s*co\.?,?)?"  # "JPMorgan Chase & Co. raises ..." (2026-12-23)
    r"(?:'s\s+|\s+)(?:analysts?\s+|strategists?\s+|research\s+)?"
    r"(?:upgrades?|adjusts?|downgrades?|raises?|lifts?|hikes?|boosts?|cuts?|lowers?|trims?|"
    r"reiterates?|maintains?|initiates?|starts?|resumes?|keeps?|sets?|says?|sees?|"
    r"expects?|predicts?|names?|picks?|likes?|backs?|bullish|bearish|is\s+bullish|is\s+bearish|"
    r"price\s+target|target|rating|analyst|analysts|upgraded|downgraded)\b"
)


def _name_pattern(name: str) -> str:
    return r"(?<![A-Za-z0-9])" + re.escape(name).replace(r"\ ", r"\s+") + r"(?![A-Za-z0-9])"


def _symbol_mentioned(title: str, ticker: str) -> bool:
    # Upper-case symbol as its own word ("NVDA", "$NVDA", "(NASDAQ:NVDA)").
    return re.search(r"(?<![A-Za-z0-9])\$?" + re.escape(ticker) + r"(?![A-Za-z0-9])", title) is not None


def title_is_about(title: str, ticker: str, extra_names=None) -> bool:
    """True when the headline names ``ticker``'s company (or symbol) as the
    subject, not only as the bank making a call about someone else.

    ``extra_names`` adds spellings from elsewhere (names_from_company on the
    ticker_sectors.company_name). Unknown tickers with no extra names are
    judged by the symbol alone.
    """
    if not title or not ticker:
        return False
    ticker = ticker.upper()
    if _symbol_mentioned(title, ticker):
        return True
    names = set(COMPANY_NAMES.get(ticker, [])) | {n.lower() for n in (extra_names or []) if n}
    seen = []  # spans already judged ("Goldman" inside "Goldman Sachs")
    for name in sorted(names, key=len, reverse=True):
        for m in re.finditer(_name_pattern(name), title, flags=re.IGNORECASE):
            if any(a <= m.start() and m.end() <= b for a, b in seen):
                continue
            seen.append((m.start(), m.end()))
            if ticker in ANALYST_FIRM_TICKERS:
                rest = title[m.end():]
                # Mentioned as the analyst ("Goldman Sachs raises Nvidia ...")?
                if re.match(_ANALYST_ACTION, rest, flags=re.IGNORECASE):
                    continue
                # "Nvidia upgraded at Goldman Sachs" / "... by JPMorgan".
                before = title[:m.start()].rstrip().lower()
                if re.search(r"\b(?:at|by|from|says|per|according to)$", before):
                    continue
            return True
    return False


def feed_says_about(article: dict, ticker: str, min_relevance: float = 0.5) -> bool:
    """Alpha Vantage's own judgement: ``ticker`` is the article's most
    relevant ticker and its relevance score is at least ``min_relevance``.
    Articles without ticker_sentiment are not trusted."""
    rows = article.get("ticker_sentiment") or []
    scores = {}
    for r in rows:
        try:
            scores[str(r.get("ticker", "")).upper()] = float(r.get("relevance_score") or 0)
        except (TypeError, ValueError):
            continue
    mine = scores.get(ticker.upper())
    if mine is None or mine < min_relevance:
        return False
    return mine >= max(scores.values())


def article_is_about(article: dict, ticker: str) -> bool:
    """Both checks must pass before an article is filed under ``ticker``."""
    return feed_says_about(article, ticker) and title_is_about(article.get("title", ""), ticker)


# ── Every source that takes its ticker from a news headline (2026-12-23) ──
#
# The 12-14 fix covered Alpha Vantage only. The same mistake can happen in
# any job that files an article under a ticker it asked the feed about
# (Finnhub company-news) or that picks a symbol out of a headline naming two
# stocks ("Morgan Stanley (MS) raises Apple (AAPL) target"). The helpers
# below are shared by those jobs at ingest and by the nightly read-only
# check in jobs/replay_check.py.

# verified_by values whose ticker comes from a headline, not from a feed
# field that names the stock.
HEADLINE_SOURCES = (
    "alphavantage", "benzinga_rss", "marketbeat_rss", "finnhub_news",
    "newsapi", "benzinga_web", "ai_parsed",
)

# Symbols written the way headlines write them: "(AAPL)", "(NASDAQ:AAPL)",
# "NYSE: AAPL", "$AAPL".
_EXPLICIT_SYMBOL = re.compile(
    r"\((?:(?:NYSE|NASDAQ|NASD|AMEX|NYSEARCA|OTC|TSX|LSE)\s*:\s*)?([A-Z]{1,5}(?:\.[A-Z])?)\)"
    r"|\b(?:NYSE|NASDAQ|NASD|AMEX|NYSEARCA)\s*:\s*([A-Z]{1,5}(?:\.[A-Z])?)\b"
    r"|(?<![A-Za-z0-9])\$([A-Z]{1,5})(?![A-Za-z0-9])"
)
# Parenthesised words that are not symbols.
_NOT_SYMBOLS = {"A", "I", "AI", "CEO", "CFO", "IPO", "ETF", "US", "USA", "UK", "EU", "PT",
                "EPS", "GDP", "FDA", "SEC", "FED", "Q1", "Q2", "Q3", "Q4", "NYSE", "NASDAQ"}


def explicit_symbols(title: str) -> list:
    """Symbols the headline writes out ("(AAPL)", "NASDAQ:AAPL", "$AAPL"),
    in order, without repeats."""
    out = []
    for m in _EXPLICIT_SYMBOL.finditer(title or ""):
        sym = next(g for g in m.groups() if g)
        if sym not in _NOT_SYMBOLS and sym not in out:
            out.append(sym)
    return out


def single_symbol_in_title(title: str):
    """The one symbol a headline writes out, or None when it writes none or
    more than one. A headline with two symbols is skipped at ingest: the
    first one is often the bank ("Morgan Stanley (MS) raises Apple (AAPL)")."""
    syms = explicit_symbols(title)
    return syms[0] if len(syms) == 1 else None


_NAME_SUFFIXES = re.compile(
    r"[,.]?\s+(?:inc|incorporated|corp|corporation|co|company|ltd|limited|plc|llc|lp|sa|nv|ag|se|"
    r"holdings?|group|class\s+[a-c]|the)\.?$", re.I)
_GENERIC_FIRST_WORDS = {"american", "first", "general", "united", "national", "international", "global",
                        "new", "the", "bank", "royal", "southern", "northern", "western", "eastern",
                        "pacific", "atlantic", "central", "capital", "public", "digital", "applied",
                        "advanced", "energy", "life", "health", "home", "great", "west", "east"}


def names_from_company(company_name: str) -> list:
    """Headline spellings of a company name: "NVIDIA Corporation" ->
    ["nvidia"]; "Walt Disney Co" -> ["walt disney", "walt"]. The first word
    alone is kept only when it is long and not a generic word."""
    if not company_name:
        return []
    n = re.sub(r"/[A-Za-z]{2,3}$", "", company_name.strip())  # "Progressive Corp/OH"
    for _ in range(3):
        n2 = _NAME_SUFFIXES.sub("", n).strip(" ,.")
        # "JPMorgan Chase & Co." -> "jpmorgan chase", not "jpmorgan chase &":
        # a dangling "&" swallowed the "& Co." that marks the bank as the
        # one making the call (row 605033, 2026-12-23).
        n2 = re.sub(r"\s*(?:&|\band)$", "", n2, flags=re.I).strip(" ,.")
        if n2 == n:
            break
        n = n2
    n = n.lower()
    if len(n) < 3:
        return []
    out = [n]
    first = n.split()[0]
    if first != n and len(first) >= 5 and first not in _GENERIC_FIRST_WORDS:
        out.append(first)
    return out


def headline_check(title: str, ticker: str, extra_names=None) -> str:
    """Nightly check verdict for a stored headline call:

      "ok"          the headline names the stock (symbol or company name)
      "other_stock" it does not, and it writes out another stock's symbol
      "not_named"   it names neither (weaker: maybe the name list is short)
    """
    if title_is_about(title, ticker, extra_names):
        return "ok"
    others = [s for s in explicit_symbols(title) if s != (ticker or "").upper()]
    return "other_stock" if others else "not_named"


def company_names_for(db, ticker: str, _cache: dict = None) -> list:
    """names_from_company of ticker_sectors.company_name, [] when unknown.
    Pass a dict as _cache to look each ticker up once per run."""
    t = (ticker or "").upper()
    if _cache is not None and t in _cache:
        return _cache[t]
    names = []
    try:
        from sqlalchemy import text as sql_text
        row = db.execute(sql_text("SELECT company_name FROM ticker_sectors WHERE ticker = :t"), {"t": t}).first()
        names = names_from_company(row[0]) if row and row[0] else []
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
    if _cache is not None:
        _cache[t] = names
    return names
