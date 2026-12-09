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

from typing import Any
from urllib.parse import quote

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


# ── per-endpoint shapers ─────────────────────────────────────────────────────


def search_row(r: dict[str, Any]) -> dict[str, Any]:
    """One row of GET /api/analysts?q=."""
    # On this endpoint total_predictions is the scored count, same as scored_predictions.
    return _drop_none(
        {
            "id": r.get("id"),
            "name": r.get("name"),
            "source": source_label(r.get("platform")),
            "scored_calls": num(r.get("scored_predictions")),
            # /api/analysts "accuracy" = right / scored (close counts 0), not the
            # profile formula, so it gets its own name.
            "right_pct": num(r.get("accuracy")),
            "last_call_date": day(r.get("most_recent")),
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


def leaderboard_row(r: dict[str, Any]) -> dict[str, Any]:
    """One row of GET /api/leaderboard."""
    sectors = [
        _drop_none(
            {
                "sector": s.get("sector"),
                "accuracy_pct": num(s.get("accuracy")),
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
    return _drop_none(
        {
            "rank": r.get("rank"),
            "id": r.get("id"),
            "name": r.get("name"),
            "source": source_label(r.get("platform")),
            "accuracy_pct": num(r.get("accuracy_rate")),
            "scored_calls": scored,
            "right": right,
            "close": close,
            "wrong": wrong,
            "open_calls": num(r.get("pending_count")),
            "avg_return_above_sp500_pct": num(r.get("alpha")),
            "still_active": (not r["is_dormant"])
            if isinstance(r.get("is_dormant"), bool)
            else None,
            "last_call_date": day(r.get("last_prediction_at")),
            "best_sectors": sectors or None,
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


def forecaster_profile(
    p: dict[str, Any],
    track: dict[str, Any] | None,
    sectors: dict[str, Any] | None,
    recent_limit: int,
) -> dict[str, Any]:
    """GET /api/forecaster/{id} (+ /track-record and /sectors)."""
    counts = p.get("prediction_counts") or {}
    fid = p.get("id")

    record = _drop_none(
        {
            # NB: the API's `total_predictions` is the SCORED count; we read
            # prediction_counts.evaluated instead so the name says what it is.
            "scored_calls": num(
                counts.get("evaluated", p.get("evaluated_predictions"))
            ),
            "right": num(counts.get("hits")),
            "close": num(counts.get("nears")),
            "wrong": num(counts.get("misses")),
            "accuracy_pct": num(p.get("accuracy_rate")),
            "open_calls": num(counts.get("pending")),
            "all_calls_tracked": num(p.get("total_all_predictions", counts.get("all"))),
            "up_calls": num(counts.get("bullish")),
            "down_calls": num(counts.get("bearish")),
            "neutral_calls": num(counts.get("neutral")),
            "how_accuracy_works": ACCURACY_NOTE,
        }
    )

    vs_market = None
    if track and track.get("available"):
        vs_market = _drop_none(
            {
                "ranked": track.get("ranked"),
                "up_calls_measured_last_2y": num(track.get("recent_calls")),
                "min_calls_to_be_ranked": num(track.get("min_calls")),
                "avg_13_week_return_above_sp500_pct": num(track.get("beat_market_pct")),
                "direction_right_pct_last_2y": num(track.get("direction_right_pct")),
                "always_up_baseline_pct": num(track.get("always_up_pct")),
                "how_it_works": (
                    "Each up call is measured over the same 13 weeks against the S&P 500. "
                    "The average is shown only once the forecaster has enough calls. "
                    "direction_right_pct is how often an up/down call went the stated way; "
                    "always_up_baseline_pct is what someone saying 'up' every time would have "
                    "scored on the same stocks and dates."
                ),
            }
        )

    sector_rows = None
    if sectors and isinstance(sectors.get("sector_strengths"), list):
        sector_rows = [
            _drop_none(
                {
                    "sector": s.get("sector"),
                    "accuracy_pct": num(s.get("accuracy")),
                    "scored_calls": num(s.get("scored", s.get("count"))),
                }
            )
            for s in sectors["sector_strengths"][:8]
            if isinstance(s, dict)
        ] or None

    calls = [
        prediction_row(c)
        for c in (p.get("predictions") or [])[:recent_limit]
        if isinstance(c, dict)
    ]

    return _drop_none(
        {
            "forecaster": _drop_none(
                {
                    "id": fid,
                    "name": p.get("name"),
                    "source": source_label(p.get("platform")),
                    "first_call_date": day(p.get("first_prediction_date")),
                    "last_call_date": day(p.get("last_prediction_at")),
                    "still_active": (not p["is_dormant"])
                    if isinstance(p.get("is_dormant"), bool)
                    else None,
                    "eidolum_url": forecaster_url(fid),
                }
            ),
            "track_record": record,
            "vs_sp500": vs_market,
            "sectors": sector_rows,
            "recent_calls": calls,
            "note": DISCLAIMER,
        }
    )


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
            "overall_accuracy_pct": num(f.get("accuracy_rate")),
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

    best = [
        _drop_none(
            {
                "id": f.get("id"),
                "name": f.get("name"),
                "accuracy_on_this_ticker_pct": num(f.get("ticker_accuracy")),
                "scored_calls_on_this_ticker": num(f.get("ticker_predictions")),
                "eidolum_url": forecaster_url(f.get("id")),
            }
        )
        for f in (body.get("top_accurate_forecasters") or [])[:limit]
        if isinstance(f, dict)
    ]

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
