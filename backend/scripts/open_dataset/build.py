"""Turn per-call rows into the open dataset's tables. No database here.

The export (export.py) reads one narrow row per checked or priced call from
the production database and hands the rows to ``build_tables``. Everything
that ends up in a published file is computed in this module, and every
column has to be on the allowlist below. ``assert_publishable`` runs on the
finished tables as a second check before anything is written.

What a published row may hold (see docs/open-dataset/PROVENANCE.md):
  * the forecaster's name, Eidolum id, source group and eidolum.com link
  * counts of Eidolum's own Right / Close / Wrong results, and accuracy
  * averages of Eidolum's 13-week comparison with the S&P 500
  * the always-up comparison, and first / last call dates
What it may never hold: tickers, prices, price targets, ratings, firms,
quotes, transcripts, video or post ids, source links, data vendor names,
anything about site users.

Rules mirror the live site so the numbers match it:
  * accuracy: Right = 1, Close = 1/2, Wrong = 0, over calls whose window
    has ended (routers/leaderboard.py)
  * return vs S&P 500: average 13-week alpha of UP calls whose 13-week
    window closed in the 2 years before the snapshot (services/alpha_rank)
  * always-up: up and down calls in the same 2 years; share right vs share
    of those same stocks that rose (routers/forecasters._always_up_baseline)
"""
from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass

# Inclusion rules -----------------------------------------------------------

MIN_SCORED_CALLS = 30        # a forecaster is published from 30 checked calls
MIN_SLICE_CALLS = 10         # a year or sector row needs 10 checked calls
MIN_ALPHA_CALLS = 10         # a return-vs-S&P figure needs 10 up calls (site floor)
ALPHA_WINDOW_DAYS = 730      # "last 2 years", same as the site

SOURCE_LABELS = {"wallst": "Wall St", "youtube": "YouTube", "x": "X"}
# Never published, whatever the command line says: site users, StockTwits
# users, insider/congress filings, anything unclassified.
NEVER_PUBLISH = {"community", "stocktwits", "other"}

SITE = "https://www.eidolum.com"

RIGHT = {"hit", "correct"}
CLOSE = {"near"}
WRONG = {"miss", "incorrect"}
SCORED = RIGHT | CLOSE | WRONG

# Published columns, in file order. Nothing else may appear.
FORECASTER_COLUMNS = (
    "forecaster_id", "name", "source", "eidolum_url",
    "first_call_date", "last_call_date",
    "checked_calls", "right", "close", "wrong", "accuracy_pct",
    "checked_up_calls", "checked_down_calls", "checked_neutral_calls",
    "up_calls_13w_last_2y", "avg_13w_vs_sp500_pts_last_2y",
    "up_calls_13w_all_time", "avg_13w_vs_sp500_pts_all_time",
    "direction_calls_last_2y", "direction_right_pct_last_2y",
    "always_up_pct_last_2y", "edge_vs_always_up_pts_last_2y",
)
YEAR_COLUMNS = (
    "forecaster_id", "year", "checked_calls", "right", "close", "wrong",
    "accuracy_pct", "up_calls_13w", "avg_13w_vs_sp500_pts",
)
SECTOR_COLUMNS = (
    "forecaster_id", "sector", "checked_calls", "right", "close", "wrong",
    "accuracy_pct",
)
SOURCE_SUMMARY_COLUMNS = (
    "source", "forecasters", "checked_calls", "right", "close", "wrong",
    "accuracy_pct", "first_call_date", "last_call_date",
    "up_calls_13w_last_2y", "avg_13w_vs_sp500_pts_last_2y",
    "direction_calls_last_2y", "direction_right_pct_last_2y", "always_up_pct_last_2y",
    "per_forecaster_rows",
)

FORBIDDEN_WORDS = (
    "ticker", "price", "target", "rating", "firm", "quote", "transcript",
    "video", "url_source", "source_url", "verified_by", "vendor", "email",
    "user", "handle", "context", "headline",
)


@dataclass(frozen=True)
class Call:
    """One call, reduced to what the scores need. ``alpha_13w`` and
    ``stock_return_13w`` are None when the call was never priced over 13 weeks."""
    forecaster_id: int
    source_group: str           # wallst | youtube | x | community | stocktwits | other
    direction: str              # bullish | bearish | neutral
    outcome: str | None         # hit/near/miss/correct/incorrect/pending/None
    call_date: dt.date | None
    checked_date: dt.date | None  # end of the call's own window (evaluation_date)
    sector: str | None          # display bucket, already mapped
    alpha_13w: float | None     # signed 13-week return vs S&P 500, points
    window_close_13w: dt.date | None
    stock_return_13w: float | None  # used only for the always-up test, never published


def _pct(n: float, d: int) -> float | None:
    return round(100.0 * n / d, 1) if d else None


