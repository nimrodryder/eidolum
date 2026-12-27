"""Free field checks on every batch of calls before an insert (no model calls).

Built from the 2026-12-23 check of the 2,900 "certain" YouTube calls. In a blind
hand read, 8 of 100 rows had a wrong field (mostly the window). A script pass
found 13 XRP targets stored 100x too high (the captions drop the decimal point:
"195" for $1.95), S&P 500 index levels stored as SPY targets, and SUI / FET / JOE
coin calls priced as the stock with the same ticker. Each check below catches
one of those.

    python3 scripts/preinsert_checks.py HOLDING.jsonl [--out flags.jsonl]

The CLI reads the holding file and checks each insert candidate. For the
transcript and the price on the publish date it uses a READ-ONLY DB session.
It writes one JSON line per flagged call and prints counts per flag. It never
writes to the DB.

read_stored_transcripts.py insert runs the same checks on every candidate.
Calls with a "block" flag are held back from the insert and listed in the
report, unless --allow-flagged is given.

Severity:
  block  the stored field is almost surely wrong; hold the call.
  warn   worth a glance; insert as usual.
  info   recorded for scoring (for example "no window stated by the speaker").
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Coin tickers that are also listed stocks. If they are not on the site's coin
# list, they get priced as the stock (SUI = Sun Communities, about $125).
COIN_STOCK_COLLISIONS = {"SUI", "FET", "JOE", "HYPE", "ONDO", "NEAR", "APT",
                         "SEI", "TAO", "RNDR", "IMX", "INJ", "JUP", "WIF"}
CRYPTO_WORDS = re.compile(
    r"\b(crypto|coin|coins|token|tokens|altcoin|altcoins|blockchain|on-?chain|"
    r"defi|memecoin|satoshi|layer ?(one|1|two|2)|staking|airdrop)\b", re.I)
# ETFs whose index is quoted at a fixed multiple: an index level stored as
# the ETF's target is about this many times the ETF's price.
INDEX_ETF_RATIO = {"SPY": 10, "QQQ": 41, "DIA": 100, "IWM": 10, "VOO": 11}
WINDOW_CAP_DAYS = 2000
NEAR_CHARS = 300

_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|grand|m|mm|million|"
                  r"b|billion|t|trillion)?\b", re.I)
_MULT = {"k": 1e3, "thousand": 1e3, "grand": 1e3, "m": 1e6, "mm": 1e6,
         "million": 1e6, "b": 1e9, "billion": 1e9, "t": 1e12, "trillion": 1e12}


def norm_text(s: str | None) -> str:
    s = html.unescape(s or "").lower()
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)   # "100,000" -> "100000"
    s = re.sub(r"[^\w$%.]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def numbers_in(text: str) -> list[float]:
    out = []
    for m in _NUM.finditer(text or ""):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        out.append(v * _MULT.get(unit, 1.0))
    return out


def said_with_magnitude(text: str, target: float) -> bool:
    """True if the target appears written with a thousands comma or a unit
    word ("10,000", "100k", "a million"), which captions do not invent."""
    raw = html.unescape(text or "")
    for m in re.finditer(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", raw):
        if abs(float(m.group(0).replace(",", "")) - target) <= 0.011 * target:
            return True
    for m in _NUM.finditer(raw):
        if m.group(2) and abs(numbers_in(m.group(0))[0] - target) <= 0.011 * target:
            return True
    return target >= 1e6 and re.search(r"\bmillion\b", raw, re.I) is not None


def suggest_scale(target: float, price: float, direction: str) -> float | None:
    """The power-of-ten rescale closest to the price, on the side the
    direction points to (0.75 rather than 0.075 for a bullish call at 0.227).
    A rescale within 1.5x of the price wins on either side: a spoken "two
    twenty-three" written 223 for XRP at 2.35 means 2.23, not 22.3."""
    near = None
    for k in range(-6, 7):
        if k == 0:
            continue
        v = target / (10 ** k)
        d = abs(math.log10(v / price))
        if d < math.log10(1.5) and (near is None or d < near[0]):
            near = (d, v)
    if near:
        return round(near[1], 6)
    best = None
    for k in range(-6, 7):
        if k == 0:
            continue
        v = target / (10 ** k)
        r = v / price
        if direction == "bullish" and r < 0.97 or direction == "bearish" and r > 1.03:
            continue
        d = abs(math.log10(r))
        if best is None or d < best[0]:
            best = (d, v)
    return round(best[1], 6) if best and best[0] < 1 else None


