"""Simple-mode views (2026-12): home "top picks" and the plain stock verdict.

The simple site answers one question per screen. Home: "which stocks do the
best experts agree on right now?". Stock page: "what do the best experts say
about this stock?".

"Best experts" = the alpha leaderboard (services/alpha_rank.py), keeping only
experts whose picks beat the S&P 500 on average (alpha > 0). Reusing the
leaderboard keeps one definition of "good" across the whole site.

Only OPEN calls (outcome = 'pending') made in the last OPEN_CALL_DAYS count,
with the leaderboard's visibility rules (hidden legacy YouTube rows and hedged
calls are excluded). Each expert counts once per stock: their latest call.
"""
import re
import time as _time

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from database import get_db
from rate_limit import limiter
from routers._prediction_filters import hedged_filter_sql
from services.prediction_visibility import yt_visible_filter
from services.ticker_display import resolve_ticker_display_sector

router = APIRouter()

OPEN_CALL_DAYS = 180
# A stock is a "top pick" only when at least this many best experts agree.
MIN_AGREEING_EXPERTS = 2
# A verdict needs this share of the best experts on one side; else "split".
VERDICT_SHARE = 2 / 3
TOP_PICKS_LIMIT = 10
_CACHE_TTL = 600

_cache: dict = {}

_VISIBLE = (
    yt_visible_filter("p")
    + hedged_filter_sql("p")
)


def _cached(key, build):
    hit = _cache.get(key)
    if hit and (_time.time() - hit[1]) < _CACHE_TTL:
        return hit[0]
    value = build()
    if isinstance(value, dict) and value.get("available") is False:
        # No ranking to build on (it failed or is being rebuilt): answer this
        # once without keeping it, and serve the last good answer if there is
        # one, so "the top experts say nothing" is never repeated for 10
        # minutes after a passing database error.
        return hit[0] if hit else value
    _cache[key] = (value, _time.time())
    return value


# Fewest up calls with a 13-week result before someone counts as a "best
# expert": the same 30 as the site's Best board (PR 93). Without it a firm
# could qualify on 16 up calls (live 2026-12-15: Bank of America, +15.5% on
# 16, career -0.7% on 1,308) and fill most of the "calling now" lists.
BEST_MIN_CALLS = 30
# A "top-ranked" forecaster must also be right at least half the time
# (decided 2026-12-15): beating the S&P 500 while 44% right read as a
# contradiction next to the accuracy the same answer shows.
BEST_MIN_ACCURACY = 50.0
# ... and have at least this many checked (Right / Close / Wrong) calls
# (decided 2026-12-16, "strong record"). The 30 up calls above are counted
# on 13-week returns; the accuracy shown next to them rests on a different
# count that can be tiny (live: Motley Fool 98 up calls, 15 checked), and
# the plug-in then had to warn "small sample" on a top-ranked name. With
# both counts at 30 every name shown passes one bar and needs no warning.
BEST_MIN_CHECKED = 30


def best_experts(db: Session) -> dict:
    """{forecaster_id: board row} for ranked experts who beat the market on
    at least BEST_MIN_CALLS up calls, are right at least BEST_MIN_ACCURACY
    percent of the time on at least BEST_MIN_CHECKED checked calls (rows
    without an accuracy or a checked count stay)."""
    from routers.leaderboard import _alpha_leaderboard_cached

    from services.whole_record import whole_records

    rows = _alpha_leaderboard_cached(db, limit=100, min_predictions=BEST_MIN_CALLS) or []
    # The verdict on the whole record (services/whole_record), the same one
    # every plug-in card and board uses; the board's own counts only when
    # those records could not be built.
    records = whole_records(db)
    return {
        r["id"]: r for r in rows
        if (r.get("alpha") or 0) > 0
        and (r.get("alpha_calls") is None or (r.get("alpha_calls") or 0) >= BEST_MIN_CALLS)
        and (
            (records.get(r["id"]) or {}).get("record") == "proven" if records else
            (r.get("accuracy_rate") is None or float(r.get("accuracy_rate") or 0) >= BEST_MIN_ACCURACY)
            and (_checked(r) is None or _checked(r) >= BEST_MIN_CHECKED)
        )
    }


