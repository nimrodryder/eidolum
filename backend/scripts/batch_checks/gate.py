"""One fixed set of checks for every new batch of calls (YouTube, X, re-reads).

Files in, files out. It never writes to the database and never changes the
site. A held call is kept with its reasons; nothing is deleted.

    python3 -m scripts.batch_checks.gate run   --calls calls.jsonl --config gate_config.json --out DIR
    python3 -m scripts.batch_checks.gate score --out DIR --labels DIR/sample_labels.csv

`run` writes to DIR:
  decisions.jsonl   one line per call: status, group, flags, reasons, repeat_of
  held.csv          every held call and why
  manifest.json     the batch frame: inputs, hashes, counts, config, seed
  sample_kept.csv   blind sample of site candidates (no verdicts, no flags)
  sample_held.csv   blind sample of held calls
  sample_labels.csv empty label sheet for the two samples (fill kind_ok, fields_ok)
  report.md         the short report: what passed, what was held and why

`score` reads the filled label sheet (kind_ok, fields_ok, error_kind) and
appends a round to rounds.jsonl. The bar is zero errors: any error ->
name its kind, `sweep` the whole batch for that kind (recorded), then
`resample` a fresh sample (rows read before are left out). The batch passes
only when a round of 100 has no error and every kind found earlier was swept.
A clean round is reported as "no error found in 100 (up to about 3.6%
possible)", never as 100%.

Rule for every model stage and every hand read (2026-12-23): a call is judged
with the whole video, because the frame can be said far from the quote ("10
stocks that will win next year" at the start, "Apple will grow" at the end).
For X: the whole post and its thread. Stages with `require_context` hold any
verdict that was not made on the whole source; the words that gave the date or
the frame, and where they were said, are kept on the call.

Layers, in order:
  1. free checks on every call (no model): quote, date, coin/stock, target
     scale, side of price, window, price on the date
  2. model stages, read from verdict files that the judges already write
     (is it a forecast; which group; field check; rescue). Each stage is a
     config entry, so a stage still being measured can be swapped or removed
     without code changes.
  3. one call per person, stock, direction and month; already on the site
  4. batch checks: channel share, pass-rate jump against earlier batches,
     blind samples with a recorded seed
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import math
import os
import random
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from scripts import preinsert_checks as pic  # noqa: E402

# Whole transcripts in one CSV cell are far over the default 128 KB limit.
csv.field_size_limit(min(sys.maxsize, 2 ** 31 - 1))

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "gate_config.json")
STATUS_HELD, STATUS_PASSED = "held", "passed"


# ---- small helpers -----------------------------------------------------------

def read_jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_csv(path: str) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def read_rows(path: str) -> list[dict]:
    return read_csv(path) if path.lower().endswith(".csv") else read_jsonl(path)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def to_day(v) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        return None


def to_float(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def to_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "y", "t")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - r) / d), min(1.0, (c + r) / d))


def norm_dir(v) -> str:
    s = (v or "").strip().lower()
    return {"b": "", "bull": "bullish", "up": "bullish", "long": "bullish",
            "bear": "bearish", "down": "bearish", "short": "bearish"}.get(s, s)


# ---- context: source text, prices, coins, what is on the site -----------------

class Prices:
    """Close on or up to `lookback` days before a date, from a CSV with
    ticker,date,close in the units the speaker uses (not split-adjusted)."""

    def __init__(self, rows: list[dict] | None = None, lookback: int = 7):
        self.lookback = lookback
        self.by_ticker: dict[str, tuple[list[date], list[float]]] = {}
        tmp: dict[str, list[tuple[date, float]]] = defaultdict(list)
        for r in rows or []:
            d, c = to_day(r.get("date")), to_float(r.get("close"))
            if d and c and c > 0:
                tmp[(r.get("ticker") or "").upper()].append((d, c))
        for t, pts in tmp.items():
            pts.sort()
            self.by_ticker[t] = ([p[0] for p in pts], [p[1] for p in pts])

    def close_on(self, ticker: str, day: date | None) -> float | None:
        if not day:
            return None
        pts = self.by_ticker.get((ticker or "").upper())
        if not pts:
            return None
        i = bisect_right(pts[0], day) - 1
        if i < 0 or pts[0][i] < day - timedelta(days=self.lookback):
            return None
        return pts[1][i]


class Context:
    def __init__(self, sources: dict[str, dict] | None = None, prices: Prices | None = None,
                 coins: set[str] | None = None, on_site: list[dict] | None = None):
        self.sources = sources or {}
        self.prices = prices or Prices()
        self.coins = coins
        self.on_site: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for r in on_site or []:
            self.on_site[(str(r.get("source_id") or r.get("video_id") or ""),
                          (r.get("ticker") or "").upper())].append(r)

    def is_crypto(self, ticker: str) -> bool:
        return bool(self.coins) and (ticker or "").upper() in self.coins

    @classmethod
    def from_files(cls, sources: str = "", prices: str = "", coins: str = "",
                   on_site: str = "") -> "Context":
        src = {}
        if sources:
            for r in read_rows(sources):
                sid = str(r.get("source_id") or r.get("video_id") or r.get("post_id") or "")
                src[sid] = {"text": r.get("text") or r.get("transcript_text") or "",
                            "title": r.get("title") or "",
                            "publish_date": r.get("publish_date")}
        coin_set = None
        if coins:
            with open(coins, encoding="utf-8") as f:
                coin_set = {ln.strip().upper() for ln in f if ln.strip() and not ln.startswith("#")}
        return cls(src, Prices(read_rows(prices)) if prices else Prices(), coin_set,
                   read_rows(on_site) if on_site else [])


# ---- layer 1: free checks on one call ---------------------------------------

def range_target(call: dict, wide_ratio: float) -> tuple[float | None, list[dict]]:
    """Owner's rule (2026-12-23): a range counts as its middle number, the full
    range is always kept and shown, and a very wide range gets no score. The
    'very wide' limit is still being tested, so it is a config number."""
    lo, hi = to_float(call.get("target_low")), to_float(call.get("target_high"))
    if not lo or not hi or lo <= 0 or hi <= 0:
        return None, []
    lo, hi = min(lo, hi), max(lo, hi)
    mid = (lo + hi) / 2
    flags = [pic._flag("range_target", "mark", f"{lo:g}-{hi:g}, scored at {mid:g}")]
    if hi / lo > wide_ratio:
        # Owner's rule (definition v1.14 C21, 12:57 UTC): a very wide range
        # gets points on the direction only; the range is kept, no target used.
        flags.append(pic._flag("range_very_wide", "mark",
                               f"{lo:g}-{hi:g} wider than x{wide_ratio:g}: direction only"))
    return mid, flags


# A time is said but gives no end date ("soon", "long term", "eventually").
VAGUE_TIME = re.compile(
    r"\b(?:very )?soon\b|\b(?:long|short|near|mid|medium)[- ]term\b|\beventually\b|"
    r"\bsomeday\b|\bsome day\b|\bdown the (?:road|line)\b|\bin the (?:near |coming |distant )?future\b|"
    r"\bover time\b|\b(?:next|coming|few|several|couple(?: of)?) (?:few |several |couple (?:of )?)?"
    r"(?:days|weeks|months|quarters|years)\b|"
    r"\bat some point\b|\bone day\b|\bsooner or later\b|\bin a (?:few|couple)\b|\bthis cycle\b|"
    r"\bnext (?:bull|bear) (?:run|market|cycle)\b|\bbefore long\b|\bshortly\b|\bquick(?:ly)?\b|"
    r"\bultimately\b|\blonger[- ]term\b|\bany day now\b|\bwho knows\b|\bmatter of time\b", re.I)
# A year that only sits in a calculation ("2026 sales") is not the target's
# time (definition v1.13 C19, his 12:52 UTC).
_CALC = (r"\s+(?:sales|earnings|eps|revenues?|estimates?|guidance|ebitda|fcf|free cash|net income|"
         r"profits?|margins?|numbers|results|multiple|p/?e)\b")
CALC_YEAR = re.compile(rf"\b20[0-4]\d{_CALC}", re.I)
# A period or date that gives an end date without guessing.
_NUM = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|twelve|eighteen|twenty)"
CLEAR_TIME = re.compile(
    rf"\b{_NUM}(?:[- ]to[- ]{_NUM})?[- ](?:day|week|month|year|quarter)s?\b|\b20[0-4]\d\b(?!{_CALC})|"
    r"\b(?:this |next |(?:by )?(?:the )?end of (?:the |this |next )?)(?:year|quarter|month|week)\b|"
    rf"\b(?:a|{_NUM}) (?:day|week|month|quarter|year)s? or (?:so|{_NUM})\b|"
    r"\b(?:first|second|third|fourth) quarter\b|\b(?:monday|tuesday|wednesday|thursday|friday)\b|"
    r"\b(?:into|by|this|next) (?:the )?(?:summer|winter|spring|fall|christmas)\b|"
    r"\bq[1-4]\b|\b(?:january|february|march|april|june|july|august|september|october|november|december)\b|"
    r"\byear[- ]end\b|\btomorrow\b", re.I)
SCENARIO_WORDS = re.compile(
    r"\b(?:bear|bull|base|worst|best|downside|upside)[- ](?:case|scenario)\b|"
    r"\bif (?:it|things|everything) goes? (?:badly|well|wrong|right)\b|\b(?:pessimistic|optimistic)\b", re.I)
# A stated chance: "70% chance", "80 percent probability", "90% sure".
CHANCE = re.compile(r"\b(\d{1,3})\s?(?:%|percent)\s+(?:chance|probability|odds|likely|sure|certain)\b", re.I)
HYPE_ZERO = re.compile(r"\bgo(?:ing|es)? to zero\b|\bworth (?:absolutely )?nothing\b", re.I)
COMPARISON = re.compile(
    r"\b(?:beat|outperform|underperform|lag)s?\b(?:ing)?\s+(?:the\s+)?(?:market|s&p|s&p\s*500|spy|nasdaq|qqq|index|dow)\b|"
    r"\b(?:out|under)perform(?:s|ing)?\b|\b(?:more|less) than (?:the\s+)?(?:market|s&p|nasdaq|index|spy|qqq)\b", re.I)
MAGNITUDE = re.compile(r"\b(?:million|billion|trillion|thousand|grand)\b|\b\d+(?:\.\d+)?\s?[kKmM]\b|"
                       r"\d{1,3}(?:,\d{3})+", re.I)


def scale_hint(target, price, quote_text: str = "") -> float | None:
    """A power-of-ten rescale of `target` (x10^-3..10^3) within 1.5x of `price`,
    when the quote has no magnitude word; else None. A hint for the reader only."""
    if not target or not price or target <= 0 or price <= 0 or MAGNITUDE.search(quote_text or ""):
        return None
    # Spoken shorthand gives digits like 223 or 10874; a round far target
    # (1,000,000, 2,500, 10) is far more often a real bold call than a lost
    # decimal, so it gets no hint (12-27 rerun: 10 of 48 hints were BTC 1M).
    if len(str(int(round(target * 1e6))).strip("0")) < 3:
        return None
    best = None
    for k in (-3, -2, -1, 1, 2, 3):
        v = target / (10 ** k)
        d = abs(math.log10(v / price))
        if d < math.log10(1.5) and (best is None or d < best[0]):
            best = (d, v)
    return round(best[1], 6) if best else None


# A generated label in place of the spoken sentence ("Chip Stock Investor:
# Bullish on QCOM"), as the April-June readers stored 5,159 live rows.
LABEL_QUOTE = re.compile(r"^\s*[^:\n]{1,80}:\s*(?:bullish|bearish|neutral|long|short)\s+on\s+\S+", re.I)
SOMETIME = re.compile(r"\bsome ?time\b|\bat (?:some|one) point\b", re.I)
SOFT_WORDS = re.compile(r"\b(?:most |very |more than |quite )?(?:probably|likely)\b", re.I)
OUT_WORDS = None          # set from the words file; None = no "out" word check
UNDECIDED_WORDS = None    # his "held_undecided" class: aside, no points, no group's percent
WORDS_INFO: dict = {}
WORDS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "words.json")


def _phrase_regex(phrases: list[str]):
    alts = []
    for ph in phrases:
        ph = re.sub(r"\(.*?\)", "", ph)
        if "said as a number" in ph:      # stated chances are matched by CHANCE below
            continue
        for part in ph.split("/"):
            part = part.strip()
            if part:
                rx = r"\s+".join(re.escape(w).replace("'", "['’]?") for w in part.split())
                # spoken forms: "it's" / "it is", "I'm" / "I am", "that's" / "that is"
                rx = re.sub(r"\b(it|that)\['’\]\?s\b", r"\1(?:['’]?s|\\s+is)", rx, flags=re.I)
                rx = re.sub(r"\bI\['’\]\?m\b", r"I(?:['’]?m|\\s+am)", rx)
                alts.append(rx)
    if not alts:
        return None
    return re.compile(r"\b(?:most |very |more than |quite )?(?:" + "|".join(sorted(set(alts), key=len, reverse=True)) + r")(?!\w)", re.I)


def _entries_regex(entries: list[dict]):
    """The word list's own patterns where given (from v14: 're:' = a regular
    expression, else a plain phrase, matched here as a whole word, not inside
    another word); else the phrase text."""
    alts, phrases = [], []
    for w in entries:
        pats = w.get("patterns")
        if not pats:
            phrases.append(w["phrase"])
            continue
        for pt in pats:
            if pt.startswith("re:"):
                alts.append("(?:" + pt[3:] + ")")
            else:
                rx = r"\s+".join(re.escape(x).replace("'", "['’]?") for x in pt.split())
                alts.append(r"(?<!\w)" + rx + r"(?!\w)")
    old = _phrase_regex(phrases)
    if old is not None:
        alts.append("(?:" + old.pattern + ")")
    return re.compile("|".join(alts), re.I) if alts else None


def load_words(cfg: dict, base_dir: str = "") -> dict:
    """Word classes from the versioned word list (the definition thread keeps the
    master copy; `gate.py words --from WORDS.json` refreshes the copy here). Only
    the statuses in cfg word_statuses are used (default: his rulings only)."""
    global SOFT_WORDS, OUT_WORDS, UNDECIDED_WORDS, WORDS_INFO
    path = cfg.get("words_file") or WORDS_FILE
    if not os.path.isabs(path):
        path = os.path.join(base_dir or os.path.dirname(WORDS_FILE), path)
    if not os.path.exists(path):
        WORDS_INFO = {"version": None}
        return WORDS_INFO
    data = json.load(open(path, encoding="utf-8"))
    use = set(cfg.get("word_statuses", ["his"]))
    by = defaultdict(list)
    for w in data.get("words", []):
        if w.get("status") in use:
            by[w.get("class")].append(w)
    SOFT_WORDS = _entries_regex(by["said_probably"]) or SOFT_WORDS
    OUT_WORDS = _entries_regex(by["out"]) if cfg.get("out_word_check", True) else None
    UNDECIDED_WORDS = _entries_regex(by["held_undecided"])
    WORDS_INFO = {"version": data.get("version"), "source_sha256": data.get("source_sha256"),
                  "statuses": sorted(use)}
    return WORDS_INFO


def free_checks(call: dict, ctx: Context) -> list[dict]:
    """Flags from the free checks. Severity here is the default; the config's
    `severity` map decides what holds a call."""
    sid = str(call.get("source_id") or "")
    src = ctx.sources.get(sid, {})
    text = call.get("source_text") or src.get("text")
    title = call.get("title") or src.get("title")
    publish = to_day(call.get("publish_date") or src.get("publish_date"))
    pred_day = to_day(call.get("prediction_date"))
    ticker = (call.get("ticker") or "").upper()
    flags: list[dict] = []

    # Owner's rule (2026-12-23 15:01, "מסכים"): no YouTube call goes on the site
    # without the exact sentence from the transcript; a label is never a quote.
    if LABEL_QUOTE.search(str(call.get("verbatim_quote") or call.get("quote") or "")):
        flags.append(pic._flag("quote_is_label", "block", "quote is a generated label, not spoken words"))
    if not publish:
        flags.append(pic._flag("no_publish_date", "block", "source has no publish date"))
    elif pred_day and pred_day != publish:
        flags.append(pic._flag("date_not_publish_date", "block",
                               f"call dated {pred_day} but published {publish}"))

    price = to_float(call.get("price_at_call"))
    if price is None:
        price = ctx.prices.close_on(ticker, publish)
    if price is None:
        flags.append(pic._flag("no_price_on_date", "block",
                               f"no close for {ticker} on or before {publish}"))

    shaped = dict(call)
    shaped["direction"] = norm_dir(call.get("direction"))
    unknown_window = call.get("explicit_timeframe") in (None, "")
    shaped["explicit_timeframe"] = True if unknown_window else to_bool(call.get("explicit_timeframe"))
    if unknown_window:
        flags.append(pic._flag("window_unknown", "mark", "no window data for this call"))
    shaped["timeframe_days"] = to_float(call.get("timeframe_days"))
    quote_text = str(call.get("verbatim_quote") or call.get("quote") or "")
    is_crypto = (lambda t: ctx.is_crypto(t)) if ctx.coins is not None else None
    crypto = ctx.is_crypto(ticker)
    for f in pic.check_call(shaped, transcript=text, title=title, price=price,
                            is_crypto=is_crypto):
        if f["code"] == "no_price":
            continue  # covered by no_price_on_date above
        if f["code"] == "target_far" and not crypto:
            # A stock target over 5x or under 0.2x the price is held until it is
            # checked (NIO 653 at 4.03, V 44 at 371, a year read as a target).
            f = pic._flag("target_extreme_stock", "block", f["detail"])
        elif f["code"] == "target_far" and crypto:
            # Coins are held too (coordinator 2026-12-23 13:15): XRP "312" meaning
            # $3.12 at 3.04 passed as said. Real "BTC to 1M" calls wait for a
            # reader. At 50x or more with no magnitude word in the quote itself
            # ("million", "100k", "10,000") it is a scale error with a suggestion.
            tg, ratio = to_float(call.get("price_target")), None
            if tg and price:
                ratio = tg / price
            if ratio and (ratio >= 50 or ratio <= 0.02) and not MAGNITUDE.search(quote_text):
                f = pic._flag("target_scale", "block",
                              f"coin target {tg:g} vs price {price:g} (x{ratio:.3g}), no magnitude "
                              "word in the quote; decimal point probably lost",
                              suggested=pic.suggest_scale(tg, price, shaped["direction"]))
            else:
                f = pic._flag("target_extreme_coin", "block", f["detail"])
        if f["code"] in ("target_extreme_stock", "target_extreme_coin") and not f.get("suggested"):
            # Caption check 2026-12-27: every value error heard was spoken shorthand
            # written as digits ("two twenty-three" -> 223 for $2.23). Between 5x and
            # 50x the row stays held; a power-of-ten rescale that lands close to the
            # price is offered to the reader as a hint, never applied.
            hint = scale_hint(to_float(call.get("price_target")), price, quote_text)
            if hint is not None:
                f = dict(f, suggested=hint)
        flags.append(f)
    # Owner's rule (2026-12-23 10:15): "probably" / "likely" stay out, even next
    # to a firm verb. A free word check on the quote, before any model stage.
    quote = call.get("verbatim_quote") or call.get("quote") or ""
    m = SOFT_WORDS.search(quote)
    if m:
        flags.append(pic._flag("soft_word_in_quote", "mark", f"quote says {m.group(0)!r}"))
    # His word list v10 (12:2x UTC): a stated chance above half = "said probably",
    # 50% or less = out.
    for m in CHANCE.finditer(quote):
        pct = int(m.group(1))
        if pct <= 100:
            code = "soft_word_in_quote" if pct > 50 else "out_word_in_quote"
            flags.append(pic._flag(code, "mark", f"stated chance {m.group(0)!r}"))
            break
    # "Going to zero" = a forecast down, direction only, with a hype label;
    # never a target of 0.
    if HYPE_ZERO.search(quote):
        flags.append(pic._flag("hype_going_to_zero", "mark", "said 'going to zero': direction only"))
    # His "held_undecided" words ("I can almost guarantee"), 12:17 UTC: kept aside.
    m = UNDECIDED_WORDS.search(quote) if UNDECIDED_WORDS is not None else None
    if m:
        flags.append(pic._flag("undecided_word_in_quote", "mark", f"quote says {m.group(0)!r}"))
    # His June rule: could / maybe / wouldn't be surprised = soft, not a forecast.
    # A word only flags (it may sit on a side remark): a doubt until a reader places it.
    m = OUT_WORDS.search(quote) if OUT_WORDS is not None else None
    if m:
        flags.append(pic._flag("out_word_in_quote", "mark", f"quote says {m.group(0)!r}"))
    # Owner's rule (2026-12-23 08:36): a period counts only if said. A stored
    # period whose quote has only a vague time word ("long term" stored as 2000
    # days) is an invented date: a doubt until a whole-video check finds it.
    if to_bool(call.get("explicit_timeframe")) and CALC_YEAR.search(quote) \
            and not CLEAR_TIME.search(quote):
        flags.append(pic._flag("window_from_vague_words", "mark",
                               f"stored {call.get('timeframe_days')} days, only year said is in a "
                               f"calculation: {CALC_YEAR.search(quote).group(0)!r}"))
    elif to_bool(call.get("explicit_timeframe")) and VAGUE_TIME.search(quote) \
            and not CLEAR_TIME.search(quote):
        flags.append(pic._flag("window_from_vague_words", "mark",
                               f"stored {call.get('timeframe_days')} days, quote says "
                               f"{VAGUE_TIME.search(quote).group(0)!r}"))
    # Owner's rule (definition v1.10 C14, 12:28 UTC): several scenarios with
    # different numbers get no points, the "most likely" one included. A word
    # flags; a reader says whether one number or several were given.
    m = SCENARIO_WORDS.search(quote)
    if m:
        flags.append(pic._flag("scenario_words", "mark", f"quote says {m.group(0)!r}"))
    # Owner's rule (definition v1.11 C15, 12:30 UTC): "will beat the market" /
    # "will rise more than X" = own group "comparison", with us, no points.
    m = COMPARISON.search(quote)
    if m:
        flags.append(pic._flag("comparison_words", "mark", f"quote says {m.group(0)!r}"))
    # Owner's rule (definition v1.8 C12, 12:16 UTC): a direction for "sometime"
    # inside a period, with no price, is its own group "sometime", with us only.
    # A word check flags; a reader confirms there is no target.
    if SOMETIME.search(quote) and CLEAR_TIME.search(quote) and not to_float(call.get("price_target")):
        flags.append(pic._flag("sometime_in_period", "mark",
                               f"quote says {SOMETIME.search(quote).group(0)!r} with a period, no target"))
    # Owner's rule (definition line 4): no stated period and no target = not a
    # forecast that can be checked ("Apple will rise").
    # Definition v1.3 C6 (his, 11:59): it now goes on the no-date line (a fact
    # after a year, no points), but only once a reader confirms a clear claim
    # on the price; until then a doubt keeps it off the site.
    if not call.get("explicit_timeframe") in (True, "true", "True", "1", 1) and \
            not to_float(call.get("price_target")):
        flags.append(pic._flag("no_period_no_target", "mark",
                               "no period said and no target: no-date line, no points"))
    # A target within 3% of the price, or already passed, is no real move.
    target = to_float(call.get("price_target"))
    if target and price and shaped["direction"] in ("bullish", "bearish"):
        r = target / price
        if (shaped["direction"] == "bullish" and r < 1.03) or \
                (shaped["direction"] == "bearish" and r > 0.97):
            flags.append(pic._flag("no_real_move", "block",
                                   f"{shaped['direction']} target {target:g} vs price {price:g}"))
    if shaped["direction"] not in ("bullish", "bearish"):
        flags.append(pic._flag("no_direction", "block", f"direction {call.get('direction')!r}"))
    return flags


# ---- layer 2: model stages read from verdict files ---------------------------

def _match(verdict: dict, when: dict) -> bool:
    for k, want in when.items():
        have = verdict.get(k)
        if isinstance(want, list):
            if have not in want and str(have) not in [str(w) for w in want]:
                return False
        elif isinstance(want, bool):
            if to_bool(have) != want:
                return False
        elif have != want and str(have) != str(want):
            return False
    return True


class Stage:
    """A model check whose verdicts are already in a JSONL file.

    Config keys: name, file, key (verdict field, default "id"), call_key
    (call field, default "key"), apply_to_groups (optional), missing
    ("hold" | "mark" | "skip"), rules [{when, action, group, reason_from}],
    default_action. Actions: pass, hold, mark, group.
    """

    def __init__(self, spec: dict, base_dir: str = ""):
        self.spec = spec
        self.name = spec["name"]
        path = spec["file"]
        if base_dir and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        self.path = path
        key = spec.get("key", "id")
        self.verdicts = {str(v.get(key)): v for v in read_jsonl(path)}
        self.call_key = spec.get("call_key", "key")

    def apply(self, call: dict, d: dict) -> None:
        groups = self.spec.get("apply_to_groups")
        if groups and d["group"] not in groups:
            return
        v = self.verdicts.get(str(call.get(self.call_key)))
        if v is None:
            miss = self.spec.get("missing", "hold")
            if miss == "hold":
                d["reasons"].append(f"{self.name}:not_judged")
            elif miss == "mark":
                d["marks"].append(f"{self.name}:not_judged")
            return
        d["stages"][self.name] = {k: v.get(k) for k in ("valid", "reason", "type", "tier",
                                                         "context_scope") if k in v}
        need = self.spec.get("require_context")
        if need and v.get("context_scope") not in need:
            # Rule (2026-12-23): a call is judged with the whole video (X: the
            # whole post and its thread). A verdict made on a snippet does not count.
            d["reasons"].append(f"{self.name}:not_whole_source")
            return
        for rule in self.spec.get("rules", []):
            if _match(v, rule.get("when", {})):
                self._act(rule, v, d)
                return
        self._act({"action": self.spec.get("default_action", "hold")}, v, d)

    def _act(self, rule: dict, v: dict, d: dict) -> None:
        action = rule.get("action", "pass")
        why = str(v.get(rule.get("reason_from", "reason")) or v.get("type") or "")
        tag = f"{self.name}:{why}" if why else self.name
        if action == "hold":
            d["reasons"].append(tag)
        elif action == "mark":
            d["marks"].append(tag)
        elif action == "group":
            d["group"] = rule["group"]
        if rule.get("label_from"):
            d["label"] = v.get(rule["label_from"])
        for fld in rule.get("copy", []) + self.spec.get("copy_always", []):
            if fld in v:
                d.setdefault("evidence", {})[fld] = v[fld]


# ---- the run ----------------------------------------------------------------

def decide(calls: list[dict], ctx: Context, cfg: dict, base_dir: str = "") -> list[dict]:
    severity = cfg.get("severity", {})
    load_words(cfg)
    stages = [Stage(s, base_dir) for s in cfg.get("stages", []) if s.get("enabled", True)]
    out = []
    quotes: dict[str, str] = {}
    wide = float(cfg.get("range_wide_ratio", 2.0))
    for c in calls:
        mid, range_flags = range_target(c, wide)
        if mid is not None:
            c = dict(c, price_target=mid)
        if any(f["code"] == "range_very_wide" for f in range_flags):
            c = dict(c, price_target=None, direction_only="range_very_wide")
        if HYPE_ZERO.search(str(c.get("verbatim_quote") or c.get("quote") or "")) and \
                to_float(c.get("price_target")) is not None and to_float(c.get("price_target")) <= 0.01:
            c = dict(c, price_target=None, target_dropped="going_to_zero")
        d = {"key": str(c.get("key")), "source": c.get("source", ""),
             "channel": c.get("channel", ""), "source_id": str(c.get("source_id") or ""),
             "ticker": (c.get("ticker") or "").upper(), "direction": norm_dir(c.get("direction")),
             "prediction_date": str(to_day(c.get("prediction_date"))
                                    or to_day(c.get("publish_date"))
                                    or to_day(ctx.sources.get(str(c.get("source_id") or ""), {})
                                              .get("publish_date")) or ""),
             "price_target": c.get("price_target"),
             "target_low": c.get("target_low"), "target_high": c.get("target_high"),
             "prediction_id": c.get("prediction_id"),
             "group": cfg.get("start_group", "passed"),
             "flags": [], "reasons": [], "marks": [], "stages": {}, "repeat_of": None}
        for f in range_flags + free_checks(c, ctx):
            sev = severity.get(f["code"], f["severity"])
            f = dict(f, severity=sev)
            d["flags"].append(f)
            if sev == "block":
                d["reasons"].append(f["code"])
            elif sev in ("warn", "mark", "info"):
                d["marks"].append(f["code"])
        for st in stages:
            st.apply(c, d)
        # Owner's rule (definition v1.9 C13, 12:18 UTC): two sentences are not
        # joined into a call he never said. A period taken from a sentence with
        # a soft word ("can reach 130 by year end") does not date a firm call
        # said elsewhere ("will reach 130"): it stays a call with no date.
        dw = str((d.get("evidence") or {}).get("date_words") or c.get("date_words") or "")
        q = str(c.get("verbatim_quote") or c.get("quote") or "")
        soft_dw = (OUT_WORDS is not None and OUT_WORDS.search(dw)) or \
            re.search(r"\bcan\b", dw, re.I)
        if dw and dw.strip().lower() not in q.lower() and soft_dw:
            d["marks"].append(cfg.get("vague_time_mark", "window_from_vague_words"))
            d["marks"].append("window_from_soft_sentence")
        quotes[d["key"]] = " ".join(re.findall(r"[a-z0-9$.]+", str(c.get("verbatim_quote")
                                                                  or c.get("quote") or "").lower()))
        out.append(d)

    # Layer 3a: already on the site (same source, stock and direction).
    for d in out:
        own = str(d.get("prediction_id") or "")
        hits = [h for h in ctx.on_site.get((d["source_id"], d["ticker"]), [])
                if not own or str(h.get("id")) != own]   # the call IS this site row
        same = [h for h in hits if norm_dir(h.get("direction")) == d["direction"]]
        opp = [h for h in hits if norm_dir(h.get("direction")) not in ("", d["direction"])]
        if same:
            d["reasons"].append("already_on_site")
            d["site_id"] = same[0].get("id")
        elif opp:
            sev = severity.get("opposite_of_site_call", "block")
            (d["reasons"] if sev == "block" else d["marks"]).append("opposite_of_site_call")
            d["site_id"] = opp[0].get("id")

    # Layer 3b: one call per person, stock, direction and month (owner's rule).
    # In each group the first call not held for another reason stays (else the
    # first call); every other call is held and linked to it, with a mark when
    # the target changed. Calls already held still get the link.
    # A dated call and an undated one are different calls ("30 this year" vs
    # "a $100 stock" with no time): they are never folded into each other.
    undated_marks = {cfg.get("no_date_mark", "window_not_stated"),
                     cfg.get("vague_time_mark", "window_from_vague_words"), "no_period_no_target"}
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for d in sorted(out, key=lambda x: (x["prediction_date"], x["key"])):
        if d["prediction_date"]:
            undated = bool(undated_marks & set(d["marks"]))
            groups[(d["channel"], d["ticker"], d["direction"], d["prediction_date"][:7],
                    undated)].append(d)
    for members in groups.values():
        if len(members) < 2:
            continue
        keep = next((m for m in members if not m["reasons"]), members[0])
        for d in members:
            if d is keep:
                continue
            d["repeat_of"] = keep["key"]
            d["reasons"].append("repeat_same_month")
            if to_float(d["price_target"]) != to_float(keep["price_target"]):
                d["marks"].append("target_changed_in_month")
                keep.setdefault("later_targets", []).append(
                    {"key": d["key"], "price_target": d["price_target"]})

    # Layer 3c: the same quote and stock from the same source is one call, even
    # when the stored direction or date differ (found as copies with no link).
    same_quote: dict[tuple, list[dict]] = defaultdict(list)
    for d in sorted(out, key=lambda x: (x["prediction_date"], x["key"])):
        if quotes.get(d["key"]):
            same_quote[(d["source_id"], d["ticker"], quotes[d["key"]])].append(d)
    for members in same_quote.values():
        if len(members) < 2:
            continue
        keep = next((m for m in members if m["repeat_of"] is None and not m["reasons"]),
                    next((m for m in members if m["repeat_of"] is None), members[0]))
        for d in members:
            if d is keep or d["repeat_of"]:
                continue
            d["repeat_of"] = keep["key"]
            d["reasons"].append("repeat_same_quote")
            if d["direction"] != keep["direction"]:
                d["marks"].append("same_quote_other_direction")
                keep["marks"].append("same_quote_other_direction")

    # Layer 3d: one sentence stored as calls on many stocks ("you'll be back to
    # all-time highs for those companies" on 5 tickers) goes to hand review.
    many = int(cfg.get("one_quote_many_tickers_min", 3))
    by_quote: dict[tuple, list[dict]] = defaultdict(list)
    for d in out:
        if quotes.get(d["key"]):
            by_quote[(d["source_id"], quotes[d["key"]])].append(d)
    for members in by_quote.values():
        if len({m["ticker"] for m in members}) >= many:
            for d in members:
                d["marks"].append("one_quote_many_tickers")

    # "Any doubt keeps it out": a passed call with a doubt mark keeps its
    # group but is not a site candidate.
    # Owner's rule (2026-12-23 10:25): a call with a target but no stated
    # period goes to its own "no date" group: shown, checked once a year after
    # the call, never in the percent or the boards. No default period is set.
    no_date_mark = cfg.get("no_date_mark", "window_not_stated")
    vague_mark = cfg.get("vague_time_mark", "window_from_vague_words")
    for d in out:
        # Owner's rule (2026-12-23 11:5x, definition v1.2 C3): a vague time
        # ("soon", "long term") is not a date: no day count, no-date group.
        if vague_mark in d["marks"]:
            d["stored_window_dropped"] = True
            if no_date_mark not in d["marks"]:
                d["marks"].append(no_date_mark)
        if no_date_mark in d["marks"] and not d["group"].endswith("_no_date"):
            d["group"] = d["group"] + "_no_date"
    # Owner's rule (v1.2 C1): "probably" / "likely" on the call = its own group
    # "said probably", own percent, kept with us (not a site group). A word
    # check cannot tell whether the doubt sits on the price or only on the
    # time, so every hit goes here until a reader places it.
    probably_mark = cfg.get("probably_mark", "soft_word_in_quote")
    for d in out:
        if probably_mark in d["marks"] and "_probably" not in d["group"]:
            base, nd = (d["group"][:-8], "_no_date") if d["group"].endswith("_no_date") else (d["group"], "")
            d["group"] = base + "_probably" + nd
    # C14: two or more targets for one source and stock, where scenario words
    # are said, are a "scenarios" group: none of them is a site candidate.
    by_src: dict[tuple, list[dict]] = defaultdict(list)
    for d in out:
        by_src[(d["source_id"], d["ticker"])].append(d)
    for members in by_src.values():
        targets = {to_float(m["price_target"]) for m in members if to_float(m["price_target"])}
        if len(targets) >= 2 and any("scenario_words" in m["marks"] for m in members):
            for m in members:
                if not m["group"].endswith("_scenarios"):
                    m["group"] = m["group"] + "_scenarios"
                    m["marks"].append("scenarios_several_targets")
    # His undecided words win over "probably": never counted with that group.
    for d in out:
        if "undecided_word_in_quote" in d["marks"] and "_undecided" not in d["group"]:
            d["group"] = d["group"].replace("_probably", "") + "_undecided"
    for d in out:
        if "comparison_words" in d["marks"] and "_comparison" not in d["group"]:
            d["group"] = d["group"] + "_comparison"
    for d in out:
        if "sometime_in_period" in d["marks"] and "_sometime" not in d["group"]:
            d["group"] = d["group"] + "_sometime"
    site_groups = set(cfg.get("site_groups", ["certain"]))
    percent_groups = set(cfg.get("percent_groups", ["certain"]))
    doubt = set(cfg.get("doubt_marks", []))
    for d in out:
        d["in_percent"] = d["group"] in percent_groups
        d["status"] = STATUS_HELD if d["reasons"] else STATUS_PASSED
        d["doubts"] = sorted({m for m in d["marks"] if m in doubt or m.split(":")[0] in doubt})
        d["site_candidate"] = (d["status"] == STATUS_PASSED and d["group"] in site_groups
                               and not d["doubts"])
    return out


# ---- layer 4: batch checks ---------------------------------------------------

def batch_checks(dec: list[dict], cfg: dict, history: list[dict]) -> dict:
    b = cfg.get("batch", {})
    res: dict = {"stop": [], "marks": []}
    cand = [d for d in dec if d["site_candidate"]]
    if cand:
        share = Counter(d["channel"] for d in cand)
        top, n = share.most_common(1)[0]
        frac = n / len(cand)
        res["top_channel"] = {"channel": top, "calls": n, "share": round(frac, 3)}
        if frac > b.get("max_channel_share", 0.20):
            res["marks"].append("channel_share_high")
    n_all = len(dec)
    pass_share = (len(cand) / n_all) if n_all else 0.0
    res["candidate_share"] = round(pass_share, 4)
    src = sorted({d["source"] for d in dec})
    prev = [h["candidate_share"] for h in history
            if h.get("sources") == src and h.get("calls", 0) >= b.get("min_calls_for_jump", 50)]
    prev = prev[-b.get("jump_window", 5):]
    if prev and n_all >= b.get("min_calls_for_jump", 50):
        med = sorted(prev)[len(prev) // 2]
        res["earlier_median_share"] = med
        if abs(pass_share - med) > b.get("max_share_jump", 0.15):
            res["stop"].append("candidate_share_jump")
    return res


def draw_sample(rows: list[dict], n: int, seed: int, cap_share: float) -> list[dict]:
    """Random sample with at most `cap_share` of it from any one channel."""
    rng = random.Random(seed)
    pool = sorted(rows, key=lambda d: d["key"])
    rng.shuffle(pool)
    cap = max(1, math.ceil(n * cap_share))
    per, out = Counter(), []
    for d in pool:
        if len(out) >= n:
            break
        if per[d["channel"]] >= cap:
            continue
        per[d["channel"]] += 1
        out.append(d)
    if len(out) < n:  # few channels: fill without the cap and say so
        rest = [d for d in pool if d not in out]
        out += rest[: n - len(out)]
    return out


def sample_bar(errors: int, n: int, bar: dict) -> str:
    """'pass' only when at least `n` rows were read and errors <= max_errors
    (0 by default). Otherwise 'read_more' or 'fix_and_resample'."""
    if errors > bar.get("max_errors", 0):
        return "fix_and_resample"
    if n < bar.get("n", 100):
        return "read_more"
    return "pass"


def upper_bound_zero(n: int) -> float:
    """95% upper bound on the error rate when 0 errors are found in n rows
    (two-sided Clopper-Pearson: 1 - 0.025**(1/n)). n=100 -> about 3.6%."""
    return 1 - 0.025 ** (1 / n) if n else 1.0


# ---- outputs ------------------------------------------------------------------

SAMPLE_FIELDS = ["sample", "n", "key", "source", "channel", "source_id", "ticker",
                 "direction", "price_target", "prediction_date"]
LABEL_FIELDS = ["sample", "n", "key", "kind_ok", "fields_ok", "error_kind",
                "frame_words", "frame_pos", "note"]
READ_RULE = ("כל קריאה ביד נעשית מול הסרטון כולו (ב-X: הפוסט כולו והשרשור שלו). "
             "רושמים ב-frame_words את המילים שנתנו את התאריך או את המסגרת, וב-frame_pos איפה נאמרו.")


def write_outputs(out_dir: str, calls: list[dict], dec: list[dict], batch: dict,
                  cfg: dict, manifest: dict) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "decisions.jsonl"), "w", encoding="utf-8") as f:
        for d in dec:
            f.write(json.dumps(d, ensure_ascii=False, default=str) + "\n")
    held = [d for d in dec if d["status"] == STATUS_HELD]
    with open(os.path.join(out_dir, "held.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key", "channel", "ticker", "direction", "prediction_date", "reasons",
                    "repeat_of", "site_id"])
        for d in held:
            w.writerow([d["key"], d["channel"], d["ticker"], d["direction"],
                        d["prediction_date"], ";".join(d["reasons"]), d["repeat_of"] or "",
                        d.get("site_id") or ""])

    s = cfg.get("sample", {})
    seed = int(s.get("seed", 0)) or int(hashlib.sha256(
        manifest["calls_sha256"].encode()).hexdigest()[:8], 16)
    cand = [d for d in dec if d["site_candidate"]]
    kept_s = draw_sample(cand, min(s.get("kept", 100), len(cand)), seed, s.get("channel_cap", 0.10))
    held_s = draw_sample(held, min(s.get("held", 30), len(held)), seed + 1, s.get("channel_cap", 0.10))
    for name, rows in (("kept", kept_s), ("held", held_s)):
        with open(os.path.join(out_dir, f"sample_{name}.csv"), "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=SAMPLE_FIELDS, extrasaction="ignore")
            w.writeheader()
            for i, d in enumerate(rows, 1):
                w.writerow({**d, "sample": name, "n": i})
    with open(os.path.join(out_dir, "sample_labels.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LABEL_FIELDS)
        w.writeheader()
        for name, rows in (("kept", kept_s), ("held", held_s)):
            for i, d in enumerate(rows, 1):
                w.writerow({"sample": name, "n": i, "key": d["key"]})

    manifest = dict(manifest, sample_seed=seed, sample_kept=len(kept_s), sample_held=len(held_s),
                    counts=summary_counts(dec), batch=batch,
                    decisions_sha256=sha256_file(os.path.join(out_dir, "decisions.jsonl")))
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1, ensure_ascii=False, default=str)
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write(render_report(dec, batch, manifest))
    return manifest


def summary_counts(dec: list[dict]) -> dict:
    reasons = Counter(r for d in dec for r in d["reasons"])
    return {
        "calls": len(dec),
        "passed": sum(d["status"] == STATUS_PASSED for d in dec),
        "held": sum(d["status"] == STATUS_HELD for d in dec),
        "site_candidates": sum(d["site_candidate"] for d in dec),
        "groups_passed": dict(Counter(d["group"] for d in dec if d["status"] == STATUS_PASSED)),
        "held_reasons": dict(reasons.most_common()),
        "marks": dict(Counter(m for d in dec for m in d["marks"]).most_common()),
    }


def render_report(dec: list[dict], batch: dict, manifest: dict) -> str:
    c = summary_counts(dec)
    lines = [f"# דוח סט: {manifest.get('batch_name', '')}", "",
             f"- נבדקו {c['calls']} קריאות (מקור: {', '.join(manifest.get('sources', []))}).",
             f"- עברו את כל הבדיקות: {c['passed']}. מתוכן מועמדות לאתר: {c['site_candidates']}.",
             f"- נשמרו בצד: {c['held']}. שום דבר לא נמחק.",
             f"- גרסת הגדרות: {manifest.get('config_version')}; רשימת מילים: גרסה "
             f"{(manifest.get('words') or {}).get('version')} "
             f"({', '.join((manifest.get('words') or {}).get('statuses') or [])}).", ""]
    if batch.get("stop"):
        lines += ["**עצירה: " + ", ".join(batch["stop"]) + ". לבדוק לפני שממשיכים.**", ""]
    lines.append("## קבוצות (מה שעבר)")
    for g, n in sorted(c["groups_passed"].items(), key=lambda x: -x[1]):
        lines.append(f"- {g}: {n}")
    lines += ["", "## למה נשמרו בצד (קריאה יכולה להיעצר מכמה סיבות)"]
    for r, n in list(c["held_reasons"].items())[:20]:
        lines.append(f"- {r}: {n}")
    lines += ["", "## סימונים (עברו, עם תווית)"]
    for r, n in list(c["marks"].items())[:15]:
        lines.append(f"- {r}: {n}")
    tc = batch.get("top_channel")
    lines += ["", "## בדיקות סט"]
    if tc:
        lines.append(f"- הערוץ הגדול: {tc['channel']}, {tc['calls']} מועמדות "
                     f"({tc['share'] * 100:.0f}%).")
    if "earlier_median_share" in batch:
        lines.append(f"- אחוז מועמדות {batch['candidate_share'] * 100:.1f}% מול "
                     f"{batch['earlier_median_share'] * 100:.1f}% בסטים קודמים.")
    lines.append(f"- סימונים: {', '.join(batch.get('marks') or ['אין'])}.")
    lines += ["", "## מדגם עיוור",
              f"- {manifest.get('sample_kept', 0)} מועמדות ו-{manifest.get('sample_held', 0)} "
              f"שנשמרו בצד, seed {manifest.get('sample_seed')}. "
              "למלא את sample_labels.csv ולהריץ score.", f"- {READ_RULE}",
              "", "כל המספרים כאן נספרו בכלי (tool-run). המדגם הוא הבדיקה היחידה של "
              "\"כמה מהן תחזיות אמיתיות\".", ""]
    return "\n".join(lines)


def _labelled(rows: list[dict], sample: str, col: str) -> list[dict]:
    out = [r for r in rows if r.get("sample") == sample and (r.get(col) or "").strip() != ""]
    return sorted(out, key=lambda r: int(r["n"]))


def score(out_dir: str, labels_path: str, cfg: dict, round_no: int | None = None) -> dict:
    """Score one round's filled label sheet and append it to rounds.jsonl.
    Any error -> 'fix_and_resample': name each error kind, sweep the whole
    batch for it (`sweep`), then draw a fresh sample (`resample`)."""
    rows = read_csv(labels_path)
    bar = cfg.get("sample_bar", {})
    rounds = read_jsonl(os.path.join(out_dir, "rounds.jsonl")) \
        if os.path.exists(os.path.join(out_dir, "rounds.jsonl")) else []
    rno = round_no or (len(rounds) + 1)
    res: dict = {"round": rno, "labels": os.path.basename(labels_path)}
    kinds = Counter()
    for name in ("kind", "fields"):
        col = f"{name}_ok"
        kept = _labelled(rows, "kept", col)
        bad = [r for r in kept if not to_bool(r[col])]
        for r in bad:
            kinds[(r.get("error_kind") or f"unnamed_{name}").strip()] += 1
        n, e = len(kept), len(bad)
        entry = {"read": n, "errors": e, "verdict": sample_bar(e, n, bar),
                 "error_keys": [r["key"] for r in bad]}
        if e == 0:
            entry["upper_bound"] = round(upper_bound_zero(n), 4)
        else:
            entry["range"] = [round(x, 3) for x in wilson(e, n)]
        res[name] = entry
    held = _labelled(rows, "held", "kind_ok")
    real_held = sum(to_bool(r["kind_ok"]) for r in held)
    res["held_sample"] = {"read": len(held), "real_forecasts_held": real_held,
                          "range": [round(x, 3) for x in wilson(real_held, len(held))]}
    res["error_kinds"] = dict(kinds)
    verdicts = {res["kind"]["verdict"], res["fields"]["verdict"]}
    res["round_verdict"] = ("fix_and_resample" if "fix_and_resample" in verdicts else
                            "read_more" if "read_more" in verdicts else "pass")
    res["unswept_kinds"] = unswept_kinds(out_dir, extra=rounds + [res])
    res["batch_verdict"] = "pass" if (res["round_verdict"] == "pass"
                                      and not res["unswept_kinds"]) else res["round_verdict"]
    with open(os.path.join(out_dir, "rounds.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    _append_rounds_to_report(out_dir)
    return res


def unswept_kinds(out_dir: str, extra: list[dict] | None = None) -> list[str]:
    rounds = extra if extra is not None else (
        read_jsonl(os.path.join(out_dir, "rounds.jsonl"))
        if os.path.exists(os.path.join(out_dir, "rounds.jsonl")) else [])
    sp = os.path.join(out_dir, "sweeps.jsonl")
    swept = {s["kind"] for s in read_jsonl(sp)} if os.path.exists(sp) else set()
    found = {k for r in rounds for k in r.get("error_kinds", {})}
    return sorted(found - swept)


def record_sweep(out_dir: str, kind: str, searched: str, found: int, fixed: int,
                 note: str = "") -> dict:
    """What was searched for across the WHOLE batch for one error kind."""
    rec = {"kind": kind, "searched": searched, "found": found, "fixed": fixed, "note": note,
           "at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    with open(os.path.join(out_dir, "sweeps.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    _append_rounds_to_report(out_dir)
    return rec


def resample(out_dir: str, cfg: dict, decisions: str = "") -> dict:
    """Fresh blind sample for the next round, after every error kind found so
    far has a recorded sweep. Rows read in earlier rounds are left out."""
    left = unswept_kinds(out_dir)
    if left:
        raise SystemExit(f"sweep these error kinds over the whole batch first: {left}")
    dec = read_jsonl(decisions or os.path.join(out_dir, "decisions.jsonl"))
    rounds = read_jsonl(os.path.join(out_dir, "rounds.jsonl")) \
        if os.path.exists(os.path.join(out_dir, "rounds.jsonl")) else []
    rno = len(rounds) + 1
    read_before = set()
    for name in ["sample_labels.csv"] + [f"sample_labels_r{i}.csv" for i in range(2, rno)]:
        p = os.path.join(out_dir, name)
        if os.path.exists(p):
            read_before |= {r["key"] for r in read_csv(p)}
    man = json.load(open(os.path.join(out_dir, "manifest.json"), encoding="utf-8"))
    seed = int(man["sample_seed"]) + 1000 * rno
    s = cfg.get("sample", {})
    cand = [d for d in dec if d["site_candidate"] and d["key"] not in read_before]
    rows = draw_sample(cand, min(s.get("kept", 100), len(cand)), seed, s.get("channel_cap", 0.10))
    with open(os.path.join(out_dir, f"sample_kept_r{rno}.csv"), "w", encoding="utf-8",
              newline="") as f:
        w = csv.DictWriter(f, fieldnames=SAMPLE_FIELDS, extrasaction="ignore")
        w.writeheader()
        for i, d in enumerate(rows, 1):
            w.writerow({**d, "sample": "kept", "n": i})
    lp = os.path.join(out_dir, f"sample_labels_r{rno}.csv")
    with open(lp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LABEL_FIELDS)
        w.writeheader()
        for i, d in enumerate(rows, 1):
            w.writerow({"sample": "kept", "n": i, "key": d["key"]})
    return {"round": rno, "seed": seed, "drawn": len(rows), "labels": lp,
            "left_out_read_before": len(read_before)}


def _append_rounds_to_report(out_dir: str) -> None:
    rp = os.path.join(out_dir, "report.md")
    if not os.path.exists(rp):
        return
    body = open(rp, encoding="utf-8").read().split("\n## סבבי מדגם")[0].rstrip() + "\n"
    rounds = read_jsonl(os.path.join(out_dir, "rounds.jsonl")) \
        if os.path.exists(os.path.join(out_dir, "rounds.jsonl")) else []
    sp = os.path.join(out_dir, "sweeps.jsonl")
    sweeps = read_jsonl(sp) if os.path.exists(sp) else []
    lines = ["", "## סבבי מדגם (נקראו ביד; ספירה ידנית)"]
    for r in rounds:
        for name, he in (("kind", "האם זו תחזית"), ("fields", "האם הפרטים נכונים")):
            e = r[name]
            if e["errors"] == 0 and e["read"]:
                lines.append(f"- סבב {r['round']}, {he}: לא נמצאה טעות ב-{e['read']} "
                             f"(עד כ-{e['upper_bound'] * 100:.1f}% אפשרי).")
            else:
                lines.append(f"- סבב {r['round']}, {he}: {e['errors']} טעויות מתוך {e['read']}.")
        if r.get("error_kinds"):
            lines.append("  סוגי טעויות: " + ", ".join(f"{k} ({v})" for k, v in r["error_kinds"].items()))
    if sweeps:
        lines.append("")
        lines.append("## מה חיפשנו בכל הסט לכל סוג טעות")
        for s in sweeps:
            lines.append(f"- {s['kind']}: חיפשנו {s['searched']}. נמצאו {s['found']}, תוקנו {s['fixed']}."
                         + (f" {s['note']}" if s.get("note") else ""))
    left = unswept_kinds(out_dir)
    if rounds:
        last = rounds[-1]
        if left:
            lines.append(f"- עוד לא חיפשנו בכל הסט: {', '.join(left)}.")
        elif last.get("round_verdict") == "pass":
            lines.append("- **הסט עבר: סבב אחרון בלי טעות, וכל סוג טעות שנמצא קודם חופש בכל הסט.**")
        else:
            lines.append("- הבא: מדגם חדש (resample).")
    with open(rp, "w", encoding="utf-8") as f:
        f.write(body + "\n".join(lines) + "\n")


# ---- the insert guard ----------------------------------------------------------

def load_gate_pass(out_dir: str) -> set[tuple[str, str, str]]:
    """The calls a site insert may take from this gate run, as
    (source_id[:11], TICKER, direction). Raises SystemExit unless the run passed:
    decisions unchanged since the run, no stop, a last sample round with no
    error, and every error kind found in earlier rounds swept."""
    need = ["manifest.json", "decisions.jsonl", "rounds.jsonl"]
    missing = [n for n in need if not os.path.exists(os.path.join(out_dir, n))]
    if missing:
        raise SystemExit(f"gate report incomplete in {out_dir}: missing {missing}")
    man = json.load(open(os.path.join(out_dir, "manifest.json"), encoding="utf-8"))
    dpath = os.path.join(out_dir, "decisions.jsonl")
    if man.get("decisions_sha256") != sha256_file(dpath):
        raise SystemExit("decisions.jsonl changed after the gate run; run the gate again")
    if (man.get("batch") or {}).get("stop"):
        raise SystemExit(f"gate run stopped: {man['batch']['stop']}")
    rounds = read_jsonl(os.path.join(out_dir, "rounds.jsonl"))
    if not rounds or rounds[-1].get("batch_verdict") != "pass":
        raise SystemExit("no passing sample round in the gate report")
    left = unswept_kinds(out_dir)
    if left:
        raise SystemExit(f"error kinds not swept across the batch: {left}")
    return {(d["source_id"][:11], d["ticker"].upper(), d["direction"])
            for d in read_jsonl(dpath) if d.get("site_candidate")}


# ---- CLI --------------------------------------------------------------------

def load_config(path: str) -> dict:
    with open(path or DEFAULT_CONFIG, encoding="utf-8") as f:
        return json.load(f)


def cmd_run(a) -> int:
    cfg = load_config(a.config)
    calls = read_rows(a.calls)
    ctx = Context.from_files(a.sources, a.prices, a.coins, a.on_site)
    base = os.path.dirname(os.path.abspath(a.config or DEFAULT_CONFIG))
    dec = decide(calls, ctx, cfg, base_dir=a.stage_dir or base)
    history = read_jsonl(a.history) if a.history and os.path.exists(a.history) else []
    batch = batch_checks(dec, cfg, history)
    inputs = {"calls": a.calls, "sources": a.sources, "prices": a.prices, "coins": a.coins,
              "on_site": a.on_site}
    manifest = {
        "batch_name": a.name or os.path.basename(os.path.normpath(a.out)),
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": sorted({d["source"] for d in dec}),
        "calls_sha256": sha256_file(a.calls),
        "inputs": {k: {"path": v, "sha256": sha256_file(v)} for k, v in inputs.items() if v},
        "stages": [{"name": s["name"], "file": s["file"]} for s in cfg.get("stages", [])
                   if s.get("enabled", True)],
        "config_version": cfg.get("version"),
        "words": WORDS_INFO,
        "reader": a.reader, "note": a.note,
    }
    m = write_outputs(a.out, calls, dec, batch, cfg, manifest)
    if a.history:
        with open(a.history, "a", encoding="utf-8") as f:
            f.write(json.dumps({"batch": m["batch_name"], "created_utc": m["created_utc"],
                                "sources": m["sources"], "calls": len(dec),
                                "candidate_share": batch["candidate_share"]}) + "\n")
    print(json.dumps({"out": a.out, **m["counts"], "batch": batch}, indent=1,
                     ensure_ascii=False, default=str))
    return 2 if batch.get("stop") else 0


def cmd_score(a) -> int:
    res = score(a.out, a.labels or os.path.join(a.out, "sample_labels.csv"), load_config(a.config))
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0 if res["batch_verdict"] == "pass" else 1


def cmd_sweep(a) -> int:
    print(json.dumps(record_sweep(a.out, a.kind, a.searched, a.found, a.fixed, a.note),
                     ensure_ascii=False))
    return 0


def cmd_resample(a) -> int:
    print(json.dumps(resample(a.out, load_config(a.config), a.decisions), indent=1))
    return 0


def cmd_words(a) -> int:
    """Keep only phrase / class / status / ruled (examples hold quote text,
    which stays out of the public repo) and the source version + hash."""
    data = json.load(open(a.src, encoding="utf-8"))
    words = [{k: w[k] for k in ("phrase", "class", "status", "ruled", "patterns") if k in w}
             for w in data.get("words", [])]
    out = {"version": data.get("version"), "source_sha256": sha256_file(a.src),
           "source_page": data.get("source_page"), "words": words}
    with open(WORDS_FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"words v{out['version']}: {len(words)} phrases -> {WORDS_FILE}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--calls", required=True, help="JSONL or CSV, one call per row")
    r.add_argument("--out", required=True)
    r.add_argument("--config", default="")
    r.add_argument("--sources", default="", help="source_id,text,title,publish_date")
    r.add_argument("--prices", default="", help="ticker,date,close (unadjusted)")
    r.add_argument("--coins", default="", help="one coin ticker per line")
    r.add_argument("--on-site", dest="on_site", default="", help="id,source_id,ticker,direction")
    r.add_argument("--history", default="", help="JSONL of earlier batches (appended)")
    r.add_argument("--stage-dir", default="", help="base folder for stage verdict files")
    r.add_argument("--name", default="")
    r.add_argument("--reader", default="", help="reader prompt/model that made the calls")
    r.add_argument("--note", default="")
    r.set_defaults(fn=cmd_run)
    s = sub.add_parser("score")
    s.add_argument("--out", required=True)
    s.add_argument("--labels", default="")
    s.add_argument("--config", default="")
    s.set_defaults(fn=cmd_score)
    w = sub.add_parser("sweep", help="record what was searched across the batch for one error kind")
    w.add_argument("--out", required=True)
    w.add_argument("--kind", required=True)
    w.add_argument("--searched", required=True)
    w.add_argument("--found", type=int, required=True)
    w.add_argument("--fixed", type=int, required=True)
    w.add_argument("--note", default="")
    w.set_defaults(fn=cmd_sweep)
    m = sub.add_parser("resample", help="fresh blind sample for the next round")
    m.add_argument("--out", required=True)
    m.add_argument("--config", default="")
    m.add_argument("--decisions", default="", help="decisions.jsonl of the re-run after fixes")
    m.set_defaults(fn=cmd_resample)
    wd = sub.add_parser("words", help="copy the versioned word list here (phrase, class, status only)")
    wd.add_argument("--from", dest="src", required=True)
    wd.set_defaults(fn=cmd_words)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
