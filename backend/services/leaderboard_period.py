"""Calendar period for the leaderboard (?date_from= / ?date_to=).

"Who was best in tech in 2025?" needs the board limited to one stretch of
time. A period keeps the two numbers on a row consistent with how they are
measured everywhere else:

  accuracy              calls CHECKED in the period (predictions.evaluation_date,
                        the same date the profile's 12-month / 2-year periods use)
  13-week return        calls whose 13-week window CLOSED in the period
                        (prediction_alpha_13w.window_close), instead of the
                        default "closed in the last 2 years"

Both ends are inclusive days. The end is capped at today: nothing is checked
in the future. Rows of a period board carry period_from / period_to so a
client can tell the filter was applied (an older API ignores the params).
"""
from __future__ import annotations

from datetime import date, timedelta

# Nothing in the data is older than this; also bounds what a caller can ask.
EARLIEST = date(2000, 1, 1)


class BadPeriod(ValueError):
    pass


def _day(raw: str, name: str) -> date:
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError:
        raise BadPeriod(f"{name} must be a date like 2025-01-31") from None


def parse_period(date_from: str | None, date_to: str | None, today: date) -> tuple[date, date] | None:
    """(first day, last day), both inclusive, or None when no period was asked.
    One missing end is filled in: the start of the data, or today."""
    if not (date_from or date_to):
        return None
    start = _day(date_from, "date_from") if date_from else EARLIEST
    end = _day(date_to, "date_to") if date_to else today
    start, end = max(start, EARLIEST), min(end, today)
    if start > end:
        raise BadPeriod("date_from must not be after date_to, and the period must not start in the future")
    return start, end


def period_params(period: tuple[date, date]) -> dict:
    return {"period_from": period[0], "period_end": period[1] + timedelta(days=1)}


def period_sql(column: str) -> str:
    """Half-open range on ``column`` (a date or a timestamp); bind period_params()."""
    return f"{column} >= :period_from AND {column} < :period_end"


def period_fields(period: tuple[date, date] | None) -> dict:
    if not period:
        return {}
    return {"period_from": period[0].isoformat(), "period_to": period[1].isoformat()}


__all__ = ["BadPeriod", "EARLIEST", "parse_period", "period_params", "period_sql", "period_fields"]
