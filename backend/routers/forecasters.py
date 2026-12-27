import datetime
import re
import time as _time
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, text as sql_text
from database import get_db
from models import Forecaster, Prediction, format_timestamp, get_youtube_timestamp_url
from rate_limit import limiter

EXPERT_PAGE_LIMIT = "30/minute"
from firm_urls import get_firm_url
from services.ticker_display import (
    resolve_ticker_display_name, resolve_ticker_display_sector,
)
from services.prediction_visibility import (
    yt_visible_filter, YT_VISIBLE_FILTER_SQL,
)
from routers._prediction_filters import hedged_filter_sql

# yt_visible is the only user-facing visibility filter:
#   yt_visible — legacy YouTube rows missing source_timestamp_seconds
# not_excluded_filter and non_qwen_filter previously composed here too;
# they're training-data filters, not visibility filters — dropped
# 2026-05-27 since they were hiding 348K legit Wall St rating rows.
_YT_VIS_BARE = YT_VISIBLE_FILTER_SQL
_YT_VIS_P = yt_visible_filter("p")
# include_alt_sources=True: EVERY hedged usage in this file is forecaster-
# scoped (WHERE forecaster_id = :fid), so an insider/congress forecaster's own
# profile + drill-down must show their own rows. This is a no-op for normal
# analysts/creators (they carry no insider/congress rows). Cross-sectional
# leakage is still blocked everywhere else by the default-excluding bundle and
# by these forecasters never receiving cached stats — see ALT_SOURCE_TYPES.
_HEDGED_P = hedged_filter_sql("p", include_alt_sources=True)
_HEDGED_NA = hedged_filter_sql("predictions", include_alt_sources=True)

router = APIRouter()


def _whole_record(db, forecaster_id, pred_counts):
    from services.whole_record import whole_record_for
    return whole_record_for(db, forecaster_id, pred_counts)

_forecaster_cache: dict[tuple[int, str | None], tuple] = {}
FORECASTER_CACHE_TTL = 300


def slugify(name: str) -> str:
    """Convert forecaster name to URL slug: 'Dan Ives' → 'dan-ives'"""
    s = name.lower().strip()
    s = re.sub(r'[^a-z0-9]+', '-', s)
    s = s.strip('-')
    return s or 'unknown'


