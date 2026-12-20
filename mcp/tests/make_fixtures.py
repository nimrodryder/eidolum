"""Writes tests/fixtures/*.json.

Shapes and Eidolum-computed numbers mirror real api.eidolum.com responses
(captured 2026-12-09). Every third-party field (prices, targets, quotes,
article links, provider names) is replaced by an obvious placeholder, so the
repo never stores licensed data and the tests can prove those fields are
stripped.
"""

import json
import pathlib

V_URL = "https://vendor.example/article"
V_TXT = "VENDOR TEXT - must never be shown"
V_SRC = "vendor_feed"

lb_row = (
    lambda i, name, slug, plat, acc, n, h, ne, m, alpha, pend, dormant, last, sectors: {
        "id": i,
        "name": name,
        "handle": name.replace(" ", ""),
        "slug": slug,
        "platform": plat,
        "channel_url": V_URL if plat == "youtube" else "",
        "subscriber_count": 0,
        "profile_image_url": None,
        "streak": {"type": "winning", "count": 2},
        "accuracy_rate": acc,
        "total_predictions": n,
        "evaluated_predictions": n,
        "correct_predictions": h,
        "scored_count": n,
        "alpha": alpha,
        "avg_return": 18.23,
        "rank": None,
        "rank_movement": {"direction": "none", "change": 0},
        "sector_strengths": sectors,
        "hits": h,
        "nears": ne,
        "misses": m,
        "pending_count": pend,
        "bullish_count": 10,
        "bearish_count": 2,
        "neutral_count": 1,
        "primary_source": "article",
        "primary_verified_by": V_SRC,
        "is_dormant": dormant,
        "last_prediction_at": last,
    }
)
leaderboard = [
    lb_row(
        1106,
        "Nathan Race",
        "nathan-race",
        "institutional",
        81.4,
        51,
        40,
        3,
        8,
        6.45,
        34,
        True,
        "2026-06-18T00:00:00",
        [{"sector": "Financial Services", "accuracy": 81.4, "count": 51}],
    ),
    lb_row(
        8188,
        "Michael Nemeroff",
        "michael-nemeroff",
        "institutional",
        80.7,
        57,
        43,
        6,
        8,
        20.06,
        0,
        True,
        "2019-11-27T00:00:00",
        [{"sector": "Technology", "accuracy": 81.2, "count": 40}],
    ),
    lb_row(
        10256,
        "Adam Khoo",
        "adam-khoo",
        "youtube",
        91.7,
        12,
        11,
        0,
        1,
        7.49,
        27,
        False,
        "2026-06-23T04:27:43.951818",
        [{"sector": "Technology", "accuracy": 100, "count": 4}],
    ),
]
for i, r in enumerate(leaderboard):
    r["rank"] = i + 1

search = [
    {
        "id": 9270,
        "name": "Miller Tabak",
        "handle": "MillerTabak",
        "platform": "institutional",
        "total_predictions": 310,
        "scored_predictions": 310,
        "correct_predictions": 170,
        "accuracy": 54.8,
        "most_recent": "2020-11-25T00:00:00",
    },
    {
        "id": 1142,
        "name": "Mark Miller",
        "handle": "MarkMiller",
        "platform": "institutional",
        "total_predictions": 89,
        "scored_predictions": 89,
        "correct_predictions": 41,
        "accuracy": 46.1,
        "most_recent": "2026-01-15T00:00:00",
    },
]


def call(pid, t, company, d, outcome, date, evald):
    return {
        "id": pid,
        "ticker": t,
        "direction": d,
        "target_price": 111.0,
        "entry_price": 99.0,
        "prediction_date": date,
        "evaluation_date": evald,
        "window_days": 365,
        "time_horizon": "long",
        "outcome": outcome,
        "actual_return": 28.85,
        "evaluation_summary": V_TXT,
        "sector": "Financial Services",
        "context": V_TXT,
        "exact_quote": V_TXT,
        "source_url": V_URL,
        "archive_url": None,
        "source_type": "article",
        "source_platform_id": "vendor_id_1",
        "verified_by": V_SRC,
        "timestamp_url": V_URL,
        "logo_url": V_URL,
        "company_name": company,
        "previous_target": 100.0,
        "prediction_category": "ticker_call",
    }


