"""One Wall Street action, one row (2026-12-23).

A 100-row check of Wall Street calls (project folder wallst-source-check/) and a
read-only count over all 568,712 rows found two kinds of copies, almost all from
the old FMP grades backfill (2012-2023):

  D1  the same action stored more than once: same forecaster, ticker,
      direction, action words and target, dates a day or three apart.
      128,986 extra rows.
  D2  the same action stored again on another listing of the same company
      (NFC.DE for NFLX, APC.DE for AAPL, ...). 127,282 rows.

Both kinds live inside ONE forecaster profile, so the 2026-12-10 profile merge
(PR 75) could not see them. This module holds the pure rules, shared by:

  * the gate that stops new copies at insert time (``copy_reason``),
  * the one-off fix script (scripts/wallst_fix_2026_12_25.py),
  * the nightly check (jobs/replay_check.py).

Nothing here writes to the database.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Iterable

# Feeds whose rows are Wall Street analyst actions. Same list as the
# leaderboard's Wall St source filter (routers/leaderboard.py).
WALLST_FEEDS = (
    "massive_benzinga", "benzinga_api", "fmp_ratings", "fmp_grades", "fmp_pt",
    "fmp_daily_grades", "alphavantage", "benzinga_rss", "marketbeat_rss", "yfinance",
)

# Days between two rows of one action. The check found copies 1-3 days apart
# (feeds stamp the note date, the publish date or the next trading day).
COPY_WINDOW_DAYS = 3

# Exchange suffixes seen on Wall St rows (same list as the count script).
SUFFIX_RE = re.compile(
    r"\.(DE|F|L|PA|HK|MX|MC|TO|V|SA|MI|BR|NE|HE|AS|SW|ST|CO|OL|IR|VI|AX|NZ|SI|KS|T|BE|DU|"
    r"HM|MU|SG|WA|LS|BA|SN|JO|TW|IL|BK|NS|BO|CN|XC|VX)$"
)
LONDON_LINE_RE = re.compile(r"^0[A-Z0-9]{3}\.L$")   # London "0XXX.L" lines of US stocks
# Any other exchange code (.TA, .KL, ...): two or more letters after the dot.
# US share classes have ONE letter (BRK.B, RDS.A), so they never match.
OTHER_EXCHANGE_RE = re.compile(r"\.[A-Z]{2,}$")

# Which copy of an action stays, best first. Benzinga rows carry the article id
# and a dated source; the FMP backfill is where the copies came from.
FEED_RANK = {"massive_benzinga": 0, "benzinga_api": 0, "benzinga_rss": 0}
_DEFAULT_FEED_RANK = 1
_FMP_FEEDS = {"fmp_grades", "fmp_ratings", "fmp_pt", "fmp_daily_grades"}

LISTING_MAP_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "listing_map.json")


def is_listing_ticker(ticker: str | None) -> bool:
    """True for an exchange-suffixed or London 0XXX.L ticker."""
    t = (ticker or "").upper()
    return bool(SUFFIX_RE.search(t) or LONDON_LINE_RE.match(t) or OTHER_EXCHANGE_RE.search(t))


def action_key(context: str | None) -> str:
    """The action words of a Wall St context line, lower case.

    ``"Goldman Sachs: Bullish — Upgraded to Buy on NFLX. Target: $400.00"``
    -> ``"bullish - upgraded to buy"``. Everything between the first ':' and
    ' on ' (the format of jobs/context_formatter.format_context).
    """
    c = context or ""
    c = c.split(":", 1)[1] if ":" in c else c
    c = c.split(" on ", 1)[0]
    return re.sub(r"\s+", " ", c.replace("\u2014", "-")).strip().lower()


def target_key(target) -> float | None:
    return None if target is None else round(float(target), 2)


def feed_rank(verified_by: str | None) -> int:
    if verified_by in FEED_RANK:
        return FEED_RANK[verified_by]
    if verified_by in _FMP_FEEDS:
        return 2
    return _DEFAULT_FEED_RANK


def _as_date(d):
    if d is None:
        return None
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d)[:10])


def keeper_sort_key(row: dict):
    """The copy that stays sorts first: Benzinga before other feeds before FMP,
    then the earliest date (the day the action was first reported), then the
    lowest id. The verdict is never part of the rule, so the choice cannot
    favour a hit over a miss."""
    return (feed_rank(row.get("verified_by")), _as_date(row["prediction_date"]), row["id"])


def find_same_action_clusters(rows: Iterable[dict], window_days: int = COPY_WINDOW_DAYS) -> list[list[dict]]:
    """D1: groups of rows that are one action stored more than once.

    Rows match on forecaster_id, ticker, direction, action words and target;
    inside a match, dates are chained with gaps of at most ``window_days``.
    Each returned cluster has 2+ rows, keeper first (``keeper_sort_key``).
    Rows need: id, forecaster_id, ticker, direction, prediction_date, context,
    target_price, verified_by.
    """
    groups = defaultdict(list)
    for r in rows:
        if r.get("prediction_date") is None:
            continue
        groups[(r["forecaster_id"], (r["ticker"] or "").upper(), r["direction"],
                action_key(r.get("context")), target_key(r.get("target_price")))].append(r)
    out = []
    for ids in groups.values():
        if len(ids) < 2:
            continue
        ids.sort(key=lambda x: (_as_date(x["prediction_date"]), x["id"]))
        cl = [ids[0]]
        for x in ids[1:]:
            if (_as_date(x["prediction_date"]) - _as_date(cl[-1]["prediction_date"])).days <= window_days:
                cl.append(x)
            else:
                if len(cl) > 1:
                    out.append(sorted(cl, key=keeper_sort_key))
                cl = [x]
        if len(cl) > 1:
            out.append(sorted(cl, key=keeper_sort_key))
    return out


def learn_listing_map(rows: Iterable[dict], window_days: int = COPY_WINDOW_DAYS,
                      min_events: int = 3, min_share: float = 0.8) -> tuple[dict, dict]:
    """D2: learn which main ticker each foreign listing copies, from the data.

    For every row on a listing ticker, look for rows by the same forecaster
    with the same direction, action words and target within ``window_days``
    on a main (unsuffixed) ticker. A listing maps to the main ticker that is
    such a sibling in at least ``min_share`` of its ``min_events``+ rows.
    Returns (map listing -> main, candidates row_id -> set of sibling tickers).
    Unmapped listings (real home-market lines such as a German analyst's SAP.DE)
    are left alone.
    """
    rows = [r for r in rows if r.get("prediction_date") is not None]
    sib = defaultdict(list)
    for r in rows:
        if not is_listing_ticker(r["ticker"]):
            sib[(r["forecaster_id"], r["direction"], action_key(r.get("context")),
                 target_key(r.get("target_price")))].append((_as_date(r["prediction_date"]), (r["ticker"] or "").upper()))
    n_events, n_clear, co, co_clear = Counter(), Counter(), defaultdict(Counter), defaultdict(Counter)
    cand = {}
    for r in rows:
        t = (r["ticker"] or "").upper()
        if not is_listing_ticker(t):
            continue
        d0 = _as_date(r["prediction_date"])
        c = {t2 for (d2, t2) in sib.get((r["forecaster_id"], r["direction"], action_key(r.get("context")),
                                          target_key(r.get("target_price"))), [])
             if abs((d2 - d0).days) <= window_days}
        cand[r["id"]] = c
        n_events[t] += 1
        for t2 in c:
            co[t][t2] += 1
        if len(c) == 1:              # one candidate only: not a bulk day of the same action on many stocks
            n_clear[t] += 1
            co_clear[t][next(iter(c))] += 1
    mapping = {}
    for t, n in n_clear.items():
        if not co_clear[t]:
            continue
        main, k = co_clear[t].most_common(1)[0]
        # n>=3 clear events, the main ticker in >=80% of them, and present in
        # at least half of ALL the listing's events (KO.BA -> BOLV came from
        # bulk days where one firm repeated an action on dozens of stocks)
        if n >= min_events and k >= min_share * n and co[t][main] >= 0.5 * n_events[t]:
            mapping[t] = main
    learn_listing_map.last_evidence = {t: (n_events[t], n_clear[t], co_clear[t][m]) for t, m in mapping.items()}
    return mapping, cand


def plan_copies(rows: list[dict], listing_map: dict | None = None) -> dict[int, dict]:
    """Which rows to hide, and which row each one copies.

    Returns {hidden_row_id: {"kept_id": id, "rule": "same_action" | "other_listing"}}.
    Order: first D1 inside each ticker, then D2 listing rows whose mapped main
    ticker carries the same action (the main-ticker row is the keeper, so a
    listing row never stays when its main-ticker twin exists).
    """
    by_id = {r["id"]: r for r in rows}
    hide: dict[int, dict] = {}
    for cl in find_same_action_clusters(rows):
        keep = cl[0]["id"]
        for r in cl[1:]:
            hide[r["id"]] = {"kept_id": keep, "rule": "same_action"}
    if listing_map is None:
        listing_map, _ = learn_listing_map(rows)
    # index main-ticker keepers by (forecaster, direction, action, target)
    main_rows = defaultdict(list)
    for r in rows:
        if r.get("prediction_date") is None or is_listing_ticker(r["ticker"]) or r["id"] in hide:
            continue
        main_rows[(r["forecaster_id"], (r["ticker"] or "").upper(), r["direction"],
                   action_key(r.get("context")), target_key(r.get("target_price")))].append(r)
    for r in rows:
        t = (r["ticker"] or "").upper()
        if r.get("prediction_date") is None or t not in listing_map:
            continue
        k = (r["forecaster_id"], listing_map[t], r["direction"], action_key(r.get("context")),
             target_key(r.get("target_price")))
        d0 = _as_date(r["prediction_date"])
        twins = [m for m in main_rows.get(k, []) if abs((_as_date(m["prediction_date"]) - d0).days) <= COPY_WINDOW_DAYS]
        if twins:
            keep = sorted(twins, key=keeper_sort_key)[0]["id"]
            hide[r["id"]] = {"kept_id": keep, "rule": "other_listing"}
    # a hidden row must never be another hidden row's keeper
    for hid, h in hide.items():
        k = h["kept_id"]
        seen = {hid}
        while k in hide and k not in seen:
            seen.add(k)
            k = hide[k]["kept_id"]
        h["kept_id"] = k
    assert all(h["kept_id"] in by_id and h["kept_id"] not in hide for h in hide.values())
    return hide


# ---------------------------------------------------------------- direction in the text

_BULL = ("strong buy", "buy", "outperform", "overweight", "accumulate", "positive", "add", "conviction buy",
         "top pick", "long-term buy", "speculative buy", "market outperform", "sector outperform", "bullish")
_BEAR = ("strong sell", "sell", "underperform", "underweight", "reduce", "negative", "market underperform",
         "sector underperform", "bearish")
_NEUT = ("hold", "neutral", "equal weight", "equal-weight", "market perform", "sector perform", "in-line",
         "in line", "peer perform", "sector weight", "mixed")


def _word_direction(words: str) -> str | None:
    for lst, d in ((_BEAR, "bearish"), (_NEUT, "neutral"), (_BULL, "bullish")):
        if any(re.search(rf"\b{re.escape(w)}\b", words) for w in lst):
            return d
    return None


def text_directions(context: str | None) -> set[str]:
    """The directions a Wall St context line states (empty set if unclear).

    Two readings: the sentiment word the context formatter writes after the
    colon ("Bullish -", "Bearish -", "Neutral -"), and the rating the call ends
    on ("... to Buy", "Maintains Underweight rating", "Hold -> Buy"). They can
    differ ("Bearish - Downgraded to Hold"), so both are returned. A re-score
    must not build a new verdict on a stored direction that is in NEITHER
    reading (check 4 found 3 of 47 such rows; the 12-23 dry run sample found
    16 of 39 verdict changes)."""
    a = action_key(context)
    out = set()
    for word in ("bullish", "bearish", "neutral"):
        if a.startswith(word):
            out.add(word)
            a = a[len(word):].lstrip(" -")
            break
    if "\u2192" in a or "->" in a:
        words = re.split(r"\u2192|->", a)[-1]
    else:
        m = re.search(r"(?:\bto|\bwith|maintains|reaffirms|reiterates|initiates|resumed coverage with)\s+(.+?)(?: rating|$)", a)
        words = m.group(1) if m else a
    d = _word_direction(words.strip())
    if d:
        out.add(d)
    return out


def direction_contradicts_text(direction: str | None, context: str | None) -> bool:
    ds = text_directions(context)
    return bool(ds) and direction not in ds


# ---------------------------------------------------------------- insert gate

_listing_map_cache: dict | None = None


def load_listing_map(path: str = LISTING_MAP_PATH) -> dict:
    """The learned listing -> main ticker map (written by the fix script's dry
    run, committed as backend/data/listing_map.json). Empty if missing."""
    global _listing_map_cache
    if _listing_map_cache is None:
        try:
            with open(path) as fh:
                _listing_map_cache = {k.upper(): v.upper() for k, v in json.load(fh).get("map", {}).items()}
        except (OSError, ValueError):
            _listing_map_cache = {}
    return _listing_map_cache


def gate_enabled() -> bool:
    return os.environ.get("WALLST_COPY_GATE", "on").lower() in ("on", "true", "1", "yes")


def copy_reason(db, *, ticker: str, forecaster_id: int, direction: str, prediction_date,
                context: str | None, target_price=None) -> str | None:
    """Gate for a NEW Wall St row: return why it is a copy, or None to insert.

    * ``same_action``: the forecaster already has this ticker, direction,
      action words and target within COPY_WINDOW_DAYS.
    * ``other_listing``: the ticker is a foreign listing of a mapped company
      and the same action exists on the main ticker within the window.
    The existing ±24 h check (jobs/prediction_validator.prediction_exists_cross_scraper)
    stays; this one adds the 3-day window, the action words and listings.
    """
    if not gate_enabled() or not prediction_date:
        return None
    from sqlalchemy import text as sql_text
    from utils.ticker import canonical_ticker

    t = canonical_ticker(ticker)
    d0 = _as_date(prediction_date)
    lo, hi = d0 - timedelta(days=COPY_WINDOW_DAYS), d0 + timedelta(days=COPY_WINDOW_DAYS + 1)
    want_action, want_target = action_key(context), target_key(target_price)
    tickers = [t]
    main = load_listing_map().get(t)
    if main:
        tickers.append(main)
    rows = db.execute(sql_text("""
        SELECT ticker, context, target_price FROM predictions
        WHERE forecaster_id = :fid AND direction = :d AND ticker = ANY(:t)
          AND prediction_date >= :lo AND prediction_date < :hi
        LIMIT 50
    """), {"fid": forecaster_id, "d": direction, "t": tickers, "lo": lo, "hi": hi}).fetchall()
    for tk, ctx, tg in rows:
        if action_key(ctx) == want_action and target_key(tg) == want_target:
            return "same_action" if (tk or "").upper() == t else "other_listing"
    return None