def _score(counter: Counter) -> dict:
    r, c, w = counter["right"], counter["close"], counter["wrong"]
    n = r + c + w
    return {"checked_calls": n, "right": r, "close": c, "wrong": w,
            "accuracy_pct": _pct(r + 0.5 * c, n)}


def _result(outcome: str | None) -> str | None:
    if outcome in RIGHT:
        return "right"
    if outcome in CLOSE:
        return "close"
    if outcome in WRONG:
        return "wrong"
    return None


def _avg(values: list[float], floor: int = MIN_ALPHA_CALLS) -> float | None:
    return round(sum(values) / len(values), 2) if len(values) >= floor else None


def build_tables(calls, names: dict[int, str], as_of: dt.date,
                 sources=("wallst", "youtube", "x"),
                 summary_only=()) -> dict[str, list[dict]]:
    """Aggregate calls into the four published tables.

    ``names`` maps forecaster id to display name. ``sources`` is the set of
    source groups published with one row per forecaster. ``summary_only``
    groups appear only as one total row in summary_by_source (no names, no
    per-forecaster, year or sector rows). Groups in NEVER_PUBLISH are dropped
    from both. A forecaster belongs to the source group most of their calls
    come from, and only their calls from that group are counted.
    """
    sources = [s for s in sources if s in SOURCE_LABELS and s not in NEVER_PUBLISH]
    summary_only = [s for s in summary_only
                    if s in SOURCE_LABELS and s not in NEVER_PUBLISH and s not in sources]
    hidden_labels = {SOURCE_LABELS[s] for s in summary_only}
    order = [s for s in SOURCE_LABELS if s in sources or s in summary_only]
    raw: dict[int, dict] = {}
    by_fid: dict[int, list[Call]] = defaultdict(list)
    for c in calls:
        by_fid[c.forecaster_id].append(c)

    window_lo = as_of - dt.timedelta(days=ALPHA_WINDOW_DAYS)
    forecasters, years, sectors = [], [], []

    for fid, rows in by_fid.items():
        group = Counter(c.source_group for c in rows).most_common(1)[0][0]
        if group not in order:
            continue
        rows = [c for c in rows if c.source_group == group]
        overall = Counter()
        by_dir = Counter()
        by_year: dict[int, Counter] = defaultdict(Counter)
        alpha_by_year: dict[int, list[float]] = defaultdict(list)
        by_sector: dict[str, Counter] = defaultdict(Counter)
        alpha_2y, alpha_all = [], []
        dir_n = dir_right = dir_rose = 0
        call_dates = []

        for c in rows:
            if c.call_date:
                call_dates.append(c.call_date)
            res = _result(c.outcome)
            if res and (c.checked_date is None or c.checked_date <= as_of):
                overall[res] += 1
                by_dir[c.direction] += 1
                if c.checked_date:
                    by_year[c.checked_date.year][res] += 1
                if c.sector and c.sector not in ("Other", "Unknown"):
                    by_sector[c.sector][res] += 1
            if c.alpha_13w is None or c.window_close_13w is None or c.window_close_13w > as_of:
                continue
            recent = c.window_close_13w > window_lo
            if c.direction == "bullish":
                alpha_all.append(c.alpha_13w)
                alpha_by_year[c.window_close_13w.year].append(c.alpha_13w)
                if recent:
                    alpha_2y.append(c.alpha_13w)
            if recent and c.direction in ("bullish", "bearish") and c.stock_return_13w is not None:
                ret = c.stock_return_13w
                dir_n += 1
                dir_rose += int(ret > 0)
                dir_right += int((c.direction == "bullish" and ret > 0)
                                 or (c.direction == "bearish" and ret < 0))

        score = _score(overall)
        if score["checked_calls"] < MIN_SCORED_CALLS:
            continue

        raw[fid] = {"a_sum": sum(alpha_2y), "a_n": len(alpha_2y),
                    "d_n": dir_n, "d_right": dir_right, "d_rose": dir_rose}
        dir_ok = dir_n >= MIN_ALPHA_CALLS
        right_pct = _pct(dir_right, dir_n) if dir_ok else None
        up_pct = _pct(dir_rose, dir_n) if dir_ok else None
        forecasters.append({
            "forecaster_id": fid,
            "name": (names.get(fid) or "").strip(),
            "source": SOURCE_LABELS[group],
            "eidolum_url": f"{SITE}/forecaster/{fid}",
            "first_call_date": min(call_dates).isoformat() if call_dates else None,
            "last_call_date": max(call_dates).isoformat() if call_dates else None,
            **score,
            "checked_up_calls": by_dir["bullish"],
            "checked_down_calls": by_dir["bearish"],
            "checked_neutral_calls": by_dir["neutral"],
            "up_calls_13w_last_2y": len(alpha_2y),
            "avg_13w_vs_sp500_pts_last_2y": _avg(alpha_2y),
            "up_calls_13w_all_time": len(alpha_all),
            "avg_13w_vs_sp500_pts_all_time": _avg(alpha_all),
            "direction_calls_last_2y": dir_n,
            "direction_right_pct_last_2y": right_pct,
            "always_up_pct_last_2y": up_pct,
            "edge_vs_always_up_pts_last_2y": (round(right_pct - up_pct, 1)
                                              if dir_ok else None),
        })
        for y in sorted(set(by_year) | set(alpha_by_year)):
            s = _score(by_year[y])
            if s["checked_calls"] < MIN_SLICE_CALLS:
                continue
            years.append({"forecaster_id": fid, "year": y, **s,
                          "up_calls_13w": len(alpha_by_year[y]),
                          "avg_13w_vs_sp500_pts": _avg(alpha_by_year[y])})
        for sec in sorted(by_sector):
            s = _score(by_sector[sec])
            if s["checked_calls"] >= MIN_SLICE_CALLS:
                sectors.append({"forecaster_id": fid, "sector": sec, **s})

    forecasters.sort(key=lambda r: (r["source"], -r["checked_calls"], r["forecaster_id"]))
    years.sort(key=lambda r: (r["forecaster_id"], r["year"]))
    sectors.sort(key=lambda r: (r["forecaster_id"], r["sector"]))

    summary = []
    for label in [SOURCE_LABELS[s] for s in order]:
        rows = [r for r in forecasters if r["source"] == label]
        if not rows:
            continue
        c = Counter()
        for r in rows:
            c["right"] += r["right"]; c["close"] += r["close"]; c["wrong"] += r["wrong"]
        firsts = [r["first_call_date"] for r in rows if r["first_call_date"]]
        lasts = [r["last_call_date"] for r in rows if r["last_call_date"]]
        agg = Counter()
        for r in rows:
            agg.update(raw[r["forecaster_id"]])
        d_ok = agg["d_n"] >= MIN_ALPHA_CALLS
        summary.append({
            "source": label, "forecasters": len(rows), **_score(c),
            "first_call_date": min(firsts) if firsts else None,
            "last_call_date": max(lasts) if lasts else None,
            "up_calls_13w_last_2y": agg["a_n"],
            "avg_13w_vs_sp500_pts_last_2y": (round(agg["a_sum"] / agg["a_n"], 2)
                                             if agg["a_n"] >= MIN_ALPHA_CALLS else None),
            "direction_calls_last_2y": agg["d_n"],
            "direction_right_pct_last_2y": _pct(agg["d_right"], agg["d_n"]) if d_ok else None,
            "always_up_pct_last_2y": _pct(agg["d_rose"], agg["d_n"]) if d_ok else None,
            "per_forecaster_rows": "no" if label in hidden_labels else "yes",
        })

    # Summary-only sources leave no trace below the summary row.
    hidden_ids = {r["forecaster_id"] for r in forecasters if r["source"] in hidden_labels}
    forecasters = [r for r in forecasters if r["forecaster_id"] not in hidden_ids]
    years = [r for r in years if r["forecaster_id"] not in hidden_ids]
    sectors = [r for r in sectors if r["forecaster_id"] not in hidden_ids]

    tables = {"forecasters": forecasters, "forecaster_years": years,
              "forecaster_sectors": sectors, "summary_by_source": summary}
    assert_publishable(tables)
    return tables