def _flag(code: str, severity: str, detail: str = "", **extra) -> dict:
    return {"code": code, "severity": severity, "detail": detail, **extra}


def check_call(call: dict, *, transcript: str | None, title: str | None = None,
               price: float | None = None, is_crypto=None) -> list[dict]:
    """Flags for one call. `call` uses the reader's fields: ticker, direction,
    price_target, timeframe_days, explicit_timeframe, verbatim_quote.
    `price` is the close on or just before the publish date, in the same
    (unadjusted) units the speaker uses. `is_crypto(ticker)` is the site's coin
    list; without it the coin check uses only the collision list."""
    flags: list[dict] = []
    ticker = (call.get("ticker") or "").upper().strip()
    direction = (call.get("direction") or "").lower()
    quote = call.get("verbatim_quote") or ""
    tq, tt = norm_text(quote), norm_text(transcript)

    # 1. Quote word for word, and the text around it.
    near = ""
    if not transcript:
        flags.append(_flag("no_transcript", "warn"))
    elif not tq or tq not in tt:
        flags.append(_flag("quote_not_verbatim", "block",
                           "quote not found word for word in the transcript"))
    else:
        i = tt.find(tq)
        near = tt[max(0, i - NEAR_CHARS): i + len(tq) + NEAR_CHARS]

    # 2. Coin priced as a stock.
    on_coin_list = bool(is_crypto and is_crypto(ticker))
    if not on_coin_list and ticker in COIN_STOCK_COLLISIONS:
        ctx = " ".join([quote, near, title or ""])
        if CRYPTO_WORDS.search(ctx) or is_crypto is None:
            flags.append(_flag("coin_priced_as_stock", "block",
                               f"{ticker} talked about as a coin but not on the coin list"))

    # 3. Target against the price and the words.
    try:
        target = float(call.get("price_target")) if call.get("price_target") is not None else None
    except (TypeError, ValueError):
        target = None
    if target is not None and target <= 0:
        target = None
    if target is not None and price:
        ratio = target / price
        etf = INDEX_ETF_RATIO.get(ticker)
        if etf and 0.6 * etf <= ratio <= 1.6 * etf:
            flags.append(_flag("index_level_as_etf", "block",
                               f"{ticker} target {target:g} looks like the index level",
                               suggested=round(target / etf, 2)))
        elif ratio >= 50 or ratio <= 0.02:
            if said_with_magnitude(quote + " " + near, target):
                # "$10,000 per SOL", "a million": the speaker said that number.
                flags.append(_flag("target_far", "warn", f"x{ratio:.3g} the price, said as such"))
            else:
                flags.append(_flag("target_scale", "block",
                                   f"target {target:g} vs price {price:g} (x{ratio:.3g}); "
                                   "decimal point or thousands probably lost",
                                   suggested=suggest_scale(target, price, direction)))
        elif ratio >= 5 or ratio <= 0.2:
            flags.append(_flag("target_far", "warn", f"x{ratio:.3g} the price"))
        if direction == "bullish" and ratio < 0.97 or direction == "bearish" and ratio > 1.03:
            flags.append(_flag("target_wrong_side", "warn",
                               f"{direction} target {target:g} vs price {price:g}"))
    if target is not None and near:
        nums = numbers_in(near)
        if not any(abs(n - target) <= 0.011 * target for n in nums):
            flags.append(_flag("target_not_in_text", "warn",
                               f"{target:g} not said in the quote or nearby"))
    if target is not None and not price:
        flags.append(_flag("no_price", "warn", "no price on the publish date"))

    # 4. Window: stated by the speaker, the reader's default, or the cap.
    days = call.get("timeframe_days")
    if not call.get("explicit_timeframe"):
        flags.append(_flag("window_not_stated", "info",
                           "speaker gave no window; store 'no date stated', not the default"))
    if isinstance(days, (int, float)) and days >= WINDOW_CAP_DAYS:
        flags.append(_flag("window_capped", "warn",
                           f"{int(days)} days: the cap, the speaker may have said longer"))
    return flags


