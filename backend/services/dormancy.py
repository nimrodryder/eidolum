"""Feed-aware dormancy: "inactive" must mean the forecaster went quiet, not
that our own data feed for them stopped.

Old rule: dormant = no new call in the last 30 days. When the analyst feeds
(Benzinga, FMP grades) stopped in June 2026, every Wall St analyst crossed
that line and was labelled inactive although they kept publishing.

New rule: measure the 30 days against the last day the forecaster's main
feed delivered anything, capped at today:

    dormant = last_call < LEAST(now, main_feed_last_seen) - 30 days

The main feed is the one (predictions.verified_by, YouTube / X classifier
versions grouped) that supplied most of the forecaster's calls. While it is
live this is the old rule. When it has gone dark, an analyst keeps the
status they had when it stopped, instead of everyone turning inactive. Using
the main feed rather than any feed keeps a few stray rows from another
source (a manual insert, a news article) from deciding the status.
Known limit: a YouTube channel we deliberately stopped collecting while the
YouTube feed runs for others still shows as inactive after 30 days.
"""
from __future__ import annotations

import datetime as _dt

DORMANT_DAYS = 30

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
    WITH fv AS (
        -- one pass over predictions: calls per forecaster per feed
        SELECT forecaster_id, {FEED_KEY_SQL} AS feed, COUNT(*) AS n,
               MAX(prediction_date) FILTER (WHERE prediction_date <= NOW()) AS last_seen
        FROM predictions
        WHERE verified_by IS NOT NULL AND prediction_date IS NOT NULL
        GROUP BY 1, 2
    ),
    feed_last AS (
        SELECT feed, MAX(last_seen) AS last_seen FROM fv GROUP BY feed
    ),
    main_feed AS (
        SELECT DISTINCT ON (forecaster_id) forecaster_id, feed
        FROM fv
        ORDER BY forecaster_id, n DESC, last_seen DESC NULLS LAST, feed
    ),
    ref AS (
        SELECT m.forecaster_id, fl.last_seen AS ref_at
        FROM main_feed m JOIN feed_last fl ON fl.feed = m.feed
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
    """Python twin of the SQL rule (feed_last_seen = main feed's last call)."""
    if last_call is None:
        return True
    ref = min(now, feed_last_seen) if feed_last_seen else now
    return last_call < ref - _dt.timedelta(days=DORMANT_DAYS)
