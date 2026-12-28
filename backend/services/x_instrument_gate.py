"""X instrument gate: hold an X call whose symbol is a coin, token, futures
contract or commodity that would be priced as the stock with the same letters.

Why (check 3, 2026-12-23): X rows are priced by their ticker. When the ticker
is not on the site's coin list (crypto_prices.CRYPTO_TICKERS), the evaluator
prices it as the US stock with the same symbol:

    631905 $FET  Fetch.ai token at $0.205   priced as Forum Energy, $52.96
    632595 $H    a token at $0.62           priced as Hyatt, $193.72
    633584 $ES   S&P futures at 7570        priced as Eversource, $69.88

A verdict built that way is about a different instrument, so it is wrong
whatever the market did.

What this module does: ``check_x_instrument`` reads the post, the stored
target and, when the caller has it, the stock's close on the post date, and
returns ``hold=True`` with a reason when the call is about another
instrument. ``x_scraper._insert_prediction`` then stores the row hidden
(``is_ambiguous_symbol``) and unscored (``evaluation_deferred``, reason
``other_instrument``), so it is kept for audit but never priced as the stock.

Signals (each is a plain text or number test, no model):

  pair      the symbol written as a trading pair or contract: FET/USDT,
            FETUSDT, FET-PERP, /ES, ES_F, ES1!, ESZ6. Holds on its own.
  scale     the price levels the author writes (entry, current price,
            targets, stored target) sit far from the stock's price:
            under 0.1x or over 10x the close. Holds when backed by a word
            signal, or on its own when it is extreme (under 0.02x or over
            50x) and two or more written levels agree.
  coin      crypto words (token, altcoin, TGE, FDV, airdrop, USDT, leverage
            "10x" style signals) or coin-style prices with 4+ decimals.
  futures   a futures root (ES, NQ, CL, GC...) with futures words
            (futures, e-mini, points, handles, contract).
  commodity a ticker that is also a commodity word on X (GOLD = gold,
            WTI = crude oil, SLV...) with that word in the post.

Without a stock price (no bar yet), only "pair", or "coin" on a symbol known
to collide with a stock, or "futures" on a futures root, can hold a call.

Precision first: when in doubt the call passes, as before. A coin on the
coin list is never held here: it is already priced as the coin.

Kill switch: X_INSTRUMENT_GATE=off (default on) in jobs/x_scraper.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

try:  # the coin list lives with the coin price code
    from crypto_prices import CRYPTO_TICKERS as _COIN_LIST
except Exception:  # pragma: no cover - import guard for scripts
    _COIN_LIST = {}

REASON = "other_instrument"

# Coin symbols that are also listed US stocks. Not on the site's coin list,
# so an X call on them is priced as the stock. From check 3, PR 232's list
# and the X export of 2026-12-23 (5,072 rows).
COIN_STOCK_COLLISIONS = frozenset({
    "SUI", "FET", "JOE", "ONDO", "SEI", "RNDR", "IMX", "INJ", "JUP",
    "H", "ACH", "ARI", "LIT", "BEAT", "MMT", "ZK", "ROBO", "BIO", "FORM",
    "EDEN", "LAB", "ENA", "TIA", "STX", "KAS", "RUNE", "GRT", "MANA",
    "AXS", "FLOW", "ICP", "VET", "EGLD", "XTZ", "AAVE", "COMP", "CRV",
    "MKR", "SNX", "LDO", "PYTH", "W", "ZRO", "STRK", "BLUR", "MEME",
    "ORDI", "PENDLE", "GMX", "CAKE", "RAY", "BONK", "FLOKI", "TRUMP",
    "VIRTUAL", "AI", "ASI", "AERO", "MOVE", "ME", "PENGU", "S", "IP",
    "KAITO", "ANIME", "BERA", "RED", "NIL", "OM", "XCN", "PI", "WLD",
    "TON", "KAVA", "ROSE", "ZEC", "DASH", "XMR", "ETC", "QNT", "GALA",
    "CHZ", "ENJ", "BAT", "ZIL", "ONE", "CELO", "HNT", "AR", "AKT", "OCEAN",
})

# Futures roots on X. The ones that are also stock symbols are the danger:
# ES Eversource, CL Colgate, NG NovaGold, HG Hamilton Insurance, SI, GC...
FUTURES_ROOTS = frozenset({
    "ES", "NQ", "YM", "RTY", "MES", "MNQ", "MYM", "M2K", "CL", "MCL", "QM",
    "GC", "MGC", "SI", "SIL", "HG", "PL", "PA", "NG", "HO", "RB", "ZB",
    "ZN", "ZF", "ZT", "UB", "ZC", "ZS", "ZW", "ZL", "ZM", "KC", "CT", "SB",
    "CC", "LE", "HE", "GF", "VX", "DX", "BTC", "ETH", "MBT", "MET",
})

# Tickers that X authors use for a commodity or index, mapped to the words
# that show it. GOLD is Barrick's symbol; WTI is W&T Offshore.
COMMODITY_TICKERS = {
    "GOLD": re.compile(r"\b(gold|xau|xauusd|ounce|oz)\b", re.I),
    "WTI": re.compile(r"\b(crude|oil|barrel|bbl|brent|opec)\b", re.I),
    "OIL": re.compile(r"\b(crude|barrel|bbl|brent|opec)\b", re.I),
    "SILVER": re.compile(r"\b(silver|xag|ounce|oz)\b", re.I),
}

# Spot crypto ETFs priced as the fund: a post quoting the coin's own price
# ("$73,000 area") on them is about the coin.
COIN_ETFS = frozenset({"IBIT", "FBTC", "GBTC", "BITB", "ARKB", "BITO", "ETHA",
                       "FETH", "ETHE", "BTCO", "HODL", "EZBC", "BRRR"})

_CRYPTO_WORDS = re.compile(
    r"(?<!\$)\b(crypto|cryptos|coin|coins|token|tokens|altcoin|altcoins|alts|"
    r"memecoin|memecoins|meme ?coin|blockchain|on-?chain|defi|dex|tge|fdv|"
    r"airdrop|staking|layer ?(?:one|1|two|2)|satoshi|sats|"
    r"binance|bybit|okx|bitget|kucoin|mexc|usdt|usdc|"
    r"perp|perps|perpetual|perpetuals|liquidation price|"
    r"bitcoin|btc|ethereum|solana|altseason)\b"
    r"|#(?:crypto|altcoins?|memecoins?|bitcoin|defi)\b"
    r"|\bleverage\s*[:\-]?\s*(?:cross\s*)?\(?\d{1,3}\s*[x×х]"
    r"|\bcross\s*\(?\d{1,3}\s*[x×х]|\b\d{1,3}\s*[x×]\s+leverage\b", re.I)
# Stocks that live off crypto: coin words in their posts are normal.
CRYPTO_PROXY_STOCKS = frozenset({
    "COIN", "MSTR", "HOOD", "MARA", "RIOT", "CLSK", "HUT", "CIFR", "BTDR",
    "IREN", "WULF", "CORZ", "GLXY", "CRCL", "BITF", "HIVE", "BMNR", "SBET",
    "BTBT", "CAN", "SMLR", "XYZ", "SQ", "PYPL", "GME", "TSLA", "NVDA",
    "AMD", "EXOD", "BKKT", "APLD", "GREE", "SOS", "ARBK", "DJT"})
_FUTURES_WORDS = re.compile(
    r"\b(futures|e-?mini|contracts?|handles?|pts|points?|ticks?|"
    r"globex|overnight session|rth)\b|\d\s?pts?\b", re.I)
_COIN_STYLE_PRICE = re.compile(r"(?<![\d.])0\.\d{4,}|(?<![\d.])\d\.\d{4,}")

# Words after a number that make it NOT a price level of the instrument.
_NOT_LEVEL_AFTER = re.compile(
    r"\s*(%|x\b|k\b|m\b|mm\b|b\b|bn\b|t\b|tn\b|thousand|million|billion|"
    r"trillion|shares?|eps|revenue|rev\b|market cap|mcap|cap\b|fdv|"
    r"supply|users|employees|units|years?|yrs?|months?|days?|weeks?|"
    r"hours?|min|pt\b|pts\b|points?|[cp]\b|calls?\b|puts?\b|dte)", re.I)
_LEVEL_KEY = (r"(?:entry|entries|cmp|current(?:ly)?(?: price)?|price|"
              r"target(?:s)?(?: \d)?|tp ?\d?|pt|support|resistance|"
              r"stop ?loss|sl|invalidation|reclaim(?:ing|ed)?|level|zone|"
              r"high|low|trades?(?: at)?|trading(?: at)?|at|to|towards?|"
              r"from|above|below|under|over|near|around)")
_LEVEL_RE = re.compile(
    rf"(?:\${{1}}|\b{_LEVEL_KEY}\s*[:=\-–>]*\s*\$?)"
    r"(?<![+\-−\d])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)", re.I)


# A target written in another currency ("pt 409 DKK", "117€", "£12.40")
# is measured against a price in the ticker's own (usually dollar) listing,
# which gives a wrong verdict. Found 2026-12-28 on the first free-tool scan
# (NVO 786378 "409 DKK", HAG 786384 "117€"). Such a call is held for review.
_CUR_AFTER = r"(?:dkk|sek|nok|chf|eur|euros?|gbp|gbx|jpy|inr|cad|aud|hkd|cny|rmb|kr\.?|€|£|¥|₹)"
_CUR_BEFORE = r"(?:€|£|¥|₹|hk\$|c\$|a\$|dkk|sek|nok|chf|eur|gbp|jpy|inr|cad|aud|hkd|kr\.?)"
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)"
_FOREIGN_AMOUNT = re.compile(
    rf"(?<![\w$]){_CUR_BEFORE}\s?{_NUM}|(?<![\d.,$]){_NUM}\s?{_CUR_AFTER}(?![a-z])", re.I)


def foreign_currency_amounts(body: str) -> list[float]:
    """Numbers in ``body`` written with a non-dollar currency mark."""
    out = []
    for m in _FOREIGN_AMOUNT.finditer(body or ""):
        v = _to_float(m.group(1) or m.group(2))
        if v is not None:
            out.append(v)
    return out


@dataclass
class GateResult:
    hold: bool
    reason: str | None = None
    signals: list[str] = field(default_factory=list)
    detail: str = ""

    def as_dict(self) -> dict:
        return {"hold": self.hold, "reason": self.reason,
                "signals": self.signals, "detail": self.detail}


def _to_float(tok: str) -> float | None:
    s = tok.strip()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"\d+,\d{1,2}", s):        # European decimal "6,77"
        s = s.replace(",", ".")
    elif "," in s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if 0 < v < 1_000_000 else None


def price_levels(body: str) -> list[float]:
    """Price levels the author writes for the instrument: "$0.2050",
    "Entry: 1.54", "target 7570". Skips money amounts, percents, counts,
    option strikes and P&L ("+$10,500")."""
    out: list[float] = []
    text = body or ""
    for m in _LEVEL_RE.finditer(text):
        start = m.start(1)
        prev = text[max(0, start - 2):start]
        if re.search(r"[+\-−]\$?$", prev) and "$" in m.group(0)[:2]:
            continue                             # "+$10,500" P&L
        after = text[m.end(1):m.end(1) + 14]
        if _NOT_LEVEL_AFTER.match(after):
            continue
        if re.match(r"\s*/\s*\d", after) or re.match(r"/\d", after):
            continue                             # dates like 6/4
        v = _to_float(m.group(1))
        if v is not None:
            out.append(v)
    return out


def _symbol_pair(ticker: str, body: str) -> bool:
    t = re.escape(ticker)
    pats = [
        rf"\b{t}\s?[/-]\s?(usdt|usdc|usd|busd|perp|btc|eth)\b",
        rf"\b{t}(usdt|usdc|busd|perp)\b",
        rf"\${t}\s?/\s?usdt\b",
    ]
    if ticker in FUTURES_ROOTS:
        pats += [rf"(?<![\w$])/{t}\b", rf"\b{t}_?f\b", rf"\b{t}1!",
                 rf"\b{t}[fghjkmnquvxz]\d{{1,2}}\b"]
    return any(re.search(p, body, re.I) for p in pats)


def check_x_instrument(ticker: str, body: str, target_price=None,
                       stock_price: float | None = None) -> GateResult:
    """Decide if an X call on ``ticker`` is about another instrument than
    the stock with that symbol. ``stock_price`` is the stock's close near
    the post date (None when unknown)."""
    t = (ticker or "").upper().strip().lstrip("$")
    text = body or ""
    if not _COIN_LIST:
        # crypto_prices did not import: without the coin list BTC/ETH calls
        # would be held. Pass everything (fail-open) and say why.
        return GateResult(False, detail="coin list unavailable; gate passes everything")
    if not t or t in _COIN_LIST:
        return GateResult(False, detail="on coin list or no ticker")

    signals: list[str] = []
    if _symbol_pair(t, text):
        signals.append("pair")
        return GateResult(True, REASON, signals, f"{t} written as a pair or contract")

    try:
        _tp = float(target_price) if target_price is not None else None
    except (TypeError, ValueError):
        _tp = None
    foreign = foreign_currency_amounts(text)
    if _tp and _tp > 0 and any(abs(a - _tp) <= max(0.01, 0.005 * _tp) for a in foreign):
        signals.append("foreign_currency_target")
        return GateResult(True, REASON, signals,
                          f"target {_tp:g} is written in another currency than the {t} listing")

    coin_words = bool(_CRYPTO_WORDS.search(text))
    coin_style = bool(_COIN_STYLE_PRICE.search(text))
    if coin_words:
        signals.append("coin_words")
    if coin_style:
        signals.append("coin_style_price")
    fut = t in FUTURES_ROOTS and bool(_FUTURES_WORDS.search(text))
    if fut:
        signals.append("futures_words")
    com_re = COMMODITY_TICKERS.get(t)
    commodity = bool(com_re and com_re.search(text))
    if commodity:
        signals.append("commodity_words")

    levels = price_levels(text)
    try:
        tp = float(target_price) if target_price is not None else None
    except (TypeError, ValueError):
        tp = None
    if tp is not None and tp <= 0:
        tp = None

    proxy = t in CRYPTO_PROXY_STOCKS
    coin_ctx = (coin_words or coin_style) and not proxy
    word_backed = coin_ctx and t in COIN_STOCK_COLLISIONS
    if stock_price and stock_price > 0:
        rel = [lv / stock_price for lv in levels]
        tr = tp / stock_price if tp is not None else None
        close = (tr is not None and 0.67 <= tr <= 1.5) or any(0.67 <= r <= 1.5 for r in rel)
        loose = (tr is not None and 0.2 <= tr <= 5) or any(0.5 <= r <= 2 for r in rel)
        if word_backed and not close:
            # A symbol known to be a coin, talked about as a coin, with no
            # number near the stock's price: the post is about the coin.
            return GateResult(True, REASON, signals,
                              f"{t} talked about as a coin, no level near the stock price {stock_price:g}")
        if loose:
            # The stored target or a written level is on the stock's scale
            # ("$DVLT trading around $0.6066"): the post is about the stock.
            return GateResult(False, None, signals, "a level is on the stock scale")
        cands = levels + ([tp] if tp is not None else [])
        if cands:
            rs = sorted(c / stock_price for c in cands)
            n = len(rs)
            med = rs[n // 2] if n % 2 else (rs[n // 2 - 1] * rs[n // 2]) ** 0.5
            if med < 0.1 or med > 10:
                signals.append(f"scale x{med:.3g}")
                backed = ((coin_words and not proxy) or (coin_style and med < 0.1)
                          or fut or commodity or t in COIN_STOCK_COLLISIONS
                          or t in COIN_ETFS or t in FUTURES_ROOTS)
                if backed:
                    return GateResult(True, REASON, signals,
                                      f"levels x{med:.3g} the {t} stock price {stock_price:g}")
            return GateResult(False, None, signals, "")
    if word_backed:
        return GateResult(True, REASON, signals, f"{t} talked about as a coin")
    if fut:
        return GateResult(True, REASON, signals, f"{t} talked about as futures")
    return GateResult(False, None, signals, "")
