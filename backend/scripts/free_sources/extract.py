"""Two model passes: extract candidate predictions, then judge each one.

Pass 1 (extract_v1.md) reads whole documents and returns the author's own
calls with a verbatim quote. Pass 2 is the production prediction judge
prompt, byte-identical (judge_v2_guideline.md, the prompt that scored 87%
against human labels in the classifier evaluation). A candidate is kept
only when the judge says it is valid AND agrees on the direction.

Between the passes, cheap deterministic checks drop anything the model got
wrong in a way code can see: a quote that is not in the document, a ticker
that is not a ticker, a direction that is not bullish/bearish.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import common

HERE = Path(__file__).resolve().parent
EXTRACT_PROMPT = HERE / "extract_v1.md"
JUDGE_PROMPT = HERE / "judge_v2_guideline.md"
JUDGE_SHA10 = "82fe06b6d9"          # sha256 prefix of the evaluated judge prompt

CONTEXT_CHARS = 1200                # same cut as the judge and the eval
MAX_QUOTE_CHARS = 280               # we keep one short quote per call, no more
MAX_PER_DOC = 6
JUDGE_BATCH = 10
EXTRACT_BATCH_CHARS = 40_000
EXTRACT_BATCH_DOCS = 4

CRYPTO = {"BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "BNB", "AVAX", "LINK",
          "LTC", "DOT", "ZEC", "XMR", "HYPE", "SUI", "TON"}
NOT_TICKERS = {"USD", "EUR", "GBP", "JPY", "CAD", "AUD", "NZD", "CHF", "CNY",
               "HKD", "SGD", "CEO", "IPO", "ETF", "GDP", "CPI", "EPS",
               "USA", "FED", "SEC", "NYSE", "FCF", "IRR"}
_TICKER_RE = re.compile(r"^[A-Z]{1,5}(?:[.\-][A-Z])?$")

PLATFORM_LABEL = {"newsletter": "Newsletter article", "bluesky": "Bluesky post"}


def judge_prompt_ok() -> bool:
    return hashlib.sha256(JUDGE_PROMPT.read_bytes()).hexdigest().startswith(JUDGE_SHA10)


# ── text matching ──────────────────────────────────────────────────────────
_PUNCT = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                        "–": "-", "—": "-", " ": " "})


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").translate(_PUNCT)).strip().lower()


def quote_in_text(quote: str, text: str) -> bool:
    """True when the quote was really copied from the text. Allows an
    ellipsis in the quote as long as every piece is found."""
    q, t = norm(quote), norm(text)
    if not q:
        return False
    if q in t:
        return True
    pieces = [p.strip(" .") for p in re.split(r"\.\.\.|…", q)]
    pieces = [p for p in pieces if len(p) >= 25]
    return bool(pieces) and all(p in t for p in pieces)


def context_around(quote: str, text: str, width: int = CONTEXT_CHARS) -> str:
    """The stretch of text around the quote that the judge gets to read."""
    if len(text) <= width:
        return text
    probe = norm(quote)[:40]
    low = text.translate(_PUNCT).lower()
    i = low.find(probe) if probe else -1
    if i < 0:                                   # whitespace differs; best effort
        i = low.find(probe[:20]) if probe else -1
    if i < 0:
        return text[:width]
    start = max(0, i - (width - len(quote)) // 2)
    return text[start:start + width]


# ── pass 1: extraction ─────────────────────────────────────────────────────
def render_documents(docs: list[dict]) -> str:
    parts = []
    for d in docs:
        pub = d["published"].date().isoformat() if d.get("published") else "unknown"
        parts.append(
            f"### Document id={d['id']}\n"
            f"Type: {PLATFORM_LABEL.get(d['source'], d['source'])}\n"
            f"Author: {d.get('author') or 'unknown'}\n"
            f"Published: {pub}\n"
            + (f"Title: {d['title']}\n" if d.get("title") else "")
            + f"Text:\n{d['text']}\n")
    return "DOCUMENTS:\n\n" + "\n".join(parts)


def batch_documents(docs: list[dict], max_chars: int = EXTRACT_BATCH_CHARS,
                    max_docs: int = EXTRACT_BATCH_DOCS) -> list[list[dict]]:
    out, cur, size = [], [], 0
    for d in docs:
        n = len(d["text"])
        if cur and (size + n > max_chars or len(cur) >= max_docs):
            out.append(cur)
            cur, size = [], 0
        cur.append(d)
        size += n
    if cur:
        out.append(cur)
    return out


def clean_candidate(raw: dict, docs_by_id: dict) -> tuple[dict | None, str]:
    """Deterministic checks on one extracted object. Returns (candidate, "")
    or (None, reason)."""
    try:
        doc = docs_by_id[int(raw.get("doc"))]
    except (TypeError, ValueError, KeyError):
        return None, "unknown_doc"
    ticker = str(raw.get("ticker") or "").upper().lstrip("$").strip()
    if not _TICKER_RE.match(ticker) or ticker in NOT_TICKERS:
        return None, "bad_ticker"
    direction = str(raw.get("direction") or "").lower()
    if direction not in ("bullish", "bearish"):
        return None, "bad_direction"
    quote = re.sub(r"\s+", " ", str(raw.get("quote") or "")).strip()
    if not quote_in_text(quote, doc["text"]):
        return None, "quote_not_in_text"
    target = raw.get("target_price")
    try:
        target = float(target) if target is not None else None
    except (TypeError, ValueError):
        target = None
    cap = 10_000_000 if ticker in CRYPTO else 100_000
    if target is not None and not (0.01 < target < cap):
        target = None
    horizon = raw.get("horizon_days")
    try:
        horizon = int(horizon) if horizon is not None else None
    except (TypeError, ValueError):
        horizon = None
    if horizon is not None and not (1 <= horizon <= 3650):
        horizon = None
    # An anchor must be visible to code as well: a target, a horizon, or at
    # least a number in the quote ("up 50%", "3x"). "Will grind higher over
    # the coming decade" has none and cannot be scored.
    if target is None and horizon is None and not re.search(r"\d", quote):
        return None, "no_anchor"
    return ({"doc": doc["id"], "ticker": ticker, "direction": direction,
             "target_price": target, "horizon_days": horizon,
             "quote": quote[:MAX_QUOTE_CHARS],
             "context": context_around(quote, doc["text"])}, "")


def extract(docs: list[dict], call=None, stats: dict | None = None) -> list[dict]:
    """Pass 1 over all documents. Each doc needs id, source, text and may
    carry author, title, published."""
    template = EXTRACT_PROMPT.read_text(encoding="utf-8")
    stats = stats if stats is not None else {}
    by_id = {d["id"]: d for d in docs}
    out = []
    for batch in batch_documents(docs):
        prompt = template.replace("{documents}", render_documents(batch))
        raw = common.ask_json_array(prompt, call=call, tag="extract")
        per_doc: dict[int, set] = {}
        for obj in raw:
            if not isinstance(obj, dict):
                continue
            stats["extracted_raw"] = stats.get("extracted_raw", 0) + 1
            cand, why = clean_candidate(obj, by_id)
            if not cand:
                stats[f"drop_{why}"] = stats.get(f"drop_{why}", 0) + 1
                continue
            seen = per_doc.setdefault(cand["doc"], set())
            if cand["ticker"] in seen or len(seen) >= MAX_PER_DOC:
                stats["drop_duplicate"] = stats.get("drop_duplicate", 0) + 1
                continue
            seen.add(cand["ticker"])
            out.append(cand)
    return out


# ── pass 2: the judge (same rendering as prediction_judge/judge.py) ────────
def render_candidates(cands: list[dict]) -> str:
    parts = []
    for c in cands:
        parts.append(
            f"### Candidate id={c['id']}\n"
            f"Ticker: {c['ticker']}\nPlatform: {c['platform']}\n"
            f"Extracted quote: {c['quote'] or '(none)'}\n"
            f"Surrounding text: {(c['context'] or '')[:CONTEXT_CHARS]}\n")
    return "CANDIDATES:\n\n" + "\n".join(parts)


def judge(cands: list[dict], docs_by_id: dict, call=None,
          stats: dict | None = None) -> list[dict]:
    """Pass 2. Returns the candidates the judge accepts with the same
    direction, each with `judge_reason` added. Rejections are counted in
    stats under judge_<reason>."""
    template = JUDGE_PROMPT.read_text(encoding="utf-8")
    stats = stats if stats is not None else {}
    numbered = []
    for i, c in enumerate(cands, 1):
        src = docs_by_id[c["doc"]]["source"]
        numbered.append({**c, "id": i, "platform": PLATFORM_LABEL.get(src, src)})
    kept = []
    for i in range(0, len(numbered), JUDGE_BATCH):
        batch = numbered[i:i + JUDGE_BATCH]
        prompt = template.replace("{candidates}", render_candidates(batch))
        answers = {}
        for a in common.ask_json_array(prompt, call=call, tag="judge"):
            try:
                answers[int(a["id"])] = a
            except (TypeError, ValueError, KeyError):
                continue
        for c in batch:
            a = answers.get(c["id"])
            if a is None:                      # judge skipped it: not accepted
                stats["judge_missing"] = stats.get("judge_missing", 0) + 1
                continue
            reason = str(a.get("reason") or "other")
            if not a.get("valid"):
                stats[f"judge_{reason}"] = stats.get(f"judge_{reason}", 0) + 1
                continue
            if a.get("direction") != c["direction"]:
                stats["judge_direction_mismatch"] = stats.get("judge_direction_mismatch", 0) + 1
                continue
            keep = {k: v for k, v in c.items() if k not in ("id", "platform")}
            keep["judge_reason"] = reason
            kept.append(keep)
    stats["judge_valid"] = stats.get("judge_valid", 0) + len(kept)
    return kept


def find_predictions(docs: list[dict], call=None, stats: dict | None = None) -> list[dict]:
    """Both passes. Returns accepted predictions (doc, ticker, direction,
    target_price, horizon_days, quote, context, judge_reason)."""
    if not docs:
        return []
    stats = stats if stats is not None else {}
    cands = extract(docs, call=call, stats=stats)
    stats["candidates"] = stats.get("candidates", 0) + len(cands)
    if not cands:
        return []
    return judge(cands, {d["id"]: d for d in docs}, call=call, stats=stats)
