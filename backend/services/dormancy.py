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

Coverage end is when the feed's recently active forecasters went quiet:
the median last-call date of the forecasters (on that main feed) whose
last call falls within COHORT_DAYS of the feed's very last row. The very
last row is not good enough: Benzinga stopped naming analysts around May
11, 2026 but trickled rows until June 22, and measured against June 22 the
top analysts (last calls May 6-12) still read as inactive. A weekly-volume
cut-off (PR 60) failed the same way, because a June 18 batch was big
enough to count as a normal week. The median is robust to that: half the
cohort had to keep calling for it to move. While a feed is live, most of
A feed with a row in the last LIVE_DAYS days is live, and its forecasters
get the plain 30-day rule.
Known limit: a YouTube channel we deliberately stopped collecting while the
YouTube feed runs for others still shows as inactive after 30 days.
"""
from __future__ import annotations

import datetime as _dt

DORMANT_DAYS = 30
# Forecasters whose last call is within this many days of their feed's last
# row form the "recently active" cohort; fewer than COHORT_MIN of them and
# the feed's last row is used instead.
COHORT_DAYS = 180
COHORT_MIN = 20
# A feed whose last row is this recent is live; its forecasters get the plain
# 30-day rule.
LIVE_DAYS = 7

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
    feed_last AS (
        SELECT feed, MAX(last_seen) AS last_seen FROM fv GROUP BY feed
    ),
    cohort AS (
        SELECT m.feed, fv.last_seen
        FROM main_feed m
        JOIN fv ON fv.forecaster_id = m.forecaster_id AND fv.feed = m.feed
        JOIN feed_last fl ON fl.feed = m.feed
        WHERE fv.last_seen >= fl.last_seen - INTERVAL '{COHORT_DAYS} days'
    ),
    coverage AS (
        SELECT feed,
               percentile_disc(0.5) WITHIN GROUP (ORDER BY last_seen) AS coverage_end
        FROM cohort
        GROUP BY feed
        HAVING COUNT(*) >= {COHORT_MIN}
    ),
    ref AS (
        SELECT m.forecaster_id,
               CASE WHEN fl.last_seen >= NOW() - INTERVAL '{LIVE_DAYS} days'
                    THEN NOW()  -- live feed: plain 30-day rule
                    ELSE COALESCE(c.coverage_end, fl.last_seen)
               END AS ref_at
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
