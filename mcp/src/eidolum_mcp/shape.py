"""Turn raw Eidolum API responses into what this server is allowed to share.

Every tool output is built field by field from an allowlist. Nothing from the
API passes through untouched. The rules:

* Only numbers Eidolum computes itself: accuracy, right/close/wrong counts,
  return above the S&P 500, rankings, plus a call's direction and dates.
* Never market prices, price targets, quotes, headlines, article links or
  which data provider a call came from. Those belong to third parties.
* Never anything about site users (emails, accounts, usernames).
* Links point to eidolum.com only.

``assert_safe`` runs on every tool output as a second line of defence.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

from . import evidence as ev
from .client import SITE_BASE

DISCLAIMER = (
    "Eidolum reports what public forecasters said and how those calls turned out. "
    "Past accuracy does not predict future results. This is not investment advice."
)

ACCURACY_NOTE = (
    "Accuracy counts a right call as 1, a close call as 1/2 and a wrong call as 0, "
    "over calls whose time window has ended."
)

_SOURCE_LABELS = {
    "institutional": "Wall St",
    "article": "Wall St",
    "youtube": "YouTube",
    "x": "X",
    "twitter": "X",
    "reddit": "Reddit",
    "stocktwits": "StockTwits",
    "congress": "Congress",
    "insider": "Insider",
}

_DIRECTIONS = {"bullish": "up", "bearish": "down", "neutral": "neutral"}

_RESULTS = {
    "hit": "right",
    "correct": "right",
    "near": "close",
    "miss": "wrong",
    "incorrect": "wrong",
    "pending": "open",
}

# Key names that must never appear in a tool output.
FORBIDDEN_KEYS = frozenset(
    {
        "target_price",
        "entry_price",
        "price",
        "previous_target",
        "trigger_price",
        "avg_target",
        "avg_target_price",
        "target",
        "actual_return",
        "avg_return",
        "exact_quote",
        "context",
        "source_verbatim_quote",
        "evaluation_summary",
        "description",
        "source_url",
        "archive_url",
        "timestamp_url",
        "logo_url",
        "channel_url",
        "source_title",
        "verified_by",
        "primary_verified_by",
        "source_platform_id",
        "email",
        "username",
        "user_id",
        "display_name",
    }
)


# ── small helpers ────────────────────────────────────────────────────────────


def site_url(path: str) -> str:
    return SITE_BASE + path


def forecaster_url(forecaster_id: int | None) -> str | None:
    return (
        site_url(f"/forecaster/{int(forecaster_id)}")
        if forecaster_id is not None
        else None
    )


def ticker_url(ticker: str) -> str:
    return site_url(f"/asset/{quote(ticker.upper(), safe='')}")


def call_url(prediction_id: int | None) -> str | None:
    return (
        site_url(f"/prediction/{int(prediction_id)}")
        if prediction_id is not None
        else None
    )


def source_label(raw: str | None) -> str | None:
    if not raw:
        return None
    return _SOURCE_LABELS.get(raw.lower(), raw.replace("_", " ").title())


def direction_label(raw: str | None) -> str | None:
    return _DIRECTIONS.get((raw or "").lower(), raw)


def result_label(raw: str | None) -> str | None:
    return _RESULTS.get((raw or "").lower(), raw)


def day(raw: str | None) -> str | None:
    """ISO timestamp -> YYYY-MM-DD."""
    return raw[:10] if isinstance(raw, str) and raw else None


def num(raw: Any) -> float | int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return raw
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _drop_none(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _text(raw: Any) -> str | None:
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def accuracy_or_none(acc: Any, scored: Any) -> float | int | None:
    """The API reports 0.0 accuracy for forecasters with no scored calls.
    That reads as "always wrong", so show no accuracy at all instead."""
    n = num(scored)
    if n is not None and n <= 0:
        return None
    return num(acc)


# The sector names the leaderboard filter accepts (exact, case-sensitive in
# the API). Anything else silently returns an empty board, so names are
# mapped here first: any case, GICS names and common short forms.
SECTORS = (
    "Technology",
    "Healthcare",
    "Financial Services",
    "Energy",
    "Consumer Cyclical",
    "Consumer Defensive",
    "Industrials",
    "Communication Services",
    "Real Estate",
    "Utilities",
    "Basic Materials",
    "Crypto",
)

_SECTOR_ALIASES = {
    **{s.lower(): s for s in SECTORS},
    "tech": "Technology",
    "information technology": "Technology",
    "it": "Technology",
    "semiconductors": "Technology",
    "software": "Technology",
    "health care": "Healthcare",
    "health": "Healthcare",
    "biotech": "Healthcare",
    "pharma": "Healthcare",
    "financials": "Financial Services",
    "financial": "Financial Services",
    "finance": "Financial Services",
    "banks": "Financial Services",
    "banking": "Financial Services",
    "consumer discretionary": "Consumer Cyclical",
    "discretionary": "Consumer Cyclical",
    "consumer staples": "Consumer Defensive",
    "staples": "Consumer Defensive",
    "industrial": "Industrials",
    "communication": "Communication Services",
    "communications": "Communication Services",
    "telecom": "Communication Services",
    "telecommunications": "Communication Services",
    "media": "Communication Services",
    "realestate": "Real Estate",
    "reits": "Real Estate",
    "reit": "Real Estate",
    "utility": "Utilities",
    "materials": "Basic Materials",
    "basic materials": "Basic Materials",
    "cryptocurrency": "Crypto",
    "cryptocurrencies": "Crypto",
    "crypto assets": "Crypto",
}


def normalize_sector(raw: str) -> str | None:
    """Map a sector name to the one the API filters on, or None if unknown."""
    words = raw.replace("&", " ").replace("-", " ").replace("_", " ").lower().split()
    key = " ".join(w for w in words if w not in ("and", "sector"))
    return _SECTOR_ALIASES.get(key)


INACTIVE_AFTER_DAYS = 30

# Fewest scored calls on one ticker before a record is listed as "most accurate".
MIN_TICKER_CALLS = 10

FEED_GAP_NOTE = (
    "No new calls recorded since {d}, but Eidolum's feed for this forecaster "
    "stopped delivering around then, so this does not show whether they "
    "stopped publishing. Do not call them inactive."
)


def activity(
    is_dormant: Any, last_call: Any, today: date | None
) -> dict[str, Any]:
    """still_active + an explanation when the answer is "we can't tell".

    The API marks a forecaster dormant only when the feed that covers them
    kept running for 30+ days after their last call. If it says "not
    dormant" although the last call is older than 30 days, the gap is ours
    (a data feed stopped), so the honest answer is unknown, not active.
    """
    if not isinstance(is_dormant, bool):
        return {}
    if is_dormant:
        return {"still_active": False}
    last = ev._parse_day(last_call)
    if today and last and last < today - timedelta(days=INACTIVE_AFTER_DAYS):
        return {
            "still_active": "unknown",
            "activity_note": FEED_GAP_NOTE.format(d=last.isoformat()),
        }
    return {"still_active": True}


# ── per-endpoint shapers ─────────────────────────────────────────────────────


def search_row(r: dict[str, Any]) -> dict[str, Any]:
    """One row of GET /api/analysts?q=."""
    # On this endpoint total_predictions is the scored count, same as scored_predictions.
    # Older API versions computed "accuracy" with close calls as wrong (unlike
    # the profile). Show it only when the API says it uses the site-wide
    # three-tier definition, so search and profile can never disagree.
    acc = (
        accuracy_or_none(r.get("accuracy"), r.get("scored_predictions"))
        if r.get("accuracy_basis") == "three_tier"
        else None
    )
    return _drop_none(
        {
            "id": r.get("id"),
            "name": r.get("name"),
            "source": source_label(r.get("platform")),
            "firm": _text(r.get("firm")),
            "accuracy_pct": acc,
            "scored_calls": num(r.get("scored_predictions")),
            "sample_warning": ev.sample_warning(
                num(r.get("scored_predictions")), "scored calls", in_period=False
            ),
            "last_call_date": day(r.get("most_recent")),
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


def leaderboard_row(r: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """One row of GET /api/leaderboard."""
    sectors = [
        _drop_none(
            {
                "sector": s.get("sector"),
                "accuracy_pct": accuracy_or_none(s.get("accuracy"), s.get("count")),
                "scored_calls": num(s.get("count")),
            }
        )
        for s in (r.get("sector_strengths") or [])[:3]
        if isinstance(s, dict)
    ]
    scored = num(r.get("evaluated_predictions", r.get("scored_count")))
    right, close, wrong = num(r.get("hits")), num(r.get("nears")), num(r.get("misses"))
    # On filtered views (sector, timeframe) the API returns filtered scored
    # counts but all-time right/close/wrong. Only show the split when it adds up.
    if None in (scored, right, close, wrong) or right + close + wrong != scored:
        right = close = wrong = None

    # `alpha_calls` is only present when the row comes from the 13-week
    # market-beating board. Without it, `alpha` is an older per-call-window
    # metric that is not comparable, so it is left out.
    alpha_calls = num(r.get("alpha_calls"))
    vs_sp500 = None
    if alpha_calls is not None:
        if r.get("alpha_direction") == "bearish":
            vs_sp500 = down_return_block(num(r.get("alpha")), int(alpha_calls))
        else:
            vs_sp500 = ev.return_block(num(r.get("alpha")), int(alpha_calls))
        if vs_sp500 is not None:
            vs_sp500["period"] = "last_2_years"

    warnings = [
        w
        for w in (
            ev.sample_warning(scored, "scored calls"),
            (vs_sp500 or {}).get("sample_warning"),
        )
        if w
    ]
    if vs_sp500:
        vs_sp500.pop("sample_warning", None)

    return _drop_none(
        {
            "rank": r.get("rank"),
            "id": r.get("id"),
            "name": r.get("name"),
            "source": source_label(r.get("platform")),
            "accuracy_pct": accuracy_or_none(r.get("accuracy_rate"), scored),
            "scored_calls": scored,
            "right": right,
            "close": close,
            "wrong": wrong,
            "return_vs_sp500": vs_sp500,
            "open_calls": num(r.get("pending_count")),
            **activity(r.get("is_dormant"), r.get("last_prediction_at"), today),
            "last_call_date": day(r.get("last_prediction_at")),
            "best_sectors": sectors or None,
            "sample_warnings": warnings or None,
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


def down_return_block(avg: float | None, n: int) -> dict[str, Any]:
    """The 13-week figure for DOWN calls: how far the stock fell behind the
    S&P 500 (the API flips the sign, so positive means the call was right)."""
    out: dict[str, Any] = {"down_calls_measured": n}
    if avg is not None and n:
        out["avg_13_week_lag_of_stock_vs_sp500_pct"] = round(avg, 2)
    warn = ev.sample_warning(n, "down calls")
    if warn:
        out["sample_warning"] = warn
    return out


def add_return_from_track(row: dict[str, Any], track: dict[str, Any] | None) -> None:
    """Fill a leaderboard row's return vs the S&P 500 from the forecaster's track record.

    Used when the 13-week board was not what ranked the rows: the track
    record carries the same 2-year 13-week average for each forecaster.
    """
    if not track or not isinstance(track.get("recent_calls"), int):
        return
    avg = track.get("beat_market_pct")
    block = ev.return_block(
        avg if isinstance(avg, (int, float)) else None, track["recent_calls"]
    )
    if block is None:
        return
    block["period"] = "last_2_years"
    warn = block.pop("sample_warning", None)
    if warn:
        row["sample_warnings"] = [*row.get("sample_warnings", []), warn]
    row["return_vs_sp500"] = block


def leaderboard_ranking(rows: list[dict[str, Any]], requested: str) -> str:
    if requested == "accuracy":
        return "accuracy (share of scored calls that were right)"
    if rows and all("alpha_calls" in r for r in rows):
        if all(r.get("alpha_direction") == "bearish" for r in rows):
            return (
                "how far the stocks they called down fell behind the S&P 500 over 13 weeks, "
                "on down calls from the last 2 years, with small samples pulled toward zero"
            )
        return (
            "13-week return above the S&P 500 on up calls from the last 2 years, with small "
            "samples pulled toward zero so a few lucky calls cannot top the board"
        )
    return "accuracy (the market-beating ranking was not available for this view)"


def forecaster_profile(
    p: dict[str, Any],
    track: dict[str, Any] | None,
    sectors: dict[str, Any] | None,
    scored_calls: list[dict[str, Any]],
    calls_complete: bool,
    recent_limit: int,
    today: date,
) -> dict[str, Any]:
    """GET /api/forecaster/{id} (+ /track-record, /sectors and scored-call pages)."""
    counts = p.get("prediction_counts") or {}
    fid = p.get("id")
    name = p.get("name") or "This forecaster"

    # NB: the API's `total_predictions` is the SCORED count; prediction_counts
    # says what each number is, so read those.
    right, close, wrong = (
        int(num(counts.get(k)) or 0) for k in ("hits", "nears", "misses")
    )
    career_acc = ev.accuracy_block(right, close, wrong)
    # Same formula as the site, rounded half up so it matches the leaderboard.
    accuracy = {
        "career": career_acc,
        **ev.accuracy_by_period(scored_calls, today, calls_complete),
    }

    returns = ev.returns_by_period(track or {}, today)
    always_up = ev.always_up_check(track)

    sector_rows = None
    if sectors and isinstance(sectors.get("sector_strengths"), list):
        sector_rows = [
            _drop_none(
                {
                    "sector": s.get("sector"),
                    "accuracy_pct": accuracy_or_none(
                        s.get("accuracy"), s.get("scored", s.get("count"))
                    ),
                    "scored_calls": num(s.get("scored", s.get("count"))),
                    "sample_warning": ev.sample_warning(
                        num(s.get("scored", s.get("count"))), "scored calls"
                    ),
                }
            )
            for s in sectors["sector_strengths"][:8]
            if isinstance(s, dict)
        ] or None

    calls = [
        prediction_row(c) for c in scored_calls[:recent_limit] if isinstance(c, dict)
    ]

    return _drop_none(
        {
            "forecaster": _drop_none(
                {
                    "id": fid,
                    "name": p.get("name"),
                    "source": source_label(p.get("platform")),
                    "firm": _text(p.get("firm")),
                    "first_call_date": day(p.get("first_prediction_date")),
                    "last_call_date": day(p.get("last_prediction_at")),
                    **activity(
                        p.get("is_dormant"), p.get("last_prediction_at"), today
                    ),
                    "open_calls": num(counts.get("pending")),
                    "all_calls_tracked": num(
                        p.get("total_all_predictions", counts.get("all"))
                    ),
                    "eidolum_url": forecaster_url(fid),
                }
            ),
            "summary": forecaster_summary(name, accuracy, returns, always_up),
            "accuracy": accuracy,
            "return_vs_sp500": returns,
            "vs_always_saying_up": always_up,
            "sectors": sector_rows,
            "recent_scored_calls": calls,
            "how_to_read": HOW_TO_READ,
            "note": DISCLAIMER,
        }
    )


HOW_TO_READ = {
    "accuracy": ACCURACY_NOTE + " Periods group calls by the date their window ended.",
    "return_vs_sp500": (
        "Each up call is measured over the same 13 weeks against the S&P 500; the number is "
        "the average gap in percentage points. It shows whether following the calls would "
        "have beaten simply holding the index, which accuracy alone does not. On a "
        "down-call board the figure is how far the stocks they called down fell behind "
        "the S&P 500 (positive = the call was right)."
    ),
    "vs_always_saying_up": (
        "Stocks rise more often than they fall, so being right on direction is easy in a "
        "rising market. This compares the forecaster's up/down calls with someone who said "
        "'up' on the same stocks and dates every time."
    ),
    "sample_warning": (
        f"Shown when a number rests on fewer than {ev.SMALL_SAMPLE} calls. Mention it when "
        "you quote that number."
    ),
    "still_active": (
        "false = no new call in 30+ days while Eidolum's feed for them kept running. "
        "'unknown' = the feed itself paused, so there is no way to tell."
    ),
}


def forecaster_summary(
    name: str,
    accuracy: dict[str, Any],
    returns: dict[str, Any] | None,
    always_up: dict[str, Any] | None,
) -> str:
    """A factual, quotable paragraph that keeps both metrics and their sample sizes together."""
    parts = []
    c = accuracy.get("career") or {}
    if c.get("scored_calls"):
        parts.append(
            f"{name} has {c['scored_calls']} scored calls: {c.get('right', 0)} right, "
            f"{c.get('close', 0)} close, {c.get('wrong', 0)} wrong ({c.get('accuracy_pct')}% accuracy)."
        )
    else:
        parts.append(f"{name} has no scored calls yet.")
    y2 = accuracy.get("last_2_years") or {}
    if y2.get("scored_calls"):
        parts.append(
            f"In the last 2 years: {y2['accuracy_pct']}% accuracy on {y2['scored_calls']} calls."
        )
    r = returns or {}
    r2, rc = r.get("last_2_years") or {}, r.get("career") or {}
    if r2.get("avg_13_week_return_above_sp500_pct") is not None:
        parts.append(
            f"Their up calls from the last 2 years averaged "
            f"{ev.fmt_pct(r2['avg_13_week_return_above_sp500_pct'])} vs the S&P 500 over 13 weeks "
            f"({r2['up_calls_measured']} calls)."
        )
    elif rc.get("avg_13_week_return_above_sp500_pct") is not None:
        parts.append(
            f"Over their career, up calls averaged {ev.fmt_pct(rc['avg_13_week_return_above_sp500_pct'])} "
            f"vs the S&P 500 over 13 weeks ({rc['up_calls_measured']} calls)."
        )
    if always_up and always_up.get("edge_pts") is not None:
        parts.append(
            f"Their up/down calls went the stated way {always_up['direction_right_pct']}% of the time vs "
            f"{always_up['always_up_pct']}% for always saying up ({always_up['calls']} calls, last 2 years)."
        )
    small = [
        block["sample_warning"]
        for block in (c, y2, r2, always_up or {})
        if isinstance(block, dict)
        and block.get("sample_warning")
        and (
            block.get("scored_calls")
            or block.get("up_calls_measured")
            or block.get("calls")
        )
    ]
    if small:
        parts.append("Caution: some of these numbers rest on few calls.")
    return " ".join(parts)


def prediction_row(c: dict[str, Any]) -> dict[str, Any]:
    """A call inside a forecaster profile."""
    pid = c.get("id", c.get("prediction_id"))
    return _drop_none(
        {
            "ticker": c.get("ticker"),
            "company": c.get("company_name"),
            "direction": direction_label(c.get("direction")),
            "call_date": day(c.get("prediction_date")),
            "check_date": day(c.get("evaluation_date")),
            "window_days": num(c.get("window_days")),
            "result": result_label(c.get("outcome")),
            "sector": c.get("sector"),
            "eidolum_url": call_url(pid),
        }
    )


def _who(f: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(f, dict):
        return None
    return _drop_none(
        {
            "id": f.get("id"),
            "name": f.get("name"),
            "firm": _text(f.get("firm")),
            # No overall accuracy here: the API gives it without a call
            # count (and as 0.0 when there is none), so a "100%" could rest
            # on two calls. eidolum_get_forecaster has the sized record.
            "eidolum_url": forecaster_url(f.get("id")),
        }
    )


def ticker_calls(
    body: dict[str, Any], limit: int, include_open: bool
) -> dict[str, Any]:
    """GET /api/asset/{ticker}/consensus."""
    ticker = (body.get("ticker") or "").upper()

    checked = []
    for c in body.get("recent_predictions") or []:
        if not isinstance(c, dict) or (c.get("outcome") or "").lower() == "pending":
            continue
        checked.append(
            _drop_none(
                {
                    "forecaster": _who(c.get("forecaster")),
                    "direction": direction_label(c.get("direction")),
                    "call_date": day(c.get("prediction_date")),
                    "result": result_label(c.get("outcome")),
                    "source": source_label(c.get("source_type")),
                    "eidolum_url": call_url(c.get("prediction_id", c.get("id"))),
                }
            )
        )
        if len(checked) >= limit:
            break

    # Only records with a real sample on this ticker. A forecaster who is
    # 3/3 on a stock tells you nothing; presenting them as "most accurate"
    # did (the NVDA answer led with five 100%-on-3-4-calls records).
    candidates = [
        f for f in (body.get("top_accurate_forecasters") or []) if isinstance(f, dict)
    ]
    best = []
    left_out = 0
    for f in candidates:
        n = num(f.get("ticker_predictions"))
        if n is None or n < MIN_TICKER_CALLS:
            left_out += 1
            continue
        if len(best) >= limit:
            continue
        right, close, wrong = (
            num(f.get(k)) for k in ("ticker_right", "ticker_close", "ticker_wrong")
        )
        split_ok = None not in (right, close, wrong) and right + close + wrong == n
        best.append(
            _drop_none(
                {
                    "id": f.get("id"),
                    "name": f.get("name"),
                    "firm": _text(f.get("firm")),
                    "accuracy_on_this_ticker_pct": num(f.get("ticker_accuracy")),
                    "scored_calls_on_this_ticker": n,
                    "right": right if split_ok else None,
                    "close": close if split_ok else None,
                    "wrong": wrong if split_ok else None,
                    "sample_warning": ev.sample_warning(n, "scored calls on this ticker"),
                    "eidolum_url": forecaster_url(f.get("id")),
                }
            )
        )
    shrunk = bool(candidates) and all(
        f.get("ranking") == "shrunk_three_tier" for f in candidates
    )
    total_calls = num(body.get("total_predictions"))
    if total_calls == 0:
        best_note = (
            "Eidolum knows this symbol but has no calls on it yet, so there is no "
            "record to report."
        )
    elif best:
        best_note = (
            f"Only forecasters with at least {MIN_TICKER_CALLS} scored calls on this ticker. "
            + (
                "Ordered so that a short lucky streak cannot outrank a long record; "
                "the accuracy shown is the plain figure."
                if shrunk
                else "Ordered by accuracy on this ticker."
            )
        )
    else:
        best_note = (
            f"No forecaster in Eidolum's list has {MIN_TICKER_CALLS} or more scored calls "
            "on this ticker, so nobody can be called most accurate on it. Do not present "
            "smaller records as a ranking; use eidolum_leaderboard (e.g. by sector) instead."
        )

    open_calls = None
    if include_open:
        open_calls = [
            _drop_none(
                {
                    "forecaster": _who(c.get("forecaster")),
                    "direction": direction_label(c.get("direction")),
                    "call_date": day(c.get("prediction_date")),
                    "check_date": day(c.get("evaluation_date")),
                    "window_days": num(c.get("window_days")),
                    "source": source_label(c.get("source_type")),
                    "eidolum_url": call_url(c.get("id", c.get("prediction_id"))),
                }
            )
            for c in (body.get("pending_predictions") or [])[:limit]
            if isinstance(c, dict)
        ]

    return _drop_none(
        {
            "ticker": ticker,
            "company": body.get("company_name"),
            "sector": body.get("sector"),
            "eidolum_url": ticker_url(ticker) if ticker else None,
            "call_counts": _drop_none(
                {
                    "total": num(body.get("total_predictions")),
                    "up": num(body.get("bullish_count")),
                    "down": num(body.get("bearish_count")),
                    "neutral": num(body.get("neutral_count")),
                    "up_pct": num(body.get("bullish_pct")),
                    "down_pct": num(body.get("bearish_pct")),
                    "neutral_pct": num(body.get("neutral_pct")),
                    "open": num(body.get("pending_count")),
                }
            ),
            "recent_checked_calls": checked,
            "most_accurate_on_this_ticker": best,
            "most_accurate_note": best_note,
            "open_calls": open_calls,
            "note": DISCLAIMER,
        }
    )


def overview(stats: dict[str, Any]) -> dict[str, Any]:
    """GET /api/homepage-stats plus a plain-language method summary."""
    return _drop_none(
        {
            "forecasters_tracked": num(stats.get("forecasters_tracked")),
            "calls_tracked": num(stats.get("total_predictions")),
            "calls_scored": num(stats.get("verified_predictions")),
            "average_accuracy_pct": num(stats.get("avg_accuracy")),
            "how_it_works": (
                "Eidolum collects public stock calls from Wall Street analysts, YouTube and X, "
                "records the direction and date of each call, then checks it against what the "
                "stock actually did once the call's time window ends. "
                + ACCURACY_NOTE
                + " "
                "The leaderboard ranks forecasters by how much their recent up calls beat the "
                "S&P 500 over 13 weeks."
            ),
            "eidolum_url": site_url("/how-it-works"),
            "note": DISCLAIMER,
        }
    )


# ── final guard ──────────────────────────────────────────────────────────────


class UnsafeOutput(AssertionError):
    pass


def assert_safe(obj: Any, path: str = "$") -> None:
    """Raise if a forbidden field or a non-Eidolum link slipped into an output."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_KEYS:
                raise UnsafeOutput(f"forbidden field {path}.{k}")
            assert_safe(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            assert_safe(v, f"{path}[{i}]")
    elif (
        isinstance(obj, str)
        and "://" in obj
        and not (obj == SITE_BASE or obj.startswith(SITE_BASE + "/"))
    ):
        raise UnsafeOutput(f"non-Eidolum link at {path}")