forecaster = {
    "id": 1106,
    "name": "Nathan Race",
    "handle": "NathanRace",
    "slug": "nathan-race",
    "platform": "institutional",
    "primary_source": "article",
    "primary_verified_by": V_SRC,
    "channel_url": "",
    "bio": None,
    "firm": None,
    "firm_url": None,
    "accuracy_rate": 81.4,
    "total_predictions": 51,
    "evaluated_predictions": 51,
    "correct_predictions": 40,
    "alpha": 6.45,
    "avg_return": 18.23,
    "first_prediction_date": "2016-10-06T00:00:00",
    "total_all_predictions": 98,
    "scorable_predictions": 85,
    "sector_strengths": [],
    "prediction_counts": {
        "all": 85,
        "evaluated": 51,
        "pending": 34,
        "hits": 40,
        "nears": 3,
        "misses": 8,
        "correct": 40,
        "incorrect": 8,
        "bullish": 64,
        "bearish": 8,
        "neutral": 13,
    },
    "is_dormant": True,
    "last_prediction_at": "2026-06-18T00:00:00",
    "days_since_last_prediction": 174,
    "predictions": [
        call(
            146690,
            "BUSE",
            "First Busey Corp",
            "bullish",
            "hit",
            "2025-10-31T00:00:00",
            "2026-10-31T00:00:00",
        ),
        call(
            143317,
            "EQBK",
            "Equity Bancshares Inc",
            "bullish",
            "near",
            "2025-10-08T00:00:00",
            "2026-10-08T00:00:00",
        ),
        call(
            137413,
            "UMBF",
            "UMB Financial Corp",
            "bullish",
            "hit",
            "2025-07-31T00:00:00",
            "2026-07-31T00:00:00",
        ),
    ],
}
track = {
    "forecaster_id": 1106,
    "available": True,
    "min_calls": 10,
    "recent_calls": 50,
    "ranked": True,
    "beat_market_pct": 0.64,
    "total_picks": 76,
    "profit_expert": 390.87,
    "profit_market": 353.61,
    "series": [{"date": "2017-01-06", "expert": 34.01, "market": 5.66}],
    "direction_calls": 52,
    "direction_right_pct": 65.4,
    "always_up_pct": 69.2,
}
sectors = {
    "sector_strengths": [
        {"sector": "Financial Services", "accuracy": 81.4, "count": 95, "scored": 51}
    ],
    "prediction_counts": forecaster["prediction_counts"],
}

fc = lambda i, n, a: {
    "id": i,
    "name": n,
    "handle": n.replace(" ", ""),
    "channel_url": V_URL,
    "accuracy_rate": a,
}
consensus = {
    "ticker": "AAPL",
    "company_name": "Apple Inc.",
    "logo_url": V_URL,
    "logo_domain": "apple.com",
    "description": V_TXT,
    "sector": "Technology",
    "total_predictions": 1698,
    "total_all_predictions": 1698,
    "bullish_count": 1012,
    "bearish_count": 489,
    "neutral_count": 197,
    "bullish_pct": 59.6,
    "bearish_pct": 28.8,
    "neutral_pct": 11.6,
    "pending_count": 187,
    "recent_predictions": [
        {
            "prediction_id": 781045,
            "ticker": "AAPL",
            "direction": "bullish",
            "target_price": None,
            "entry_price": 305.59,
            "prediction_date": "2026-08-17T16:03:00",
            "outcome": "hit",
            "actual_return": 16.58,
            "context": V_TXT,
            "exact_quote": V_TXT,
            "source_url": V_URL,
            "source_type": "article",
            "verified_by": V_SRC,
            "forecaster": fc(1378, "Roth Capital", 39.4),
        },
        {
            "prediction_id": 781023,
            "ticker": "AAPL",
            "direction": "bearish",
            "target_price": 200.0,
            "entry_price": 304.91,
            "prediction_date": "2026-08-11T19:24:59",
            "outcome": "miss",
            "actual_return": -15.25,
            "context": V_TXT,
            "exact_quote": V_TXT,
            "source_url": V_URL,
            "source_type": "article",
            "verified_by": V_SRC,
            "forecaster": fc(599, "Jefferies", 48.7),
        },
        {
            "prediction_id": 781001,
            "ticker": "AAPL",
            "direction": "bullish",
            "prediction_date": "2026-08-01T00:00:00",
            "outcome": "pending",
            "source_url": V_URL,
            "forecaster": fc(10, "HSBC", 46.3),
        },
    ],
    "top_accurate_forecasters": [
        {
            "id": 4275,
            "name": "Daiwa Capital",
            "handle": "DaiwaCapital",
            "ticker_accuracy": 100,
            "ticker_predictions": 5,
        },
        {
            "id": 9313,
            "name": "Credit Agricole",
            "handle": "CreditAgricole",
            "ticker_accuracy": 100,
            "ticker_predictions": 6,
        },
    ],
    "pending_predictions": [
        {
            "id": 781256,
            "direction": "bullish",
            "target_price": 380.0,
            "entry_price": None,
            "prediction_date": "2026-12-09T10:33:08.987805",
            "evaluation_date": "2027-01-08T10:33:08.987805",
            "window_days": 30,
            "context": V_TXT,
            "exact_quote": V_TXT,
            "source_url": V_URL,
            "outcome": "pending",
            "ticker": "AAPL",
            "source_type": "youtube",
            "verified_by": V_SRC,
            "forecaster": {
                "id": 9908,
                "name": "The Investor Channel",
                "handle": "theinvestorchannel",
                "accuracy_rate": 57.5,
                "firm": None,
            },
        },
    ],
    "bulls": [
        {
            "forecaster_id": 10058,
            "name": "The Swedish Investor",
            "firm": None,
            "accuracy": 100,
            "target": 400.0,
        }
    ],
    "bears": [],
}
stats = {
    "forecasters_tracked": 5867,
    "verified_predictions": 467769,
    "total_predictions": 577216,
    "avg_accuracy": 48.5,
    "months_of_data": 24,
}