def blocking(flags: list[dict]) -> bool:
    return any(f["severity"] == "block" for f in flags)


# ---- DB helpers (read-only) -------------------------------------------------

def close_on(db, ticker: str, day: date, crypto: bool) -> float | None:
    """Last close on or up to 7 days before `day`, in the units of that day.
    price_bars is split-adjusted, so multiply back by later splits."""
    from sqlalchemy import text as sql
    d0 = day - timedelta(days=7)
    if crypto:
        from services.price_fetch import crypto_table_symbol
        r = db.execute(sql(
            "SELECT close FROM fmp_crypto_prices WHERE symbol = :s AND date <= :d "
            "AND date >= :d0 AND close > 0 ORDER BY date DESC LIMIT 1"),
            {"s": crypto_table_symbol(ticker), "d": day, "d0": d0}).fetchone()
        return float(r[0]) if r else None
    r = db.execute(sql(
        "SELECT close FROM price_bars WHERE ticker = :t AND bar_date <= :d "
        "AND bar_date >= :d0 AND close > 0 ORDER BY bar_date DESC LIMIT 1"),
        {"t": ticker, "d": day, "d0": d0}).fetchone()
    if not r:
        return None
    factor = 1.0
    for num, den in db.execute(sql(
            "SELECT numerator, denominator FROM fmp_splits WHERE symbol = :t AND date > :d"),
            {"t": ticker, "d": day}).fetchall():
        if num and den:
            factor *= float(num) / float(den)
    return float(r[0]) * factor


def check_video(db, row: dict, candidates: list[dict], *, transcript: str,
                title: str | None, publish: date | datetime | None) -> list[list[dict]]:
    from crypto_prices import is_crypto
    day = publish.date() if isinstance(publish, datetime) else publish
    out = []
    for p in candidates:
        t = (p.get("ticker") or "").upper()
        price = None
        if day and t:
            try:
                price = close_on(db, t, day, is_crypto(t))
            except Exception as e:  # a missing table must not stop the batch
                print(f"[preinsert_checks] price lookup failed for {t}: {e}", flush=True)
        out.append(check_call(p, transcript=transcript, title=title, price=price,
                              is_crypto=is_crypto))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("holding")
    ap.add_argument("--out", default="")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    from sqlalchemy import text as sql
    from scripts import read_stored_transcripts as rsr
    rows = rsr._load_holding(a.holding)
    if a.limit:
        rows = rows[:a.limit]
    db = rsr._session(rsr._engine())
    counts, n_calls, n_block = Counter(), 0, 0
    out = open(a.out, "w", encoding="utf-8") if a.out else None
    for r in rows:
        cands = rsr.insert_candidates(r.get("predictions"))
        if not cands:
            continue
        meta = db.execute(sql(
            "SELECT v.title, v.publish_date, t.transcript_text FROM youtube_videos v "
            "JOIN video_transcripts t ON t.video_id = v.youtube_video_id "
            "WHERE v.youtube_video_id = :v LIMIT 1"), {"v": r["video_id"]}).fetchone()
        title, pub, text = meta if meta else (None, None, None)
        for p, flags in zip(cands, check_video(db, r, cands, transcript=text,
                                                title=title, publish=pub)):
            n_calls += 1
            n_block += blocking(flags)
            for f in flags:
                counts[f["code"]] += 1
            if out and flags:
                out.write(json.dumps({"video_id": r["video_id"], "ticker": p.get("ticker"),
                                      "quote": (p.get("verbatim_quote") or "")[:200],
                                      "flags": flags}) + "\n")
    db.close()
    if out:
        out.close()
    print(json.dumps({"calls": n_calls, "held_back_block": n_block,
                      "flags": dict(counts.most_common())}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