def _build_accuracy_trend(forecaster_id: int, db: Session, sector: str = None) -> list:
    """Build prediction-by-prediction cumulative accuracy trend.
    Uses three-tier scoring: hit/correct=1.0, near=0.5, miss/incorrect=0.

    Sector matching mirrors the sector_strengths canonicalization (ship
    31f1649): try canonical(p.sector), fall back to canonical(ts.sector),
    surface UNKNOWN as "Other". Without this, the trend used to filter
    on raw p.sector only — meaning rows recovered by the ts.sector
    fallback (e.g. p.sector='Other' but ts.sector='Utilities') showed
    up in the sector_strengths tab count but vanished from the chart.

    The pair-enumeration trick keeps it a single hot query: pre-query
    the (p.sector, ts.sector) pairs for this forecaster, Python-
    canonicalize them, then pass the matching set into the main query
    as an OR-of-pairs filter. Pre-query is bounded by O(distinct
    sector pairs) which is < 30 even for huge analysts.
    """

    base_where = (
        "WHERE p.forecaster_id = :fid AND p.outcome IN "
        "('hit','near','miss','correct','incorrect') "
        f"AND {_YT_VIS_P}{_HEDGED_P}"
    )
    params = {"fid": forecaster_id}
    sector_filter = ""

    if sector and sector != "All":
        try:
            pair_rows = db.execute(sql_text(f"""
                SELECT DISTINCT p.sector, ts.sector
                FROM predictions p
                LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
                {base_where}
            """), params).fetchall()
        except Exception:
            return []
        from services.sector_filter import effective_sector
        matching_pairs = []
        for p_sec, ts_sec in pair_rows:
            if effective_sector(p_sec, ts_sec) == sector:
                matching_pairs.append((p_sec, ts_sec))
        if not matching_pairs:
            return []
        # IS NOT DISTINCT FROM treats NULL = NULL as TRUE, so pairs where
        # one side is NULL still match correctly via parameter binding.
        clauses = []
        for i, (p_sec, ts_sec) in enumerate(matching_pairs):
            pkey, tkey = f"p{i}", f"t{i}"
            clauses.append(
                f"(p.sector IS NOT DISTINCT FROM :{pkey} "
                f"AND ts.sector IS NOT DISTINCT FROM :{tkey})"
            )
            params[pkey] = p_sec
            params[tkey] = ts_sec
        sector_filter = " AND (" + " OR ".join(clauses) + ")"

    try:
        rows = db.execute(sql_text(f"""
            SELECT p.outcome
            FROM predictions p
            LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
            {base_where}{sector_filter}
            ORDER BY COALESCE(p.evaluated_at, p.evaluation_date, p.prediction_date) ASC
        """), params).fetchall()
    except Exception:
        return []

    if len(rows) < 5:
        return []

    trend = []
    hits = 0
    nears = 0
    for i, r in enumerate(rows):
        if r[0] in ("hit", "correct"):
            hits += 1
        elif r[0] == "near":
            nears += 1
        total = i + 1
        acc = round((hits + nears * 0.5) / total * 100, 1)
        if total <= 10 or total % max(1, len(rows) // 50) == 0 or total == len(rows):
            trend.append({
                "prediction_number": total,
                "cumulative_accuracy": acc,
                "correct": hits,
                "total": total,
            })

    return trend


@router.get("/forecasters")
@limiter.limit("60/minute")
def list_forecasters(request: Request, limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    forecasters = db.query(Forecaster).filter(Forecaster.total_predictions > 0).order_by(Forecaster.name).limit(limit).all()
    return [{"id": f.id, "name": f.name, "handle": f.handle, "channel_url": f.channel_url,
             "subscriber_count": f.subscriber_count, "profile_image_url": f.profile_image_url} for f in forecasters]


@router.get("/forecasters/all")
@limiter.limit("60/minute")
def list_all_forecasters(
    request: Request,
    letter: str = Query(None),
    search: str = Query(None),
    q: str = Query(None),
    limit: int = Query(500, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    """Full forecaster list for the Forecasters page. Supports alphabetical
    and search filtering. Returns all forecasters that have at least one
    prediction (any outcome), including YouTube channel forecasters."""
    query = db.query(Forecaster)

    search_term = search or q
    if search_term and search_term.strip():
        pattern = f"%{search_term.strip().lower()}%"
        query = query.filter(func.lower(Forecaster.name).like(pattern))
    elif letter and len(letter) == 1 and letter.isalpha():
        query = query.filter(Forecaster.name.ilike(f"{letter}%"))

    forecasters = query.order_by(Forecaster.name).limit(limit).all()

    results = []
    for f in forecasters:
        total = f.total_predictions or 0
        scored = total
        accuracy = float(f.accuracy_score or 0)
        is_ranked = total >= 10 and accuracy > 0
        results.append({
            "id": f.id,
            "name": f.name,
            "handle": f.handle,
            "platform": f.platform or "youtube",
            "channel_url": f.channel_url,
            "subscriber_count": f.subscriber_count,
            "profile_image_url": f.profile_image_url,
            "total_predictions": total,
            "scored_predictions": scored,
            "accuracy": accuracy if scored > 0 else None,
            "is_ranked": is_ranked,
        })
    return results


@router.get("/forecaster/{forecaster_id}")
# One allowance for the expert page by number and by name together: reading
# lists through both doubled what one address could take.
@limiter.shared_limit(EXPERT_PAGE_LIMIT, scope="expert-page")
def get_forecaster(
    request: Request,
    forecaster_id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    filter: str = Query(None),
    sector: str = Query(None),
    db: Session = Depends(get_db),
):
    # Older calls may need a free account; off unless its switches are set
    # (services/account_depth). With them off, depth.rows is the old cap.
    depth = _list_depth(request, db, page, limit)

    # Fast path: return cached stats + fresh predictions (1 DB query)
    cached = _forecaster_cache.get((forecaster_id, sector))
    if cached and (_time.time() - cached[1]) < FORECASTER_CACHE_TTL:
        result = dict(cached[0])
        result["predictions"] = _get_preds(forecaster_id, page, limit, filter, sector, db, depth)
        return _mark_depth(result, depth, page, limit)

    # Uncached: 1 query for forecaster + 1 for predictions
    f = db.query(Forecaster).filter(Forecaster.id == forecaster_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Forecaster not found")

    # Quick stats: earliest prediction date + total rows. sector_count is
    # now computed post-canonicalization (see the loop below) so the
    # header "N sectors" number is capped at 11 Morningstar buckets
    # instead of counting every raw SIC variant as a distinct sector.
    try:
        extra = db.execute(sql_text(f"""
            SELECT MIN(prediction_date), COUNT(*)
            FROM predictions WHERE forecaster_id = :fid
              AND {_YT_VIS_BARE}{_HEDGED_NA}
        """), {"fid": forecaster_id}).first()
        first_pred_date = extra[0].isoformat() if extra and extra[0] else None
        total_all = extra[1] if extra else 0
    except Exception:
        first_pred_date = None
        total_all = f.total_predictions or 0

    # Canonical sector_count — distinct Morningstar sectors across this
    # forecaster's predictions (post-alias-mapping). Used as the "N sectors"
    # display in the profile header.
    sector_count = 0
    try:
        from services.sector_filter import effective_sector
        from utils.sector import MORNINGSTAR_SECTORS
        raw_sector_rows = db.execute(sql_text(f"""
            SELECT DISTINCT p.sector, ts.sector
            FROM predictions p
            LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
            WHERE p.forecaster_id = :fid
              AND {_YT_VIS_P}{_HEDGED_P}
        """), {"fid": forecaster_id}).fetchall()
        sector_count = len(
            {effective_sector(r[0], r[1]) for r in raw_sector_rows}
            & set(MORNINGSTAR_SECTORS)
        )
    except Exception:
        sector_count = 0

    # Primary source for this forecaster
    primary_source = None
    primary_verified_by = None
    try:
        # Broader exclusion than the original (which only filtered
        # youtube_haiku_v1 + NULL ts): now excludes every YouTube row
        # with NULL source_timestamp_seconds, regardless of classifier.
        src_row = db.execute(sql_text(f"""
            SELECT source_type, COUNT(*) as cnt FROM predictions
            WHERE forecaster_id = :fid AND source_type IS NOT NULL
              AND {_YT_VIS_BARE}{_HEDGED_NA}
            GROUP BY source_type ORDER BY cnt DESC LIMIT 1
        """), {"fid": forecaster_id}).first()
        if src_row:
            primary_source = src_row[0]
        vb_row = db.execute(sql_text(f"""
            SELECT verified_by, COUNT(*) as cnt FROM predictions
            WHERE forecaster_id = :fid AND verified_by IS NOT NULL
              AND {_YT_VIS_BARE}{_HEDGED_NA}
            GROUP BY verified_by ORDER BY cnt DESC LIMIT 1
        """), {"fid": forecaster_id}).first()
        if vb_row:
            primary_verified_by = vb_row[0]
    except Exception:
        pass

    # Prediction counts by outcome + direction (single query)
    pred_counts = {"all": 0, "evaluated": 0, "pending": 0, "hits": 0, "nears": 0, "misses": 0, "correct": 0, "incorrect": 0, "bullish": 0, "bearish": 0, "neutral": 0}
    try:
        # Restrict to the DISPLAYABLE population — scored (hit/near/miss/
        # correct/incorrect) + pending — so every section on the profile counts
        # the same rows. Without this, the direction buckets below counted
        # unresolved/no_data rows (outcome NULL / 'no_data') that the outcome
        # buckets skip, so Direction Mix totalled MORE than the Accuracy
        # Breakdown (224 vs 218) for the same forecaster. Now both sum to
        # evaluated + pending, and "X Scored" (evaluated) + pending fully
        # accounts for the displayed total.
        count_rows = db.execute(sql_text(f"""
            SELECT outcome, direction, COUNT(*) FROM predictions
            WHERE forecaster_id = :fid
              AND outcome IN ('hit','near','miss','correct','incorrect','pending')
              AND {_YT_VIS_BARE}{_HEDGED_NA}
            GROUP BY outcome, direction
        """), {"fid": forecaster_id}).fetchall()
        for r in count_rows:
            outcome, direction, cnt = r[0], r[1], r[2]
            pred_counts["all"] += cnt
            if outcome in ("hit", "correct"):
                pred_counts["hits"] += cnt
                pred_counts["correct"] += cnt
                pred_counts["evaluated"] += cnt
            elif outcome == "near":
                pred_counts["nears"] += cnt
                pred_counts["evaluated"] += cnt
            elif outcome in ("miss", "incorrect"):
                pred_counts["misses"] += cnt
                pred_counts["incorrect"] += cnt
                pred_counts["evaluated"] += cnt
            elif outcome == "pending":
                pred_counts["pending"] += cnt
            if direction == "bullish":
                pred_counts["bullish"] += cnt
            elif direction == "bearish":
                pred_counts["bearish"] += cnt
            elif direction == "neutral":
                pred_counts["neutral"] += cnt
    except Exception as e:
        print(f"[Forecaster] Count query error for {forecaster_id}: {e}")

    # Calculate accuracy from actual prediction outcomes (not stale cached value)
    if pred_counts["evaluated"] > 0:
        live_accuracy = round((pred_counts["hits"] + pred_counts["nears"] * 0.5) / pred_counts["evaluated"] * 100, 1)
    else:
        live_accuracy = 0

    # Ship #13 Bug D: "scorable" count = scored + in-flight. This is the
    # single number that matches the stats block (Hits + Nears + Misses +
    # Pending), which is what we want in the header subtitle. total_all
    # includes unresolved/unknown rows that inflated the header to 11589
    # while the tabs and stats block counted 4186.
    scorable_predictions = pred_counts["evaluated"] + pred_counts["pending"]

    # Revisions count — how many of this forecaster's predictions are
    # revisions of earlier ones (revision_of IS NOT NULL). Small stat
    # shown on the profile page; doesn't affect accuracy calculations.
    revisions_made = 0
    try:
        revisions_made = int(db.execute(sql_text(f"""
            SELECT COUNT(*) FROM predictions
            WHERE forecaster_id = :fid AND revision_of IS NOT NULL
              AND {_YT_VIS_BARE}{_HEDGED_NA}
        """), {"fid": forecaster_id}).scalar() or 0)
    except Exception:
        revisions_made = 0

    # Ranked lists — every distinct list_id this forecaster has published,
    # with the individual items. Powers the "Ranked Lists" section on the
    # profile page. Gracefully degrades if list_id column is missing.
    ranked_lists: list = []
    ranking_stats = {
        "lists_published": 0,
        "evaluated_lists": 0,
        "ranking_accuracy": None,
    }
    try:
        list_rows = db.execute(sql_text(f"""
            SELECT list_id, list_rank, ticker, direction, actual_return,
                   outcome, prediction_date
            FROM predictions
            WHERE forecaster_id = :fid
              AND list_id IS NOT NULL
              AND list_rank IS NOT NULL
              AND {_YT_VIS_BARE}{_HEDGED_NA}
            ORDER BY prediction_date DESC, list_id, list_rank
        """), {"fid": forecaster_id}).fetchall()
        by_list_id: dict = {}
        for lr in list_rows:
            lid = lr[0]
            if lid not in by_list_id:
                by_list_id[lid] = {
                    "list_id": lid,
                    "prediction_date": lr[6].isoformat() if lr[6] else None,
                    "items": [],
                }
            by_list_id[lid]["items"].append({
                "rank": int(lr[1]) if lr[1] is not None else None,
                "ticker": lr[2],
                "direction": lr[3],
                "actual_return": float(lr[4]) if lr[4] is not None else None,
                "outcome": lr[5],
            })
        total_pairs = 0
        correct_pairs = 0
        evaluated_lists = 0
        for lid, entry in by_list_id.items():
            items = entry["items"]
            scored = [
                it for it in items
                if it["actual_return"] is not None
                and it["outcome"] in ("hit", "near", "miss", "correct", "incorrect")
            ]
            entry["items_scored"] = len(scored)
            if len(scored) >= 2:
                evaluated_lists += 1
                scored.sort(key=lambda x: x["rank"] or 0)
                list_pairs = 0
                list_correct = 0
                for i in range(len(scored)):
                    for j in range(i + 1, len(scored)):
                        list_pairs += 1
                        if scored[i]["actual_return"] > scored[j]["actual_return"]:
                            list_correct += 1
                entry["pairs_total"] = list_pairs
                entry["pairs_correct"] = list_correct
                entry["ranking_accuracy"] = (
                    round(list_correct / list_pairs * 100, 1) if list_pairs > 0 else None
                )
                total_pairs += list_pairs
                correct_pairs += list_correct
            else:
                entry["pairs_total"] = 0
                entry["pairs_correct"] = 0
                entry["ranking_accuracy"] = None
            # Also build a "by actual return" ordering for the diff view
            by_return = sorted(
                [it for it in items if it["actual_return"] is not None],
                key=lambda x: x["actual_return"],
                reverse=True,
            )
            entry["by_return_order"] = by_return
        ranked_lists = list(by_list_id.values())
        ranking_stats["lists_published"] = len(ranked_lists)
        ranking_stats["evaluated_lists"] = evaluated_lists
        if evaluated_lists >= 2 and total_pairs > 0:
            ranking_stats["ranking_accuracy"] = round(
                correct_pairs / total_pairs * 100, 1
            )
    except Exception:
        pass

    # Per-category stats (ticker_call / sector_call / macro_call /
    # conditional_call). Exposes the split so the profile page can
    # render each category separately without inflating the main
    # accuracy number. 'unresolved' outcomes on conditional_call rows
    # are counted as conditional_unresolved_total and EXCLUDED from
    # the accuracy denominator — an unresolved trigger means the
    # prediction was never tested, so it doesn't count for or against
    # the forecaster. Gracefully degrades if the prediction_category
    # column doesn't exist.
    category_stats = {
        "ticker_call_total": 0, "ticker_call_accuracy": None,
        "sector_call_total": 0, "sector_call_accuracy": None,
        "macro_call_total": 0, "macro_call_accuracy": None,
        "conditional_call_total": 0, "conditional_call_accuracy": None,
        "conditional_unresolved_total": 0,
        "regime_call_total": 0, "regime_call_accuracy": None,
    }
    try:
        cat_rows = db.execute(sql_text(f"""
            SELECT COALESCE(prediction_category, 'ticker_call') as cat,
                   COUNT(*) FILTER (WHERE outcome IN ('hit','near','miss','correct','incorrect')) as evaluated,
                   SUM(CASE WHEN outcome IN ('hit','correct') THEN 1.0
                            WHEN outcome = 'near' THEN 0.5 ELSE 0 END) as score,
                   COUNT(*) FILTER (WHERE outcome = 'unresolved') as unresolved
            FROM predictions WHERE forecaster_id = :fid
              AND {_YT_VIS_BARE}{_HEDGED_NA}
            GROUP BY COALESCE(prediction_category, 'ticker_call')
        """), {"fid": forecaster_id}).fetchall()
        for row in cat_rows:
            cat = str(row[0] or "ticker_call")
            evaluated = int(row[1] or 0)
            score = float(row[2] or 0.0)
            unresolved = int(row[3] or 0)
            if cat == "sector_call":
                category_stats["sector_call_total"] = evaluated
                if evaluated > 0:
                    category_stats["sector_call_accuracy"] = round(score / evaluated * 100, 1)
            elif cat == "macro_call":
                category_stats["macro_call_total"] = evaluated
                if evaluated > 0:
                    category_stats["macro_call_accuracy"] = round(score / evaluated * 100, 1)
            elif cat == "conditional_call":
                category_stats["conditional_call_total"] = evaluated
                if evaluated > 0:
                    category_stats["conditional_call_accuracy"] = round(score / evaluated * 100, 1)
                category_stats["conditional_unresolved_total"] = unresolved
            elif cat == "regime_call":
                category_stats["regime_call_total"] = evaluated
                if evaluated > 0:
                    category_stats["regime_call_accuracy"] = round(score / evaluated * 100, 1)
            elif cat == "ticker_call":
                category_stats["ticker_call_total"] = evaluated
                if evaluated > 0:
                    category_stats["ticker_call_accuracy"] = round(score / evaluated * 100, 1)
            # else: unknown future category — ignore rather than
            # silently merging into ticker_call
    except Exception:
        pass

    # Dormancy fields. Computed LIVE from the predictions table so a
    # forecaster that just inserted a new prediction stops showing the
    # stale "dormant" banner immediately — the cached last_prediction_at
    # on the forecasters row only refreshes every 2h via
    # refresh_all_forecaster_stats, which caused user-visible stale
    # "dormant 812 days" banners between refresh windows.
    last_pred_at = getattr(f, "last_prediction_at", None)
    try:
        live_last = db.execute(
            sql_text(
                "SELECT MAX(prediction_date) FROM predictions "
                "WHERE forecaster_id = :fid "
                f"AND {_YT_VIS_BARE}{_HEDGED_NA}"
            ),
            {"fid": forecaster_id},
        ).scalar()
        if live_last is not None:
            last_pred_at = live_last
    except Exception:
        # Fall back to the cached column if the live query fails.
        pass
    days_since_last = None
    if last_pred_at:
        try:
            days_since_last = (datetime.datetime.utcnow() - last_pred_at).days
        except Exception:
            days_since_last = None
    # Dormancy threshold mirrors refresh_all_forecaster_stats: 30 days.
    # The live check catches a NEW call right away (not dormant any more);
    # the cached flag is feed-aware (services/dormancy.py): it stays False
    # for forecasters whose only feeds went dark, so our own ingestion gap
    # is not shown as "inactive". Dormant only when both agree.
    is_dormant = (
        last_pred_at is None
        or (days_since_last is not None and days_since_last >= 30)
    ) and bool(getattr(f, "is_dormant", True))

    result = {
        "id": f.id, "name": f.name, "handle": f.handle,
        "slug": getattr(f, 'slug', None) or slugify(f.name),
        "platform": f.platform or "youtube",
        "primary_source": primary_source, "primary_verified_by": primary_verified_by,
        "channel_url": f.channel_url,
        "subscriber_count": f.subscriber_count, "profile_image_url": f.profile_image_url,
        "bio": f.bio,
        "firm": getattr(f, 'firm', None),
        "firm_url": get_firm_url(getattr(f, 'firm', None)),
        "streak": {"type": "none", "count": 0},
        "accuracy_rate": live_accuracy,
        "total_predictions": pred_counts["evaluated"],
        "evaluated_predictions": pred_counts["evaluated"],
        "correct_predictions": pred_counts["hits"],
        "alpha": float(f.alpha or 0),
        "avg_return": float(f.avg_return or 0),
        "first_prediction_date": first_pred_date,
        "sector_count": sector_count,
        "total_all_predictions": total_all,
        "scorable_predictions": scorable_predictions,
        "sector_strengths": [],
        "accuracy_over_time": _build_accuracy_trend(forecaster_id, db, sector),
        "prediction_counts": pred_counts,
        # One verdict on the whole history, the same as on every board
        # (services/whole_record).
        "whole_record": _whole_record(db, forecaster_id, pred_counts),
        "category_stats": category_stats,
        "ranked_lists": ranked_lists,
        "ranking_stats": ranking_stats,
        "revisions_made": revisions_made,
        "predictions": _get_preds(forecaster_id, page, limit, filter, sector, db, depth),
        "disclosed_positions": [],
        "conflict_stats": {"total": 0, "conflicts": 0, "rate": 0},
        # Dormancy
        "is_dormant": is_dormant,
        "last_prediction_at": last_pred_at.isoformat() if last_pred_at else None,
        "days_since_last_prediction": days_since_last,
    }

    # Cache the base stats (without predictions)
    cache_data = {k: v for k, v in result.items() if k != "predictions"}
    _forecaster_cache[(forecaster_id, sector)] = (cache_data, _time.time())

    return _mark_depth(result, depth, page, limit)


@router.get("/forecaster/by-slug/{slug}")
@limiter.shared_limit(EXPERT_PAGE_LIMIT, scope="expert-page")
def get_forecaster_by_slug(
    request: Request,
    slug: str,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    filter: str = Query(None),
    sector: str = Query(None),
    db: Session = Depends(get_db),
):
    """Look up forecaster by URL slug (e.g. 'dan-ives')."""
    f = db.query(Forecaster).filter(Forecaster.slug == slug).first()
    if not f:
        raise HTTPException(status_code=404, detail="Forecaster not found")
    # Delegate to the main endpoint
    return get_forecaster(request, f.id, page, limit, filter, sector, db)


@router.get("/forecaster/{forecaster_id}/sectors")
@limiter.limit("30/minute")
def get_forecaster_sectors(request: Request, forecaster_id: int, db: Session = Depends(get_db)):
    """Lazy-loaded sector strengths and prediction counts."""
    try:
        # Show sector breakdown for ALL predictions (not just scored).
        # GROUP BY (p.sector, ts.sector) instead of the coalesced single
        # column so the Python post-processor can fall back to ts.sector
        # when p.sector canonicalizes to UNKNOWN. Benzinga ships a literal
        # "Other" label for ~half of an analyst's coverage on some names
        # — without this fallback those rows used to be silently dropped
        # from the sector strip even though ticker_sectors knows the
        # real Morningstar sector for the ticker.
        sector_rows = db.execute(sql_text(f"""
            SELECT p.sector AS p_sec, ts.sector AS ts_sec,
                   COUNT(*) as total,
                   SUM(CASE WHEN p.outcome IN ('hit','correct') THEN 1 ELSE 0 END) as hits,
                   SUM(CASE WHEN p.outcome = 'near' THEN 1 ELSE 0 END) as nears,
                   SUM(CASE WHEN p.outcome IN ('hit','near','miss','correct','incorrect') THEN 1 ELSE 0 END) as scored
            FROM predictions p
            LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
            WHERE p.forecaster_id = :fid
              AND COALESCE(NULLIF(p.sector, ''), ts.sector) IS NOT NULL
              AND COALESCE(NULLIF(p.sector, ''), ts.sector) != ''
              AND {_YT_VIS_P}{_HEDGED_P}
            GROUP BY p.sector, ts.sector ORDER BY total DESC
        """), {"fid": forecaster_id}).fetchall()
        # Canonicalize each raw row, trying p.sector first and falling
        # back to ts.sector when p's value maps to UNKNOWN. canonical_
        # sector() is applied to both candidates so SIC-style labels in
        # either column get folded to Morningstar buckets.
        # services/sector_filter.effective_sector is the one rule every
        # view uses. The residual bucket surfaces as "Other" instead of
        # being dropped — keeps the math reconciling end-to-end (sum of
        # visible sector scored counts == All scored). _build_accuracy_
        # trend uses the same rule, so clicking a tab filters the chart
        # correctly.
        from services.sector_filter import effective_sector
        by_canonical: dict = {}
        for r in sector_rows:
            p_sec, ts_sec, total, hits, nears, scored = r
            canon = effective_sector(p_sec, ts_sec)
            bucket = by_canonical.setdefault(canon, {"total": 0, "hits": 0, "nears": 0, "scored": 0})
            bucket["total"] += int(total or 0)
            bucket["hits"] += int(hits or 0)
            bucket["nears"] += int(nears or 0)
            bucket["scored"] += int(scored or 0)
        sectors = []
        for canon, agg in by_canonical.items():
            scored = agg["scored"]
            # Skip sectors that have only pending predictions — surfacing
            # them with accuracy=0 reads as "0% in this sector" in the UI
            # (see Andre Madrid Basic Materials: 1 pending → ts=0%). The
            # no-fake-data rule says omit, not placeholder.
            if scored == 0:
                continue
            acc = round((agg["hits"] + agg["nears"] * 0.5) / scored * 100, 1)
            sectors.append({
                "sector": canon,
                "accuracy": acc,
                "count": agg["total"],
                "scored": scored,
            })
        sectors.sort(key=lambda s: s["count"], reverse=True)
    except Exception:
        sectors = []

    try:
        count_rows = db.execute(sql_text(f"""
            SELECT outcome, COUNT(*) FROM predictions
            WHERE forecaster_id = :fid
              AND {_YT_VIS_BARE}{_HEDGED_NA}
            GROUP BY outcome
        """), {"fid": forecaster_id}).fetchall()
        counts = {r[0]: r[1] for r in count_rows}
    except Exception:
        counts = {}

    # Direction breakdown
    dir_counts = {"bullish": 0, "bearish": 0, "neutral": 0}
    try:
        dir_rows = db.execute(sql_text(f"""
            SELECT direction, COUNT(*) FROM predictions
            WHERE forecaster_id = :fid AND direction IS NOT NULL
              AND {_YT_VIS_BARE}{_HEDGED_NA}
            GROUP BY direction
        """), {"fid": forecaster_id}).fetchall()
        for r in dir_rows:
            if r[0] in dir_counts:
                dir_counts[r[0]] = r[1]
    except Exception:
        pass

    return {
        "sector_strengths": sectors,
        "prediction_counts": {
            "all": sum(counts.values()),
            "evaluated": counts.get("hit", 0) + counts.get("near", 0) + counts.get("miss", 0) + counts.get("correct", 0) + counts.get("incorrect", 0),
            "pending": counts.get("pending", 0),
            "hits": counts.get("hit", 0) + counts.get("correct", 0),
            "nears": counts.get("near", 0),
            "misses": counts.get("miss", 0) + counts.get("incorrect", 0),
            "correct": counts.get("hit", 0) + counts.get("correct", 0),
            "incorrect": counts.get("miss", 0) + counts.get("incorrect", 0),
            "bullish": dir_counts["bullish"],
            "bearish": dir_counts["bearish"],
            "neutral": dir_counts["neutral"],
        },
    }


@router.get("/forecaster/{forecaster_id}/on-ticker/{ticker}")
@limiter.limit("60/minute")
def get_forecaster_on_ticker(request: Request, forecaster_id: int, ticker: str,
                             db: Session = Depends(get_db)):
    """This forecaster's record on one stock: right / close / wrong, split by
    up and down calls, open calls and their latest calls on it. Outcomes and
    dates only."""
    import re as _re
    from services.call_check import forecaster_on_ticker
    if not _re.match(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,14}$", ticker):
        raise HTTPException(status_code=404, detail="Unknown ticker")
    if not db.execute(sql_text("SELECT 1 FROM forecasters WHERE id = :f"),
                      {"f": forecaster_id}).first():
        raise HTTPException(status_code=404, detail="Forecaster not found")
    # A symbol nobody has heard of (no reference row, no call ever filed on
    # it) is a typo, not "0 calls": answer 404 like the stock page does,
    # instead of a 200 full of zeros that reads as a real empty record.
    from utils.ticker import canonical_ticker, ticker_is_known
    if not ticker_is_known(db, canonical_ticker(ticker)):
        raise HTTPException(status_code=404, detail="Unknown ticker")
    return forecaster_on_ticker(db, forecaster_id, ticker)


@router.get("/forecaster/{forecaster_id}/accuracy-periods")
@limiter.limit("60/minute")
def get_forecaster_accuracy_periods(request: Request, forecaster_id: int,
                                    db: Session = Depends(get_db)):
    """Exact right / close / wrong counts for the last 12 months and the last
    2 years, by the day each call's result came in. Counts only."""
    from services.forecaster_activity import accuracy_periods
    if not db.execute(sql_text("SELECT 1 FROM forecasters WHERE id = :f"),
                      {"f": forecaster_id}).first():
        raise HTTPException(status_code=404, detail="Forecaster not found")
    return accuracy_periods(db, forecaster_id, datetime.datetime.utcnow())


@router.get("/forecaster/{forecaster_id}/activity")
@limiter.limit("60/minute")
def get_forecaster_activity(request: Request, forecaster_id: int,
                            days: int = Query(7, ge=1, le=31),
                            db: Session = Depends(get_db)):
    """What happened lately with one forecaster: their calls that got a
    result in the last `days` days, and the calls they made in that time.
    Outcomes, directions and dates only."""
    from services.forecaster_activity import forecaster_activity
    if not db.execute(sql_text("SELECT 1 FROM forecasters WHERE id = :f"),
                      {"f": forecaster_id}).first():
        raise HTTPException(status_code=404, detail="Forecaster not found")
    return forecaster_activity(db, forecaster_id, days, datetime.datetime.utcnow())


_compare_cache: dict = {}
_COMPARE_TTL_S = 600


@router.get("/forecasters/compare")
@limiter.limit("30/minute")
def compare_two_forecasters(request: Request, a: int = Query(..., ge=1),
                            b: int = Query(..., ge=1),
                            sector: str | None = Query(None, max_length=60),
                            db: Session = Depends(get_db)):
    """Two forecasters side by side (optionally in one sector): right / close
    / wrong, 13-week return of up calls above the S&P 500, the always-up
    comparison, and a head-to-head on stocks both called. Cached 10 minutes."""
    from services.forecaster_compare import compare_forecasters
    if a == b:
        raise HTTPException(status_code=400, detail="Pick two different forecasters")
    found = {r[0] for r in db.execute(
        sql_text("SELECT id FROM forecasters WHERE id IN (:a, :b)"), {"a": a, "b": b})}
    if found != {a, b}:
        raise HTTPException(status_code=404, detail="Forecaster not found")
    sector = (sector or "").strip() or None
    key = (a, b, sector)
    hit = _compare_cache.get(key)
    if hit and (_time.time() - hit[1]) < _COMPARE_TTL_S:
        return hit[0]
    value = compare_forecasters(db, a, b, sector)
    if value is None:
        raise HTTPException(status_code=404, detail="Not available")
    if len(_compare_cache) > 500:
        _compare_cache.clear()
    _compare_cache[key] = (value, _time.time())
    return value


@router.get("/forecaster/{forecaster_id}/accuracy-chart")
@limiter.limit("30/minute")
def get_accuracy_chart(request: Request, forecaster_id: int, db: Session = Depends(get_db)):
    """Lazy-loaded accuracy over time chart data."""
    try:
        rows = db.execute(sql_text(f"""
            SELECT prediction_date, ticker, direction, outcome
            FROM predictions
            WHERE forecaster_id = :fid AND outcome IN ('hit','near','miss','correct','incorrect'){_HEDGED_NA}
            ORDER BY prediction_date ASC LIMIT 50
        """), {"fid": forecaster_id}).fetchall()
        cum_c = cum_t = 0
        data = []
        for r in rows:
            cum_t += 1
            if r[3] == "correct":
                cum_c += 1
            data.append({"date": r[0].strftime("%Y-%m-%d") if r[0] else "", "cumulative_accuracy": round(cum_c / cum_t * 100, 1),
                         "ticker": r[1], "direction": r[2], "outcome": r[3]})
        return data
    except Exception:
        return []


def _list_depth(request, db, page, limit):
    """The one depth decision for an expert's list (services/account_depth)."""
    from services import account_depth
    from utils.list_depth import profile_max_rows
    depth = account_depth.decide(request, db, (page - 1) * limit, limit, profile_max_rows())
    if depth.refuse:
        now = _time.time()
        raise HTTPException(status_code=429, detail=account_depth.REFUSE_TEXT,
                            headers={"Retry-After": str(int(86400 - now % 86400))})
    return depth


def _mark_depth(result, depth, page, limit):
    """Count an account's deep rows; tell a caller without one that older
    calls need an account. Adds nothing when the switches are off."""
    from services import account_depth
    from utils.list_depth import profile_max_rows
    account_depth.after_fetch(depth, (page - 1) * limit, len(result.get("predictions") or []))
    if depth.blocked:
        total = (result.get("prediction_counts") or {}).get("all") or result.get("total_predictions") or 0
        result["more_requires_account"] = True
        result["older_calls"] = account_depth.older_calls(int(total), profile_max_rows())
    return result


def _get_preds(fid, page, limit, filter_type, sector, db, depth=None):
    """Single fast query for paginated predictions."""
    from utils.list_depth import clip_to_depth, profile_max_rows
    offset = (page - 1) * limit
    # Optional depth cap on one expert's list (PUBLIC_PROFILE_MAX_ROWS, off
    # by default): past it the page is empty. With an account rule in play,
    # depth.rows already holds the rows this caller may see.
    limit = depth.rows if depth is not None else clip_to_depth(offset, limit, profile_max_rows())
    if limit <= 0:
        return []
    # Always hide legacy YouTube rows missing source_timestamp_seconds
    # — they're not countable until the backfill worker fills the
    # timestamp. The helper writes p.-aliased since the main query
    # uses "FROM predictions p". Qwen LoRA rows also hidden via
    # NON_QWEN_P during the audit phase.
    where = f" AND {_YT_VIS_P}{_HEDGED_P}"
    params = {"fid": fid, "lim": limit, "off": offset}
    # Filter columns must be p.-qualified: the main query self-joins
    # predictions (prior) and joins ticker_sectors, so a bare "outcome" or
    # "sector" is ambiguous and the filtered query errors out.
    if filter_type == "evaluated":
        where += " AND p.outcome IN ('hit','near','miss','correct','incorrect')"
    elif filter_type == "pending":
        where += " AND p.outcome = 'pending'"
    elif filter_type == "correct" or filter_type == "hit":
        where += " AND p.outcome IN ('hit','correct')"
    elif filter_type == "incorrect" or filter_type == "miss":
        where += " AND p.outcome IN ('miss','incorrect')"
    if sector:
        where += " AND p.sector = :sec"
        params["sec"] = sector

    try:
        rows = db.execute(sql_text(f"""
            SELECT p.id, p.ticker, p.direction, p.target_price, p.entry_price,
                   p.prediction_date, p.evaluation_date, p.window_days,
                   p.outcome, p.actual_return, p.evaluation_summary,
                   p.sector, p.context, p.exact_quote, p.source_url, p.archive_url,
                   p.source_type, p.source_platform_id, p.video_timestamp_sec,
                   p.verified_by, p.has_conflict, p.conflict_note,
                   ts.logo_domain, ts.logo_url, ts.company_name,
                   p.url_quality,
                   p.revision_of, prior.target_price AS previous_target,
                   prior.direction AS previous_direction,
                   EXISTS (
                       SELECT 1 FROM predictions later
                       WHERE later.revision_of = p.id
                   ) AS was_superseded,
                   p.prediction_category,
                   p.trigger_condition, p.trigger_type, p.trigger_ticker,
                   p.trigger_price, p.trigger_deadline, p.trigger_fired_at,
                   p.outcome_window_days,
                   p.regime_type, p.regime_instrument,
                   p.regime_max_drawdown, p.regime_max_runup,
                   p.regime_new_highs, p.regime_new_lows,
                   p.source_timestamp_seconds, p.source_timestamp_method,
                   p.source_verbatim_quote, p.source_timestamp_confidence,
                   p.inferred_timeframe_days, p.timeframe_source,
                   p.timeframe_category, p.conviction_level,
                   p.evaluation_deferred, p.evaluation_deferred_reason
            FROM predictions p
            LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
            LEFT JOIN predictions prior ON prior.id = p.revision_of
            WHERE p.forecaster_id = :fid {where}
            ORDER BY CASE WHEN p.outcome IN ('hit','near','miss','correct','incorrect') THEN 0 ELSE 1 END,
                     p.prediction_date DESC
            LIMIT :lim OFFSET :off
        """), params).fetchall()
    except Exception:
        # Fallback to the pre-revision query shape for environments where
        # revision_of or trigger_* columns don't exist yet. The failed
        # statement leaves the transaction aborted, so roll back first or
        # the fallback fails too and the page silently shows no calls.
        try:
            db.rollback()
        except Exception:
            pass
        try:
            rows = db.execute(sql_text(f"""
                SELECT p.id, p.ticker, p.direction, p.target_price, p.entry_price,
                       p.prediction_date, p.evaluation_date, p.window_days,
                       p.outcome, p.actual_return, p.evaluation_summary,
                       p.sector, p.context, p.exact_quote, p.source_url, p.archive_url,
                       p.source_type, p.source_platform_id, p.video_timestamp_sec,
                       p.verified_by, p.has_conflict, p.conflict_note,
                       ts.logo_domain, ts.logo_url, ts.company_name,
                       p.url_quality,
                       NULL, NULL, NULL, FALSE,
                       NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
                       NULL, NULL, NULL, NULL, NULL, NULL,
                       NULL, NULL, NULL, NULL,
                       NULL, NULL, NULL, NULL,
                       NULL, NULL
                FROM predictions p
                LEFT JOIN ticker_sectors ts ON ts.ticker = p.ticker
                WHERE p.forecaster_id = :fid {where}
                ORDER BY CASE WHEN p.outcome IN ('hit','near','miss','correct','incorrect') THEN 0 ELSE 1 END,
                         p.prediction_date DESC
                LIMIT :lim OFFSET :off
            """), params).fetchall()
        except Exception:
            return []

    from services.return_display import verified_true_returns_batch
    _scored_outcomes = ("hit", "near", "miss", "correct", "incorrect")
    # DISPLAY the TRUE, price_bars-verified return (no +200 cap): a scored row
    # shows its real % when verifiable, else "—" (None). Unverifiable = no
    # price_bars coverage, entry_price off-tolerance, an impossible long, or an
    # extreme that fails the 2000% backstop. Stored actual_return is left
    # untouched (Part-1 floor/guard intact; aggregates unaffected). All scored
    # rows on the page are recomputed in ONE batched query (keyed by id).
    _ret_items = []
    for p in rows:
        if p[8] in _scored_outcomes:
            _pd, _ed, _w = p[5], p[6], (p[7] or 90)
            if not _ed and _pd:
                _ed = _pd + datetime.timedelta(days=_w)
            _ret_items.append((p[0], p[1], p[2], p[4], _pd, _ed, _w))
    _disp_returns = verified_true_returns_batch(db, _ret_items) if _ret_items else {}
    results = []
    for p in rows:
        pd = p[5]
        ed = p[6]
        w = p[7] or 90
        if not ed and pd:
            ed = pd + datetime.timedelta(days=w)
        disp_return = _disp_returns.get(p[0]) if p[8] in _scored_outcomes else p[9]
        results.append({
            "id": p[0], "ticker": p[1], "direction": p[2],
            "target_price": p[3], "entry_price": p[4],
            "prediction_date": pd.isoformat() if pd else None,
            "evaluation_date": ed.isoformat() if ed else None,
            "window_days": w,
            "time_horizon": "short" if w <= 30 else ("long" if w >= 365 else "medium"),
            "outcome": p[8], "actual_return": disp_return, "evaluation_summary": p[10],
            "sector": resolve_ticker_display_sector(p[1], p[11]), "context": p[12], "exact_quote": p[13],
            "source_url": p[14], "archive_url": p[15],
            "source_type": p[16], "source_platform_id": p[17],
            "video_timestamp_sec": p[18], "verified_by": p[19],
            "has_conflict": bool(p[20]), "conflict_note": p[21],
            "has_source": bool(p[14] and ('/status/' in (p[14] or '') or '/watch?v=' in (p[14] or ''))),
            "timestamp_display": format_timestamp(p[18]),
            "timestamp_url": get_youtube_timestamp_url(p[17], p[18]),
            "logo_domain": p[22], "logo_url": p[23], "company_name": resolve_ticker_display_name(p[1], p[24]),
            "url_quality": p[25],
            # Revision metadata (commit: target revisions ship). Both
            # fields are null/false for the vast majority of rows.
            "revision_of": p[26],
            "previous_target": float(p[27]) if p[27] is not None else None,
            "previous_direction": p[28],
            "was_superseded": bool(p[29]) if p[29] is not None else False,
            # Conditional-call metadata (ship #5). Populated only for
            # prediction_category='conditional_call' rows; NULL on
            # every other row. Frontend uses these to render the
            # IF/THEN card layout.
            "prediction_category": p[30],
            "trigger_condition": p[31],
            "trigger_type": p[32],
            "trigger_ticker": p[33],
            "trigger_price": float(p[34]) if p[34] is not None else None,
            "trigger_deadline": p[35].isoformat() if p[35] else None,
            "trigger_fired_at": p[36].isoformat() if p[36] else None,
            "outcome_window_days": p[37],
            # Regime-call metadata (ship #12). Populated only for
            # prediction_category='regime_call' rows; NULL on every
            # other row. Frontend uses these to render the REGIME
            # card with color-coded header + drawdown/runup metrics.
            "regime_type": p[38],
            "regime_instrument": p[39],
            "regime_max_drawdown": float(p[40]) if p[40] is not None else None,
            "regime_max_runup": float(p[41]) if p[41] is not None else None,
            "regime_new_highs": p[42],
            "regime_new_lows": p[43],
            # Source timestamp metadata (ship #9). Populated when
            # ENABLE_SOURCE_TIMESTAMPS is on AND the matcher resolved
            # the verbatim quote to a real second. NULL otherwise.
            # Frontend uses these to generate ?t=<N>s anchor links and
            # render the verbatim quote as an audit trail tooltip.
            "source_timestamp_seconds": p[44],
            "source_timestamp_method": p[45],
            "source_verbatim_quote": p[46],
            "source_timestamp_confidence": float(p[47]) if p[47] is not None else None,
            # Prediction metadata enrichment (ship #9 rescoped).
            # Populated when ENABLE_PREDICTION_METADATA_ENRICHMENT is
            # on. Frontend uses these to render the conviction pill
            # badge and the timeframe source tooltip.
            "inferred_timeframe_days": p[48],
            "timeframe_source": p[49],
            "timeframe_category": p[50],
            "conviction_level": p[51],
            # Evaluation deferral (long-horizon thesis gating)
            "evaluation_deferred": p[52],
            "evaluation_deferred_reason": p[53],
        })
    return results


# ── GET /api/forecaster/{forecaster_id}/simulator ────────────────────────────

_sim_cache: dict[int, tuple] = {}
_SIM_TTL = 3600  # 1 hour

# Chart renders at ~600px wide; rendering 5,700 points would alias hundreds
# into the same pixel column. Sample evenly, always include the last row so
# the headline current_value stays accurate. Wall St profiles before this
# shipped 1.5 MB responses; after, ~25 KB.
_TIMELINE_MAX_POINTS = 300


@router.get("/forecaster/{forecaster_id}/simulator")
@limiter.limit("30/minute")
def get_portfolio_simulator(
    request: Request,
    forecaster_id: int,
    include_trades: bool = False,
    db: Session = Depends(get_db),
):
    cached = _sim_cache.get(forecaster_id)
    if cached and (_time.time() - cached[1]) < _SIM_TTL:
        full = cached[0]
        # Option 1 cache: store the complete computed result keyed only by
        # forecaster_id; per-request strip the trades list when the caller
        # didn't ask for it. Avoids double-caching when both flag values
        # are requested in the same TTL window.
        return {**full, "trades": full.get("trades") if include_trades else None}

    f = db.query(Forecaster).filter(Forecaster.id == forecaster_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Forecaster not found")

    # Get all scored predictions ordered by when P&L actually lands.
    # Accumulating in eval_date order (instead of prediction_date) keeps
    # the cumulative `portfolio` value monotone-in-time relative to the
    # X-axis the frontend renders, which uses each row's emitted `date`
    # = evaluation_date. Tiebreak on prediction_date so same-day evals
    # are deterministic across runs.
    # A portfolio follows long/short positions. A neutral "stays flat" call is
    # not an investable position (its raw underlying move is not a tradeable
    # P&L), so the simulator scopes to DIRECTIONAL (bullish/bearish) scored
    # calls. Ordered by when P&L lands (evaluation_date) so the cumulative curve
    # is monotone vs the X-axis the frontend renders.
    rows = db.execute(sql_text(f"""
        SELECT id, ticker, direction, prediction_date, evaluation_date,
               entry_price, target_price, outcome, window_days
        FROM predictions
        WHERE forecaster_id = :fid
          AND outcome IN ('correct', 'incorrect', 'hit', 'near', 'miss')
          AND direction IN ('bullish', 'bearish')
          AND actual_return IS NOT NULL
          AND prediction_date IS NOT NULL
          AND {_YT_VIS_BARE}{_HEDGED_NA}
        ORDER BY COALESCE(evaluation_date, prediction_date) ASC, prediction_date ASC
    """), {"fid": forecaster_id}).fetchall()

    # TRUE per-call returns from the SAME source the prediction list + Avg Return
    # use (services.return_display) — so the simulator never shows a different
    # number for the same call (no separate +200 cap). The -100% floor for longs
    # is kept by that helper. Unverifiable calls (price_bars can't confirm the
    # entry) return None and are dropped, matching the list.
    from services.return_display import verified_true_returns_batch
    _items = []
    for r in rows:
        _pd, _ed, _wd = r[3], r[4], (r[8] or 90)
        if not _ed and _pd:
            _ed = _pd + datetime.timedelta(days=_wd)
        _items.append((r[0], r[1], r[2], r[5], _pd, _ed, _wd))
    true_ret = verified_true_returns_batch(db, _items) if _items else {}
    calls = [r for r in rows if true_ret.get(r[0]) is not None]

    if len(calls) < 5:
        result = {"forecaster_id": forecaster_id, "forecaster_name": f.name,
                  "insufficient_data": True, "total_predictions": len(calls)}
        _sim_cache[forecaster_id] = (result, _time.time())
        return result

    # Honest equal-weight model (bankroll-independent): the starting capital is
    # spread EQUALLY across the N calls (slice = starting / N) — no fixed $/call,
    # no leverage. So total_return_pct = Σrᵢ / N (the equal-weighted average
    # per-call return) and final = starting × (1 + avg). A -100% call is just
    # 1/N of the book and can't dominate. Switching the Starting button changes
    # only the dollar axis, never the percentage.
    starting = 10000
    N = len(calls)
    slice_amt = starting / N
    portfolio = starting
    timeline = []
    trades = []
    best_call = None
    worst_call = None
    first_date = None
    last_date = None

    for r in calls:
        rid, ticker, direction, pred_date, eval_date, entry, target, outcome, window = r
        ret_pct = true_ret[rid]  # TRUE return — same value the prediction list shows
        pnl = slice_amt * (ret_pct / 100)
        portfolio += pnl

        # One date basis for BOTH the curve and the time_period label:
        # evaluation_date (when P&L lands), falling back to prediction_date.
        basis = eval_date or pred_date
        date_str = basis.strftime("%Y-%m-%d") if basis else None
        if date_str:
            if not first_date:
                first_date = date_str
            last_date = date_str

        trade = {
            "date": date_str,
            "pred_date": pred_date.strftime("%Y-%m-%d") if pred_date else None,
            "ticker": ticker,
            "direction": direction,
            "entry": float(entry) if entry else None,
            "target": float(target) if target else None,
            "return_pct": round(ret_pct, 1),
            "pnl": round(pnl, 2),
            "portfolio_value": round(portfolio, 2),
            "outcome": outcome,
            "window_days": window,
        }
        trades.append(trade)
        timeline.append({
            "date": date_str,
            "value": round(portfolio, 2),
            "prediction": f"{ticker} {'+' if ret_pct >= 0 else ''}{ret_pct:.1f}%",
        })

        if best_call is None or ret_pct > best_call["return_pct"]:
            best_call = {"ticker": ticker, "return_pct": round(ret_pct, 1), "date": date_str}
        if worst_call is None or ret_pct < worst_call["return_pct"]:
            worst_call = {"ticker": ticker, "return_pct": round(ret_pct, 1), "date": date_str}

    total_return = round((portfolio - starting) / starting * 100, 1)

    # Downsample the timeline AFTER headline numbers are already computed
    # from the full set. current_value / total_return_pct / best_call /
    # worst_call all use the full row scan above. Only the wire payload
    # gets the sampled version. Always include the last point so the
    # chart endpoint matches the headline current_value exactly.
    if len(timeline) > _TIMELINE_MAX_POINTS:
        step = max(1, len(timeline) // _TIMELINE_MAX_POINTS)
        sampled = timeline[::step]
        if sampled[-1] is not timeline[-1]:
            sampled.append(timeline[-1])
        timeline_out = sampled
    else:
        timeline_out = timeline

    # Build time period string
    period_str = None
    if first_date and last_date:
        from datetime import datetime as _dt
        try:
            fd = _dt.strptime(first_date, "%Y-%m-%d")
            ld = _dt.strptime(last_date, "%Y-%m-%d")
            period_str = f"{fd.strftime('%b %Y')} — {ld.strftime('%b %Y')}"
        except Exception:
            pass

    # Alpha vs S&P (use forecaster's stored alpha if available)
    alpha = round(float(f.alpha or 0), 1) if f.alpha else 0

    result = {
        "forecaster_id": forecaster_id,
        "forecaster_name": f.name,
        "insufficient_data": False,
        "starting_capital": starting,
        "per_call": round(slice_amt, 2),  # equal-weight allocation = starting / N
        "current_value": round(portfolio, 2),
        "total_return_pct": total_return,
        "total_predictions": len(trades),
        "time_period": period_str,
        "alpha": alpha,
        "best_call": best_call,
        "worst_call": worst_call,
        "portfolio_over_time": timeline_out,
        "trades": trades,
    }

    _sim_cache[forecaster_id] = (result, _time.time())
    return {**result, "trades": result["trades"] if include_trades else None}


# ── Simple track record (the expert page's one number + the chart) ─────────
#
# Same definition as the alpha-ranked leaderboard so the number on the list
# and the number on the profile always match: average 13-week return above
# the S&P 500 over BULLISH calls whose window closed in the last 2 years,
# minimum ALPHA_MIN_CALLS calls to count as ranked. The chart uses every
# bullish call ever priced: "$100 on each pick" vs "$100 in the S&P 500 at
# the same time", added up in date order.
_track_cache: dict = {}
_TRACK_CACHE_TTL = 600
_TRACK_MAX_POINTS = 120


def _always_up_baseline(db, forecaster_id, where_clauses, params) -> dict:
    """Was the expert right more often than someone who always says "up"?

    Over the expert's up AND down calls whose 13-week window closed in the
    last 2 years: an up call is right if the stock rose, a down call if it
    fell. The baseline is the share of those same stocks that rose, i.e.
    what "always up" would have scored on the exact same picks and dates.
    Shown only from ALPHA_MIN_CALLS calls (same floor as the headline).
    """
    from services.alpha_rank import ALPHA_TABLE, ALPHA_MIN_CALLS, ALPHA_WINDOW_DAYS
    empty = {"direction_calls": 0, "direction_right_pct": None, "always_up_pct": None}
    where = " AND ".join(list(where_clauses) + [
        "p.forecaster_id = :fid", "p.direction IN ('bullish','bearish')",
        "a.window_close <= CURRENT_DATE",
        f"a.window_close > CURRENT_DATE - {int(ALPHA_WINDOW_DAYS)}",
    ])
    try:
        r = db.execute(sql_text(f"""
            SELECT COUNT(*),
                   SUM(CASE WHEN (p.direction = 'bullish' AND a.stock_return > 0)
                              OR (p.direction = 'bearish' AND a.stock_return < 0) THEN 1 ELSE 0 END),
                   SUM(CASE WHEN a.stock_return > 0 THEN 1 ELSE 0 END)
            FROM {ALPHA_TABLE} a
            JOIN predictions p ON p.id = a.prediction_id
            WHERE {where}
        """), {**params, "fid": forecaster_id}).fetchone()
    except Exception as e:
        print(f"[TrackRecord] baseline unavailable for {forecaster_id}: {e}")
        try: db.rollback()
        except Exception: pass
        return empty
    n = int(r[0] or 0) if r else 0
    if n < ALPHA_MIN_CALLS:
        return {**empty, "direction_calls": n}
    return {
        "direction_calls": n,
        "direction_right_pct": round(100.0 * int(r[1] or 0) / n, 1),
        "always_up_pct": round(100.0 * int(r[2] or 0) / n, 1),
    }


@router.get("/forecaster/{forecaster_id}/track-record")
@limiter.limit("30/minute")
def get_track_record(request: Request, forecaster_id: int, db: Session = Depends(get_db)):
    from services.alpha_rank import ALPHA_TABLE, ALPHA_MIN_CALLS, ALPHA_WINDOW_DAYS
    from routers.leaderboard import _leaderboard_filter_clauses

    cached = _track_cache.get(forecaster_id)
    if cached and (_time.time() - cached[1]) < _TRACK_CACHE_TTL:
        return cached[0]

    empty = {
        "forecaster_id": forecaster_id, "available": False,
        "min_calls": ALPHA_MIN_CALLS, "recent_calls": 0, "ranked": False,
        "beat_market_pct": None, "stock_return_pct": None, "sp500_return_pct": None,
        "total_picks": 0, "series": [],
    }
    built = _leaderboard_filter_clauses(db, scored_only=False)
    if built is None:
        return empty
    where_clauses, params, _ = built
    where = " AND ".join(where_clauses + ["p.forecaster_id = :fid", "p.direction = 'bullish'",
                                          "a.window_close <= CURRENT_DATE"])
    try:
        rows = db.execute(sql_text(f"""
            SELECT a.window_close, a.alpha_13w, a.stock_return, a.spy_return,
                   a.window_close > CURRENT_DATE - {int(ALPHA_WINDOW_DAYS)} AS recent
            FROM {ALPHA_TABLE} a
            JOIN predictions p ON p.id = a.prediction_id
            WHERE {where}
            ORDER BY a.window_close ASC, a.prediction_id ASC
        """), {**params, "fid": forecaster_id}).fetchall()
    except Exception as e:
        print(f"[TrackRecord] unavailable for {forecaster_id}: {e}")
        try: db.rollback()
        except Exception: pass
        return empty

    baseline = _always_up_baseline(db, forecaster_id, where_clauses, params)

    recent = [float(r[1]) for r in rows if r[4]]
    recent_stock = [float(r[2]) for r in rows if r[4]]
    recent_spy = [float(r[3]) for r in rows if r[4]]
    n_recent = len(recent)
    ranked = n_recent >= ALPHA_MIN_CALLS
    expert = market = 0.0
    series = []
    for r in rows:
        expert += float(r[2])   # $ gained on a $100 pick (return is in percent)
        market += float(r[3])   # $ gained on $100 in the S&P over the same days
        series.append({"date": r[0].isoformat(), "expert": round(expert, 2), "market": round(market, 2)})
    if len(series) > _TRACK_MAX_POINTS:
        step = -(-len(series) // _TRACK_MAX_POINTS)   # ceil, so at most MAX points
        last = series[-1]
        series = series[::step]
        if series[-1] is not last:
            series.append(last)

    result = {
        "forecaster_id": forecaster_id,
        "available": True,
        "min_calls": ALPHA_MIN_CALLS,
        "recent_calls": n_recent,
        "ranked": ranked,
        # Shown only when ranked; a small sample is not a track record.
        "beat_market_pct": round(sum(recent) / n_recent, 2) if ranked else None,
        # The plain numbers behind beat_market_pct (same calls): how much their
        # stocks moved in 13 weeks, and the S&P 500 over the same days.
        "stock_return_pct": round(sum(recent_stock) / n_recent, 2) if ranked else None,
        "sp500_return_pct": round(sum(recent_spy) / n_recent, 2) if ranked else None,
        "total_picks": len(rows),
        "profit_expert": round(expert, 2),
        "profit_market": round(market, 2),
        "series": series,
        **baseline,
    }
    _track_cache[forecaster_id] = (result, _time.time())
    return result