# GET /api/activity/scored-summary?days=7. The real endpoint returns only the
# fields below minus the placeholders; they are here to prove the allowlist.
_months = [f"2026-{m:02d}" for m in range(1, 13)]
_monthly = lambda counts: [{"month": m, "calls": c} for m, c in zip(_months, counts)]
_scored_call = lambda pid, t, company, d, outcome, called, due, fid, fname, src: {
    "id": pid, "ticker": t, "company_name": company, "direction": d, "outcome": outcome,
    "prediction_date": called + "T00:00:00", "evaluation_date": due + "T00:00:00",
    "window_days": 90, "forecaster_id": fid, "forecaster_name": fname, "source": src,
    "target_price": 111.0, "entry_price": 380.0, "exact_quote": V_TXT,
    "source_url": V_URL, "verified_by": V_SRC,
}
scored_summary = {
    "as_of": "2026-12-09T09:00:00Z",
    "scored": {
        "window_days": 7, "from": "2026-12-02", "to": "2026-12-09",
        "scored": 435, "right": 191, "close": 62, "wrong": 182, "accuracy": 51.0,
        "by_source": {
            "wallst": {"scored": 412, "right": 180, "close": 60, "wrong": 172, "accuracy": 51.0},
            "youtube": {"scored": 18, "right": 9, "close": 2, "wrong": 7, "accuracy": 55.6},
            "x": {"scored": 5, "right": 2, "close": 0, "wrong": 3, "accuracy": 40.0},
        },
        "forecasters": [
            {"forecaster_id": 1106, "name": "Nathan Race", "firm": "Piper Sandler", "source": "wallst",
             "scored": 9, "right": 7, "close": 1, "wrong": 1, "accuracy": 83.3, "overall_accuracy": 74.2},
            {"forecaster_id": 2001, "name": "Big Bank", "firm": None, "source": "wallst",
             "scored": 14, "right": 6, "close": 3, "wrong": 5, "accuracy": 53.6, "overall_accuracy": 49.3},
            {"forecaster_id": 3001, "name": "The Swedish Investor", "firm": None, "source": "youtube",
             "scored": 4, "right": 3, "close": 0, "wrong": 1, "accuracy": 75.0, "overall_accuracy": 61.0},
        ],
        "calls": [
            _scored_call(9001, "NVDA", "NVIDIA", "bullish", "hit", "2026-09-09", "2026-12-08", 1106, "Nathan Race", "wallst"),
            _scored_call(9002, "TSLA", "Tesla", "bearish", "incorrect", "2026-09-08", "2026-12-07", 3001, "The Swedish Investor", "youtube"),
            _scored_call(9003, "AAPL", "Apple", "bullish", "near", "2025-12-05", "2026-12-05", 2001, "Big Bank", "wallst"),
            _scored_call(9004, "BTC", None, "bullish", "miss", "2026-09-04", "2026-12-03", 4001, "x_trader", "x"),
        ],
    },
    "freshness": {
        "wallst": {"latest_call_date": "2026-12-08", "calls_last_7d": 350, "calls_last_30d": 400,
                   "monthly_calls": _monthly([8000, 7600, 8200, 7900, 6100, 5200, 40, 30, 25, 3, 0, 400])},
        "youtube": {"latest_call_date": "2026-12-09", "calls_last_7d": 120, "calls_last_30d": 130,
                    "monthly_calls": _monthly([900, 950, 870, 910, 880, 700, 0, 0, 0, 0, 0, 130])},
        "x": {"latest_call_date": "2026-11-30", "calls_last_7d": 0, "calls_last_30d": 12,
              "monthly_calls": _monthly([300, 280, 310, 290, 305, 150, 0, 0, 0, 0, 12, 0])},
    },
}