def _checked(row: dict):
    """The checked-call count behind a board row's accuracy, or None."""
    v = row.get("evaluated_predictions", row.get("scored_count"))
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _latest_open_calls(db: Session, fids: list, ticker: str | None = None) -> list:
    """Latest open bullish/bearish call per (expert, ticker):
    (forecaster_id, ticker, direction, target_price, prediction_date, id)."""
    if not fids:
        return []
    ticker_sql = "AND p.ticker = :ticker" if ticker else ""
    params = {"fids": fids, "days": OPEN_CALL_DAYS}
    if ticker:
        params["ticker"] = ticker
    try:
        return db.execute(sql_text(f"""
            SELECT DISTINCT ON (p.forecaster_id, p.ticker)
                   p.forecaster_id, p.ticker, p.direction, p.target_price,
                   p.prediction_date, p.id
            FROM predictions p
            WHERE p.forecaster_id = ANY(:fids)
              AND p.outcome = 'pending'
              AND p.direction IN ('bullish', 'bearish')
              AND p.prediction_date >= NOW() - make_interval(days => :days)
              AND {_VISIBLE}
              {ticker_sql}
            ORDER BY p.forecaster_id, p.ticker, p.prediction_date DESC
        """), params).fetchall()
    except Exception as e:
        print(f"[SimpleViews] open calls query failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return []


def _company_names(db: Session, tickers: list) -> dict:
    if not tickers:
        return {}
    try:
        rows = db.execute(sql_text(
            "SELECT ticker, company_name FROM ticker_sectors WHERE ticker = ANY(:t)"
        ), {"t": tickers}).fetchall()
        return {r[0]: r[1] for r in rows if r[1]}
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return {}


def _expert_brief(row: dict) -> dict:
    return {
        "id": row["id"], "name": row.get("name"), "slug": row.get("slug"),
        "firm": row.get("firm"), "profile_image_url": row.get("profile_image_url"),
        "alpha": row.get("alpha"),
        # Plain 13-week moves behind alpha: their stocks, and the S&P 500.
        "avg_stock_return_13w": row.get("avg_stock_return_13w"),
        "avg_sp500_return_13w": row.get("avg_sp500_return_13w"),
    }


def _verdict(up: int, down: int) -> str | None:
    total = up + down
    if total == 0:
        return None
    if up / total >= VERDICT_SHARE:
        return "up"
    if down / total >= VERDICT_SHARE:
        return "down"
    return "split"


def _avg(values):
    vals = [float(v) for v in values if v is not None and float(v) > 0]
    return round(sum(vals) / len(vals), 2) if vals else None


def build_top_picks(db: Session) -> dict:
    experts = best_experts(db)
    calls = _latest_open_calls(db, list(experts))
    by_ticker: dict = {}
    for fid, ticker, direction, target, _date, *_ in calls:
        t = by_ticker.setdefault(ticker, {"bullish": [], "bearish": []})
        t[direction].append((fid, target))

    picks = []
    for ticker, sides in by_ticker.items():
        up, down = len(sides["bullish"]), len(sides["bearish"])
        verdict = _verdict(up, down)
        if verdict not in ("up", "down"):
            continue
        agree = sides["bullish"] if verdict == "up" else sides["bearish"]
        if len(agree) < MIN_AGREEING_EXPERTS:
            continue
        agree_experts = sorted((experts[fid] for fid, _ in agree),
                               key=lambda r: -(r.get("alpha") or 0))
        picks.append({
            "ticker": ticker,
            "verdict": verdict,
            "agree": len(agree),
            "total": up + down,
            "avg_target": _avg(t for _, t in agree),
            "experts": [_expert_brief(r) for r in agree_experts[:3]],
            "_score": (len(agree), sum(r.get("alpha") or 0 for r in agree_experts)),
        })
    picks.sort(key=lambda p: (-p["_score"][0], -p["_score"][1], p["ticker"]))
    picks = picks[:TOP_PICKS_LIMIT]
    names = _company_names(db, [p["ticker"] for p in picks])
    for p in picks:
        p.pop("_score")
        p["company_name"] = names.get(p["ticker"])
    return {
        "available": bool(experts),
        "open_call_days": OPEN_CALL_DAYS,
        "best_expert_count": len(experts),
        "picks": picks,
    }


def build_ticker_verdict(db: Session, ticker: str) -> dict:
    ticker = (ticker or "").upper().strip()
    experts = best_experts(db)
    calls = _latest_open_calls(db, list(experts), ticker=ticker)
    up = sum(1 for c in calls if c[2] == "bullish")
    down = sum(1 for c in calls if c[2] == "bearish")
    verdict = _verdict(up, down)
    majority = "bullish" if verdict == "up" else "bearish" if verdict == "down" else None
    rows = []
    for fid, _t, direction, target, date, *rest in calls:
        rows.append({
            "id": rest[0] if rest else None,
            "expert": _expert_brief(experts[fid]),
            "direction": "up" if direction == "bullish" else "down",
            "target_price": float(target) if target else None,
            "date": date.isoformat() if date else None,
        })
    rows.sort(key=lambda r: -(r["expert"]["alpha"] or 0))
    return {
        "ticker": ticker,
        "company_name": _company_names(db, [ticker]).get(ticker),
        "available": bool(experts),
        "open_call_days": OPEN_CALL_DAYS,
        "verdict": verdict,
        "up": up,
        "down": down,
        "avg_target": _avg(c[3] for c in calls if c[2] == majority) if majority else None,
        "calls": rows,
        "everyone": _everyone(_everyone_counts(db, [ticker]).get(ticker)),
    }


def _everyone_counts(db: Session, tickers: list | None = None) -> dict:
    """{ticker: (up, down)} over ALL tracked people (not only the best).

    Same open-call rules as the best-experts view: latest open call per person
    per stock in the last OPEN_CALL_DAYS, visibility filters applied. Shown as
    a small contrast line ("Everyone: 78% say up").
    """
    ticker_sql = "AND p.ticker = ANY(:tickers)" if tickers else ""
    params = {"days": OPEN_CALL_DAYS}
    if tickers:
        params["tickers"] = tickers
    try:
        rows = db.execute(sql_text(f"""
            SELECT ticker,
                   COUNT(*) FILTER (WHERE direction = 'bullish') AS up,
                   COUNT(*) FILTER (WHERE direction = 'bearish') AS down
            FROM (
                SELECT DISTINCT ON (p.forecaster_id, p.ticker)
                       p.ticker, p.direction
                FROM predictions p
                WHERE p.outcome = 'pending'
                  AND p.direction IN ('bullish', 'bearish')
                  AND p.prediction_date >= NOW() - make_interval(days => :days)
                  AND {_VISIBLE}
                  {ticker_sql}
                ORDER BY p.forecaster_id, p.ticker, p.prediction_date DESC
            ) latest
            GROUP BY ticker
        """), params).fetchall()
        return {r[0]: (int(r[1] or 0), int(r[2] or 0)) for r in rows}
    except Exception as e:
        print(f"[SimpleViews] everyone counts failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return {}


def _everyone(counts: tuple | None) -> dict | None:
    if not counts or (counts[0] + counts[1]) == 0:
        return None
    up, down = counts
    return {"up": up, "down": down, "total": up + down,
            "up_pct": round(100 * up / (up + down))}


def build_stocks(db: Session) -> dict:
    """Every stock with at least MIN_AGREEING_EXPERTS best-expert open calls."""
    experts = best_experts(db)
    calls = _latest_open_calls(db, list(experts))
    by_ticker: dict = {}
    for fid, ticker, direction, target, _date, *_ in calls:
        t = by_ticker.setdefault(ticker, {"bullish": [], "bearish": []})
        t[direction].append((fid, target))

    stocks = []
    for ticker, sides in by_ticker.items():
        up, down = len(sides["bullish"]), len(sides["bearish"])
        if up + down < MIN_AGREEING_EXPERTS:
            continue
        verdict = _verdict(up, down)
        majority = sides["bullish"] if verdict == "up" else sides["bearish"] if verdict == "down" else []
        stocks.append({
            "ticker": ticker,
            "verdict": verdict,
            "up": up,
            "down": down,
            "total": up + down,
            "avg_target": _avg(t for _, t in majority) if majority else None,
        })
    tickers = [s["ticker"] for s in stocks]
    names = _company_names(db, tickers)
    everyone = _everyone_counts(db, tickers) if tickers else {}
    for s in stocks:
        s["company_name"] = names.get(s["ticker"])
        s["everyone"] = _everyone(everyone.get(s["ticker"]))
    # Most-covered first, then the clearest majority.
    stocks.sort(key=lambda s: (-s["total"], -max(s["up"], s["down"]) / s["total"], s["ticker"]))
    return {
        "available": bool(experts),
        "open_call_days": OPEN_CALL_DAYS,
        "best_expert_count": len(experts),
        "counts": {v: sum(1 for s in stocks if s["verdict"] == v) for v in ("up", "down", "split")},
        "stocks": stocks,
    }


def _ticker_info(db: Session, tickers: list) -> dict:
    """{ticker: (company_name, sector)} from ticker_sectors."""
    if not tickers:
        return {}
    try:
        rows = db.execute(sql_text(
            "SELECT ticker, company_name, sector FROM ticker_sectors WHERE ticker = ANY(:t)"
        ), {"t": tickers}).fetchall()
        return {r[0]: (r[1], r[2]) for r in rows}
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return {}


def _expert_record(row: dict) -> dict:
    """A best expert with the board's own numbers (for the AI plug-in, which
    must give accuracy and the market comparison side by side)."""
    def _int(v):
        try:
            return int(v) if v is not None else None
        except (TypeError, ValueError):
            return None
    return {
        "id": row["id"], "name": row.get("name"), "slug": row.get("slug"),
        "firm": row.get("firm"), "platform": row.get("platform"),
        "rank": _int(row.get("rank")),
        "alpha": row.get("alpha"), "alpha_calls": _int(row.get("alpha_calls")),
        "avg_stock_return_13w": row.get("avg_stock_return_13w"),
        "avg_sp500_return_13w": row.get("avg_sp500_return_13w"),
        "accuracy_rate": row.get("accuracy_rate"),
        "scored_count": _int(row.get("evaluated_predictions", row.get("scored_count"))),
        "hits": _int(row.get("hits")), "nears": _int(row.get("nears")),
        "misses": _int(row.get("misses")),
    }


def _newest_call_date(db: Session, fids: list):
    """The newest visible up/down call date of any of these experts, open or
    not, so an empty "now" list can say how old their newest call is."""
    if not fids:
        return None
    try:
        return db.execute(sql_text(f"""
            SELECT MAX(p.prediction_date) FROM predictions p
            WHERE p.forecaster_id = ANY(:fids)
              AND p.direction IN ('bullish', 'bearish')
              AND {_VISIBLE}
        """), {"fids": fids}).scalar()
    except Exception as e:
        print(f"[SimpleViews] newest call query failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return None


def build_best_experts_now(db: Session) -> dict:
    """Every stock at least one best expert has an open call on, with who.

    The same experts and open calls as the home's top picks (one definition of
    "best" and of "open"), but nothing is cut: no 2-expert minimum, no top 10,
    down and split stocks included, each stock with its sector. The plug-in
    filters by sector / direction / source and words the answer itself.
    """
    experts = best_experts(db)
    calls = _latest_open_calls(db, list(experts))
    by_ticker: dict = {}
    for fid, ticker, direction, _target, date, *rest in calls:
        if fid not in experts:
            continue
        s = by_ticker.setdefault(ticker, {"up": 0, "down": 0, "calls": []})
        s["up" if direction == "bullish" else "down"] += 1
        s["calls"].append({
            "id": rest[0] if rest else None,
            "expert_id": fid,
            "direction": "up" if direction == "bullish" else "down",
            "date": date.isoformat() if date else None,
        })
    tickers = sorted(by_ticker)
    info = _ticker_info(db, tickers)
    everyone = _everyone_counts(db, tickers) if tickers else {}
    stocks = []
    for t in tickers:
        s = by_ticker[t]
        s["calls"].sort(key=lambda c: -(experts[c["expert_id"]].get("alpha") or 0))
        name, raw_sector = info.get(t, (None, None))
        sector = resolve_ticker_display_sector(t, raw_sector)
        stocks.append({
            "ticker": t, "company_name": name, "sector": sector,
            "up": s["up"], "down": s["down"], "verdict": _verdict(s["up"], s["down"]),
            "calls": s["calls"], "everyone": _everyone(everyone.get(t)),
        })
    stocks.sort(key=lambda s: (-(s["up"] + s["down"]), s["ticker"]))
    newest = _newest_call_date(db, list(experts)) if not stocks else None
    return {
        "available": bool(experts),
        "open_call_days": OPEN_CALL_DAYS,
        # Only when no stock is listed: the newest call of any best expert.
        "newest_call_date": newest.date().isoformat() if hasattr(newest, "date") else None,
        "best_expert_count": len(experts),
        "experts": [_expert_record(r) for r in experts.values()],
        "stocks": stocks,
    }


@router.get("/simple/best-experts-now")
@limiter.limit("60/minute")
def get_best_experts_now(request: Request, db: Session = Depends(get_db)):
    return _cached("best-experts-now", lambda: build_best_experts_now(db))


@router.get("/simple/top-picks")
@limiter.limit("60/minute")
def get_top_picks(request: Request, db: Session = Depends(get_db)):
    return _cached("top-picks", lambda: build_top_picks(db))


@router.get("/simple/ticker/{ticker}")
@limiter.limit("60/minute")
def get_ticker_verdict(request: Request, ticker: str, db: Session = Depends(get_db)):
    key = f"ticker|{(ticker or '').upper().strip()}"
    return _cached(key, lambda: build_ticker_verdict(db, ticker))


@router.get("/simple/stocks")
@limiter.limit("60/minute")
def get_stocks(request: Request, verdict: str | None = Query(None, pattern="^(up|down|split)$"),
               db: Session = Depends(get_db)):
    data = _cached("stocks", lambda: build_stocks(db))
    if not verdict:
        return data
    return {**data, "stocks": [s for s in data["stocks"] if s["verdict"] == verdict]}


# ── Paste a video link ──────────────────────────────────────────────────────
# "Is the person in this video worth listening to?" Looks the video up in
# what we already track. Lookup only: it never fetches or analyses a new
# video, so it costs nothing to run.

_YT_ID = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)


def youtube_id(url: str | None) -> str | None:
    if not url:
        return None
    url = url.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    m = _YT_ID.search(url)
    return m.group(1) if m else None


def build_video_check(db: Session, url: str) -> dict:
    vid = youtube_id(url)
    if not vid:
        return {"status": "bad_link"}
    try:
        video = db.execute(sql_text(
            "SELECT id, forecaster_id, title, published_at FROM videos WHERE youtube_id = :v LIMIT 1"
        ), {"v": vid}).fetchone()
        calls = db.execute(sql_text(f"""
            SELECT p.id, p.forecaster_id, p.ticker, p.direction, p.target_price,
                   p.prediction_date, p.outcome
            FROM predictions p
            WHERE (p.transcript_video_id = :v
                   OR p.video_id = (SELECT id FROM videos WHERE youtube_id = :v LIMIT 1))
              AND p.direction IN ('bullish', 'bearish')
              AND {_VISIBLE}
            ORDER BY p.prediction_date DESC, p.id
            LIMIT 50
        """), {"v": vid}).fetchall()
    except Exception as e:
        print(f"[SimpleViews] video check failed: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return {"status": "error", "video_id": vid}

    fid = (video[1] if video else None) or (calls[0][1] if calls else None)
    if fid is None:
        return {"status": "not_tracked", "video_id": vid}
    f = db.execute(sql_text(
        "SELECT id, name, firm, profile_image_url FROM forecasters WHERE id = :f"
    ), {"f": fid}).fetchone()
    name = (f[1] if f else "") or ""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower().strip()).strip("-") or None
    seen = set()
    out_calls = []
    for c in calls:
        key = (c[2], c[3])
        if key in seen:          # one row per stock + direction in a video
            continue
        seen.add(key)
        out_calls.append({
            "id": c[0], "ticker": c[2],
            "direction": "up" if c[3] == "bullish" else "down",
            "target_price": float(c[4]) if c[4] else None,
            "date": c[5].isoformat() if c[5] else None,
            "outcome": c[6],
        })
    return {
        "status": "found",
        "video_id": vid,
        "title": video[2] if video else None,
        "published_at": video[3].isoformat() if video and video[3] else None,
        "expert": {"id": fid, "name": name, "slug": slug,
                   "firm": f[2] if f else None,
                   "profile_image_url": f[3] if f else None},
        "calls": out_calls,
    }


@router.get("/simple/video-check")
@limiter.limit("30/minute")
def get_video_check(request: Request, url: str = Query(..., max_length=500),
                    db: Session = Depends(get_db)):
    vid = youtube_id(url)
    if not vid:
        return {"status": "bad_link"}
    result = _cached(f"video|{vid}", lambda: build_video_check(db, vid))
    # A video we don't have goes on the list of requested videos (its public
    # id only, nothing about who asked); one we have is taken off it.
    from services import video_requests
    status = result.get("status") if isinstance(result, dict) else None
    if status == "not_tracked":
        if video_requests.record(db, vid):
            result = {**result, "requested": True}
    elif status == "found":
        video_requests.forget(db, vid)
    return result
