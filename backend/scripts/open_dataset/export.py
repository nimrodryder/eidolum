"""Export the open dataset from the production database, read-only.

Run from backend/ (so the site's own filter helpers import):

    python -m scripts.open_dataset.export --out ../open-dataset-out \
        [--as-of 2026-12-15] [--sources wallst[,youtube,x]] [--version v1]

The database URL is read from EXPORT_DB_URL, then DATABASE_PUBLIC_URL, then
DATABASE_URL. The session is set READ ONLY before the first query, so the
script cannot change anything even by mistake. It writes CSV files, a
VERSION file and SHA256SUMS into --out and prints a short summary.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # backend/

from sqlalchemy import create_engine, text as sql_text  # noqa: E402

from routers._prediction_filters import hedged_filter_sql  # noqa: E402
from services.alpha_rank import ALPHA_TABLE  # noqa: E402
from services.prediction_visibility import yt_visible_filter  # noqa: E402
from utils.sector import display_sector  # noqa: E402

from scripts.open_dataset.build import (  # noqa: E402
    FORECASTER_COLUMNS, SECTOR_COLUMNS, SOURCE_SUMMARY_COLUMNS, YEAR_COLUMNS,
    Call, build_tables,
)

# Same source split as the leaderboard's ?source= filter
# (routers/leaderboard._leaderboard_filter_clauses). Order matters: the
# first match wins. The vendor list stays in this query and is never written
# to a file.
_WALLST_FEEDS = ("massive_benzinga", "benzinga_api", "fmp_ratings", "fmp_grades",
                 "fmp_pt", "fmp_daily_grades", "alphavantage", "benzinga_rss",
                 "marketbeat_rss", "yfinance")
SOURCE_GROUP_SQL = f"""
CASE
  WHEN p.verified_by IN ('manual', 'user') THEN 'community'
  WHEN p.verified_by = 'stocktwits_scraper' THEN 'stocktwits'
  WHEN p.source_type IN ('x', 'twitter') OR p.verified_by = 'x_scraper' THEN 'x'
  WHEN p.source_type = 'youtube' THEN 'youtube'
  WHEN p.source_type = 'article'
       OR p.verified_by IN ({", ".join(f"'{v}'" for v in _WALLST_FEEDS)}) THEN 'wallst'
  ELSE 'other'
END"""

CALLS_SQL = f"""
SELECT p.forecaster_id,
       {SOURCE_GROUP_SQL} AS source_group,
       p.direction,
       p.outcome,
       p.prediction_date::date,
       p.evaluation_date::date,
       p.sector,
       ts.sector,
       a.alpha_13w,
       a.window_close,
       a.stock_return
FROM predictions p
LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
LEFT JOIN {ALPHA_TABLE} a ON a.prediction_id = p.id
WHERE p.forecaster_id IS NOT NULL
  AND {yt_visible_filter("p")}{hedged_filter_sql("p")}
  AND (p.outcome IN ('hit','near','miss','correct','incorrect')
       OR a.prediction_id IS NOT NULL)
"""

NAMES_SQL = "SELECT id, name FROM forecasters"


def _db_url() -> str:
    for key in ("EXPORT_DB_URL", "DATABASE_PUBLIC_URL", "DATABASE_URL"):
        url = os.environ.get(key)
        if url:
            return url.replace("postgres://", "postgresql://", 1)
    sys.exit("No database URL: set EXPORT_DB_URL, DATABASE_PUBLIC_URL or DATABASE_URL")


def _sector(p_sector, ts_sector):
    # services/sector_filter.effective_sector, without its import-time DB cache
    s = display_sector(p_sector) if p_sector else "Other"
    if s == "Other" and ts_sector:
        s = display_sector(ts_sector)
    return s


def read_calls(url: str):
    engine = create_engine(url, pool_pre_ping=True)
    with engine.connect() as conn:
        conn.execute(sql_text("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY"))
        conn.execute(sql_text("SET statement_timeout = '15min'"))
        conn.commit()
        names = {r[0]: r[1] for r in conn.execute(sql_text(NAMES_SQL))}
        calls = []
        for r in conn.execute(sql_text(CALLS_SQL)):
            calls.append(Call(
                forecaster_id=int(r[0]), source_group=r[1], direction=r[2] or "neutral",
                outcome=r[3], call_date=r[4], checked_date=r[5],
                sector=_sector(r[6], r[7]),
                alpha_13w=float(r[8]) if r[8] is not None else None,
                window_close_13w=r[9],
                stock_return_13w=float(r[10]) if r[10] is not None else None,
            ))
    engine.dispose()
    return calls, names


def write_files(tables, out: Path, as_of: dt.date, version: str, sources) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    cols = {"forecasters": FORECASTER_COLUMNS, "forecaster_years": YEAR_COLUMNS,
            "forecaster_sectors": SECTOR_COLUMNS, "summary_by_source": SOURCE_SUMMARY_COLUMNS}
    written = []
    for name, rows in tables.items():
        path = out / f"{name}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols[name], lineterminator="\n")
            w.writeheader()
            for row in rows:
                w.writerow({k: ("" if row.get(k) is None else row[k]) for k in cols[name]})
        written.append(path)
    meta = {
        "version": version,
        "snapshot_date": as_of.isoformat(),
        "sources": list(sources),
        "rows": {k: len(v) for k, v in tables.items()},
    }
    (out / "VERSION.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    written.append(out / "VERSION.json")
    sums = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in written]
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return meta


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--as-of", type=dt.date.fromisoformat, default=dt.date.today())
    ap.add_argument("--sources", default="wallst")
    ap.add_argument("--version", default=None)
    args = ap.parse_args(argv)
    sources = tuple(s.strip() for s in args.sources.split(",") if s.strip())
    version = args.version or f"v{args.as_of:%Y.%m.%d}"

    calls, names = read_calls(_db_url())
    tables = build_tables(calls, names, args.as_of, sources)
    meta = write_files(tables, args.out, args.as_of, version, sources)
    print(json.dumps({**meta, "calls_read": len(calls)}, indent=2))


if __name__ == "__main__":
    main()