# GET /api/forecaster/{id}/on-ticker/{ticker}. The real endpoint sends only
# outcomes, directions and dates; the vendor fields are added here to prove
# the plug-in would strip them anyway.
_own_call = lambda pid, d, outcome, called, due: {
    "id": pid, "direction": d, "outcome": outcome,
    "prediction_date": called + "T00:00:00", "evaluation_date": due + "T00:00:00",
    "window_days": 365, "target_price": 111.0, "entry_price": 380.0,
    "exact_quote": V_TXT, "source_url": V_URL, "verified_by": V_SRC,
}
on_ticker = {
    "forecaster_id": 1106,
    "ticker": "WAL",
    "company_name": "Western Alliance Bancorporation",
    "sector": "Financial Services",
    "on_ticker": {
        "scored": 12, "right": 8, "close": 1, "wrong": 3, "accuracy": 70.8,
        "up": {"scored": 10, "right": 7, "close": 1, "wrong": 2, "accuracy": 75.0},
        "down": {"scored": 2, "right": 1, "close": 0, "wrong": 1, "accuracy": 50.0},
        "open": 2, "total_calls": 14,
        "first_call_date": "2019-03-14", "last_call_date": "2026-05-20",
    },
    "calls": [
        _own_call(7004, "bullish", "pending", "2026-05-20", "2027-05-20"),
        _own_call(7003, "bullish", "pending", "2026-02-11", "2027-02-11"),
        _own_call(7002, "bullish", "hit", "2025-07-22", "2026-07-22"),
        _own_call(7001, "bearish", "incorrect", "2025-01-28", "2026-01-28"),
    ],
}

# GET /api/record/status (shape as live 2026-12-20; counts rounded).
record_status = {
    "available": True, "batches": 149, "calls_locked": 733055, "from_id": 1,
    "locked_through_id": 783783, "first_locked_at": "2026-12-09T11:06:12+00:00",
    "last_locked_at": "2026-12-19T05:00:03+00:00", "batches_stamped": 149,
    "first_stamped_batch": 1, "verified_at": "2026-12-19T07:01:08Z", "changed": 3014,
    "deleted": 4, "broken_batches": [], "corrections": [], "explained": 2938, "groups": [],
}

# GET /api/record/check/{id}: a sealed call whose call summary still carries
# the third-party fields the API sends (target, source link, timestamps), so
# the tests can prove the verify tool strips them.
record_check = {
    "prediction_id": 781573, "status": "locked", "batch_no": 148,
    "locked_at": "2026-12-13T05:00:02+00:00",
    "fingerprint": "9f2c" + "0" * 60, "seal": "ab" * 32,
    "check_day": "2027-03-13T00:00:00", "sealed_before_check_day": True,
    "call": {
        "ticker": "NVDA", "direction": "bullish", "target_price": 380.0,
        "prediction_date": "2026-12-12T14:00:00", "window_days": 90, "outcome": "pending",
        "forecaster_id": 1106, "forecaster_name": "Nathan Race",
        "source_url": V_URL, "source_timestamp_seconds": 120, "video_timestamp_sec": 95,
    },
}

out = pathlib.Path(__file__).parent / "fixtures"
out.mkdir(exist_ok=True)
for name, body in {
    "leaderboard": leaderboard,
    "search": search,
    "forecaster": forecaster,
    "track_record": track,
    "sectors": sectors,
    "consensus": consensus,
    "homepage_stats": stats,
    "scored_summary": scored_summary,
    "on_ticker": on_ticker,
    "record_status": record_status,
    "record_check": record_check,
}.items():
    (out / f"{name}.json").write_text(json.dumps(body, indent=1) + "\n")
print("ok")
