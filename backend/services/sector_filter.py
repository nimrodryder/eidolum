"""One rule for which sector a prediction is shown under.

Before 2026-12-10 the site used three different rules:
  - the leaderboard ?sector= filter matched raw ``predictions.sector``
    exactly,
  - leaderboard sector chips and /api/sectors read only
    ``ticker_sectors.sector`` (the reference row, which can disagree with
    the hand overrides in jobs/sector_lookup, e.g. AEIS),
  - the forecaster profile used predictions.sector first and fell back to
    ticker_sectors.sector.

So the same call could count under one sector on the leaderboard and
another on the profile. Every view now uses the profile's rule:

    effective sector = display_sector(predictions.sector)
                       unless that is "Other" (empty, NULL, 'Other', or a
                       raw string nobody can place), in which case
                       display_sector(ticker_sectors.sector)

``predictions.sector`` is stamped by jobs/sector_lookup.get_sector (hand
overrides first) and was re-stamped for the whole table on 2026-12-09,
so it is the most reliable column; the reference row is only a fallback.

In SQL the rule needs the list of raw predictions.sector values that
place (``known``). It is read from the DB and cached for 5 minutes.
"""
from __future__ import annotations

import time

from sqlalchemy import text as sql_text

from utils.sector import DISPLAY_OTHER, MORNINGSTAR_SECTORS, display_sector

DISPLAY_BUCKETS: tuple[str, ...] = MORNINGSTAR_SECTORS + ("Crypto",)

_TTL = 300
_cache: dict = {"p": None, "ts": None, "at": 0.0}


def effective_sector(p_sector: str | None, ts_sector: str | None) -> str:
    """Python form of the rule. Returns a display bucket (11 Morningstar
    sectors, "Crypto", or "Other")."""
    s = display_sector(p_sector) if p_sector else DISPLAY_OTHER
    if s == DISPLAY_OTHER and ts_sector:
        s = display_sector(ts_sector)
    return s


def _raw_values(db) -> tuple[list, list]:
    now = time.time()
    if _cache["p"] is None or (now - _cache["at"]) > _TTL:
        p_rows = db.execute(sql_text(
            "SELECT DISTINCT sector FROM predictions "
            "WHERE sector IS NOT NULL AND sector != ''"
        )).fetchall()
        ts_rows = db.execute(sql_text(
            "SELECT DISTINCT sector FROM ticker_sectors "
            "WHERE sector IS NOT NULL AND sector != ''"
        )).fetchall()
        _cache["p"] = [r[0] for r in p_rows if r and r[0]]
        _cache["ts"] = [r[0] for r in ts_rows if r and r[0]]
        _cache["at"] = now
    return _cache["p"], _cache["ts"]


def known_prediction_sectors(db) -> list:
    """Raw predictions.sector values that place in a real bucket (not
    "Other"). Always includes the display bucket names themselves."""
    p_raws, _ = _raw_values(db)
    known = {r for r in p_raws if display_sector(r) != DISPLAY_OTHER}
    known.update(DISPLAY_BUCKETS)
    return sorted(known)


# The raw sector string a prediction is grouped under. Needs
# ``LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker`` and the
# :known_sectors param (known_prediction_sectors). Apply display_sector()
# to the value in Python.
EFFECTIVE_SECTOR_SQL = (
    "CASE WHEN p.sector = ANY(:known_sectors) THEN p.sector ELSE ts.sector END"
)


def sector_filter_sql(db, sector: str, prefix: str = "sf") -> tuple[str, dict]:
    """WHERE fragment (on alias ``p``, no join needed) keeping predictions
    whose effective sector is ``sector``. Names that are not a display
    bucket keep the old exact match on predictions.sector."""
    if sector not in DISPLAY_BUCKETS and sector != DISPLAY_OTHER:
        return "p.sector = :sector", {"sector": sector}

    known = known_prediction_sectors(db)
    _, ts_raws = _raw_values(db)
    k_known, k_p, k_ts = f"{prefix}_known", f"{prefix}_p", f"{prefix}_ts"
    not_known = f"NOT (COALESCE(p.sector, '') = ANY(:{k_known}))"

    if sector == DISPLAY_OTHER:
        ts_placed = [r for r in ts_raws if display_sector(r) != DISPLAY_OTHER]
        clause = (
            f"({not_known} AND NOT EXISTS (SELECT 1 FROM ticker_sectors ts_f "
            f"WHERE ts_f.ticker = p.ticker AND ts_f.sector = ANY(:{k_ts})))"
        )
        return clause, {k_known: known, k_ts: ts_placed}

    p_match = [r for r in known if display_sector(r) == sector]
    ts_match = [r for r in ts_raws if display_sector(r) == sector]
    clause = (
        f"(p.sector = ANY(:{k_p}) OR ({not_known} AND EXISTS ("
        f"SELECT 1 FROM ticker_sectors ts_f WHERE ts_f.ticker = p.ticker "
        f"AND ts_f.sector = ANY(:{k_ts}))))"
    )
    return clause, {k_known: known, k_p: p_match, k_ts: ts_match}
