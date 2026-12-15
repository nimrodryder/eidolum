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
    r"(?:'s\s+|\s+)(?:analysts?\s+|strategists?\s+|research\s+)?"
    r"(?:upgrades?|downgrades?|raises?|lifts?|hikes?|boosts?|cuts?|lowers?|trims?|"
    r"reiterates?|maintains?|initiates?|starts?|resumes?|keeps?|sets?|says?|sees?|"
    r"expects?|predicts?|names?|picks?|likes?|backs?|bullish|bearish|is\s+bullish|is\s+bearish|"
    r"price\s+target|target|rating|analyst|analysts|upgraded|downgraded)\b"
)


def _name_pattern(name: str) -> str:
    return r"(?<![A-Za-z0-9])" + re.escape(name).replace(r"\ ", r"\s+") + r"(?![A-Za-z0-9])"


def _symbol_mentioned(title: str, ticker: str) -> bool:
    # Upper-case symbol as its own word ("NVDA", "$NVDA", "(NASDAQ:NVDA)").
    return re.search(r"(?<![A-Za-z0-9])\$?" + re.escape(ticker) + r"(?![A-Za-z0-9])", title) is not None


def title_is_about(title: str, ticker: str) -> bool:
    """True when the headline names ``ticker``'s company (or symbol) as the
    subject, not only as the bank making a call about someone else.

    Unknown tickers (not in COMPANY_NAMES) are judged by the symbol alone.
    """
    if not title or not ticker:
        return False
    ticker = ticker.upper()
    if _symbol_mentioned(title, ticker):
        return True
    seen = []  # spans already judged ("Goldman" inside "Goldman Sachs")
    for name in sorted(COMPANY_NAMES.get(ticker, []), key=len, reverse=True):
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