_ALLOWED = {
    "forecasters": FORECASTER_COLUMNS,
    "forecaster_years": YEAR_COLUMNS,
    "forecaster_sectors": SECTOR_COLUMNS,
    "summary_by_source": SOURCE_SUMMARY_COLUMNS,
}


class NotPublishable(ValueError):
    pass


def assert_publishable(tables: dict[str, list[dict]]) -> None:
    """Second line of defence: every table and column is on the allowlist,
    no column name hints at third-party data, every link is eidolum.com,
    and every forecaster row clears the call floor."""
    for name, rows in tables.items():
        if name not in _ALLOWED:
            raise NotPublishable(f"table {name!r} is not on the allowlist")
        allowed = _ALLOWED[name]
        for col in allowed:
            low = col.lower()
            if any(w in low for w in FORBIDDEN_WORDS):
                raise NotPublishable(f"column {name}.{col} looks like third-party data")
        for row in rows:
            extra = set(row) - set(allowed)
            if extra:
                raise NotPublishable(f"{name} has columns off the allowlist: {sorted(extra)}")
            url = row.get("eidolum_url")
            if url is not None and not str(url).startswith(SITE + "/"):
                raise NotPublishable(f"{name} links outside eidolum.com: {url}")
            if name == "forecasters" and row["checked_calls"] < MIN_SCORED_CALLS:
                raise NotPublishable(f"forecaster {row['forecaster_id']} is under the call floor")
            if name == "forecasters" and row["source"] not in SOURCE_LABELS.values():
                raise NotPublishable(f"forecaster {row['forecaster_id']} has source {row['source']!r}")
