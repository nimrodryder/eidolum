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

from datetime import date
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
            # /api/analysts "accuracy" counts close calls as wrong, unlike the
            # profile, so it is not shown here; get_forecaster has the real figure.
            "sample_warning": ev.sample_warning(
                num(r.get("scored_predictions")), "scored calls"
            ),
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

    # `alpha_calls` is only present when the row comes from the 13-week
    # market-beating board. Without it, `alpha` is an older per-call-window
    # metric that is not comparable, so it is left out.
    alpha_calls = num(r.get("alpha_calls"))
    vs_sp500 = None
    if alpha_calls is not None:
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
            "accuracy_pct": num(r.get("accuracy_rate")),
            "scored_calls": scored,
            "right": right,
            "close": close,
            "wrong": wrong,
            "return_vs_sp500": vs_sp500,
            "open_calls": num(r.get("pending_count")),
            "still_active": (not r["is_dormant"])
            if isinstance(r.get("is_dormant"), bool)
            else None,
            "last_call_date": day(r.get("last_prediction_at")),
            "best_sectors": sectors or None,
            "sample_warnings": warnings or None,
            "eidolum_url": forecaster_url(r.get("id")),
        }
    )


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
    site_acc = num(p.get("accuracy_rate"))
    if site_acc is not None:
        career_acc["accuracy_pct"] = (
            site_acc  # identical formula; keep the site's rounding
        )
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
                    "accuracy_pct": num(s.get("accuracy")),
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
                    "first_call_date": day(p.get("first_prediction_date")),
                    "last_call_date": day(p.get("last_prediction_at")),
                    "still_active": (not p["is_dormant"])
                    if isinstance(p.get("is_dormant"), bool)
                    else None,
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
        "have beaten simply holding the index, which accuracy alone does not."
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
                "sample_warning": ev.sample_warning(
                    num(f.get("ticker_predictions")), "scored calls on this ticker"
                ),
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
