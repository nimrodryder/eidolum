"""Feed-aware dormancy: "inactive" must mean the forecaster went quiet, not
that our own data feed for them stopped.

Old rule: dormant = no new call in the last 30 days. When the analyst feeds
(Benzinga, FMP grades) stopped in June 2026, every Wall St analyst crossed
that line and was labelled inactive although they kept publishing.

Rule: measure the 30 days against the day the forecaster's main feed
stopped covering at normal volume ("coverage end"), capped at today:

    dormant = last_call < LEAST(now, coverage_end(main_feed)) - 30 days

The main feed is the one (predictions.verified_by, YouTube / X classifier
versions grouped) that supplied most of the forecaster's calls; a few stray
rows from another source can't decide the status.

Coverage end is the end of the last week in which the feed delivered calls
from at least COVERAGE_SHARE of its usual weekly number of forecasters (the
median week over the last 3 years). The feed's very last call is not good
enough: the Benzinga feed stopped naming analysts in mid-May 2026 but still
trickled a few rows until June 22, and measured against June 22 the top
analysts (last calls May 6-12) would still read as inactive. While a feed
is live, coverage end is this week, so this is the old 30-day rule.
Known limit: a YouTube channel we deliberately stopped collecting while the
YouTube feed runs for others still shows as inactive after 30 days.
"""
from __future__ import annotations

import datetime as _dt

DORMANT_DAYS = 30
# A week counts as normal coverage when it has calls from at least this share
# of the feed's median weekly number of distinct forecasters.
COVERAGE_SHARE = 0.25
COVERAGE_LOOKBACK = "3 years"

# SQL expression that groups verified_by values into feeds. Classifier
# versions for one platform are one feed (a new YouTube classifier label
# should not make every channel look covered by a dead feed).
FEED_KEY_SQL = (
    "CASE WHEN verified_by LIKE 'youtube%' THEN 'youtube' "
    "WHEN verified_by LIKE 'x\\_%' OR verified_by = 'x' THEN 'x' "
    "ELSE verified_by END"
)

# One statement for the stats refresh job. Expects forecasters.
# last_prediction_at to be current (the job updates it just before).
FEED_AWARE_DORMANCY_UPDATE_SQL = f"""
    WITH calls AS (
        SELECT forecaster_id, {FEED_KEY_SQL} AS feed, prediction_date
        FROM predictions
        WHERE verified_by IS NOT NULL
          AND prediction_date IS NOT NULL
          AND prediction_date <= NOW()
    ),
    fv AS (
        SELECT forecaster_id, feed, COUNT(*) AS n, MAX(prediction_date) AS last_seen
        FROM calls GROUP BY 1, 2
    ),
    main_feed AS (
        SELECT DISTINCT ON (forecaster_id) forecaster_id, feed
        FROM fv
        ORDER BY forecaster_id, n DESC, last_seen DESC, feed
    ),
    wk AS (
        SELECT feed, date_trunc('week', prediction_date) AS w,
               COUNT(DISTINCT forecaster_id) AS k
        FROM calls
        WHERE prediction_date >= NOW() - INTERVAL '{COVERAGE_LOOKBACK}'
        GROUP BY 1, 2
    ),
    med AS (
        SELECT feed, percentile_cont(0.5) WITHIN GROUP (ORDER BY k) AS m
        FROM wk GROUP BY feed
    ),
    coverage AS (
        SELECT wk.feed, MAX(wk.w) + INTERVAL '7 days' AS coverage_end
        FROM wk JOIN med ON med.feed = wk.feed
        WHERE wk.k >= {COVERAGE_SHARE} * med.m
        GROUP BY wk.feed
    ),
    feed_last AS (
        SELECT feed, MAX(last_seen) AS last_seen FROM fv GROUP BY feed
    ),
    ref AS (
        SELECT m.forecaster_id,
               COALESCE(c.coverage_end, fl.last_seen) AS ref_at
        FROM main_feed m
        JOIN feed_last fl ON fl.feed = m.feed
        LEFT JOIN coverage c ON c.feed = m.feed
    )
    UPDATE forecasters f
    SET is_dormant = (
        f.last_prediction_at IS NULL
        OR f.last_prediction_at < LEAST(NOW(), COALESCE(ref.ref_at, NOW()))
                                  - INTERVAL '{DORMANT_DAYS} days'
    )
    FROM forecasters f2
    LEFT JOIN ref ON ref.forecaster_id = f2.id
    WHERE f2.id = f.id
"""


def feed_key(verified_by: str | None) -> str | None:
    """Python twin of FEED_KEY_SQL (tests and callers outside SQL)."""
    if not verified_by:
        return None
    if verified_by.startswith("youtube"):
        return "youtube"
    if verified_by == "x" or verified_by.startswith("x_"):
        return "x"
    return verified_by


def is_dormant(
    last_call: _dt.datetime | None,
    feed_last_seen: _dt.datetime | None,
    now: _dt.datetime,
) -> bool:
    """Python twin of the SQL rule (feed_last_seen = main feed's coverage end)."""
    if last_call is None:
        return True
    ref = min(now, feed_last_seen) if feed_last_seen else now
    return last_call < ref - _dt.timedelta(days=DORMANT_DAYS)
