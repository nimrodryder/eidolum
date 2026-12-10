"""Rank forecasters on ONE ticker without letting tiny samples win.

Same Bayesian shrinkage as the sector/theme top lists (routers/themes.py,
commit 759699c):

    adjusted = (points + C * m) / (scored + C)
    points   = right + 0.5 * close          (site-wide three-tier accuracy)
    m        = the ticker's pooled accuracy over everyone listed
    C        = THEME_SECTOR_SHRINKAGE_C (default 20)

A forecaster who is 4/4 on a ticker gets pulled most of the way back to the
ticker's average, so they cannot top the list on a coin flip, while a record
of 60+ calls keeps close to its true rate. `adjusted` is only a sort key:
responses show the raw accuracy and the call count, never the adjusted score.
"""
from __future__ import annotations

from typing import Iterable


def three_tier_accuracy(right: int, close: int, scored: int) -> float:
    return round((right + 0.5 * close) / scored * 100, 1) if scored > 0 else 0.0


def rank_ticker_forecasters(
    stats: Iterable[tuple[int, int, int, int]],
    min_scored: int = 3,
    shrink_c: int = 20,
) -> list[dict]:
    """stats rows: (forecaster_id, scored, right, close).

    Returns dicts sorted best first with forecaster_id, scored, right, close,
    accuracy (raw three-tier %) and the hidden sort key `_adjusted`.
    """
    rows = [
        (int(fid), int(scored), int(right), int(close or 0))
        for fid, scored, right, close in stats
        if scored and int(scored) >= min_scored
    ]
    if not rows:
        return []
    total_scored = sum(r[1] for r in rows)
    total_points = sum(r[2] + 0.5 * r[3] for r in rows)
    mean = total_points / total_scored if total_scored else 0.5
    c = max(1, int(shrink_c))
    out = []
    for fid, scored, right, close in rows:
        points = right + 0.5 * close
        out.append({
            "forecaster_id": fid,
            "scored": scored,
            "right": right,
            "close": close,
            "accuracy": three_tier_accuracy(right, close, scored),
            "_adjusted": (points + c * mean) / (scored + c),
        })
    out.sort(key=lambda r: (-r["_adjusted"], -r["scored"], r["forecaster_id"]))
    return out
