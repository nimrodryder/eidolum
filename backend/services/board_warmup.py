"""Build the filtered leaderboards people ask for most before they ask.

A filtered board that is not in the cache takes several seconds to build. The
request waits up to heavy_cache.WAIT_S for it, then answers 503, and the
plug-in asks again: the first answer after a deploy took up to 9.9 s, close
to the plug-in's 10 s limit (live sweep 2026-12-16 14:19 UTC). So right after
the API starts, and then every REFRESH_S, this builds the boards the plug-in
and the site ask for by default, one at a time (one of the board build slots;
people keep the others). A cached board is served at once for 24 h, even
while a newer one is built (heavy_cache.STALE_S), so a refresh every 6 h
means these boards never make anyone wait.

Turn off with BOARD_WARMUP=off.
"""
from __future__ import annotations

import datetime
import logging
import os
import threading
import time

log = logging.getLogger(__name__)

START_DELAY_S = 30.0
REFRESH_S = 6 * 3600

# Same order as mcp/src/eidolum_mcp/shape.SECTORS (the names the plug-in sends).
SECTORS = (
    "Technology", "Healthcare", "Financial Services", "Energy", "Consumer Cyclical",
    "Consumer Defensive", "Industrials", "Communication Services", "Real Estate",
    "Utilities", "Basic Materials", "Crypto",
)

# What the plug-in sends (mcp server.py eidolum_leaderboard): 25 rows
# (shape.BOARD_FETCH_ROWS), min_predictions=30 on the default ranking, none on
# accuracy, direction "bearish" for down calls, year = Jan 1 to today.
PLUGIN_ROWS = 25
PLUGIN_MIN_UP_CALLS = 30


def warm_list(today: datetime.date) -> list[dict]:
    """The boards to build, most asked first.

    The site's own /leaderboard boards (100 rows) come first: they were last,
    so after a restart the first visitor to the accuracy board waited 6 s and
    got 503 while the warm-up was still on plug-in boards (live 2026-12-23,
    twice). A visitor sees these; the plug-in retries."""
    out: list[dict] = []
    # The site's /leaderboard page by default (100 rows, the 30-call bar is
    # sent on the default ranking only), with and without a sector.
    for ranking in (dict(min_predictions=30), dict(sort="accuracy")):
        out.append(dict(ranking))
    for ranking in (dict(min_predictions=30), dict(sort="accuracy")):
        out += [dict(ranking, sector=s) for s in SECTORS]
    years = [
        dict(date_from=f"{today.year}-01-01", date_to=today.isoformat()),
        dict(date_from=f"{today.year - 1}-01-01", date_to=f"{today.year - 1}-12-31"),
    ]
    for ranking in (dict(min_predictions=PLUGIN_MIN_UP_CALLS), dict(sort="accuracy")):
        base = dict(limit=PLUGIN_ROWS, **ranking)
        out.append(base)
        out += [dict(base, date_from=y["date_from"], date_to=y["date_to"]) for y in years]
        out += [dict(base, sector=s) for s in SECTORS]
        out += [dict(base, source=s) for s in ("wallst", "youtube", "x")]
        out += [dict(base, timeframe=t) for t in ("short", "medium", "long")]
        out.append(dict(base, direction="bearish"))
        if "sort" in ranking:  # "most accurate Wall St analysts in <sector>"
            out += [dict(base, source="wallst", sector=s) for s in SECTORS]
        else:  # "who is best at calling drops in <sector>"
            out += [dict(base, sector=s, direction="bearish") for s in SECTORS]
    return out


def warm_once(today: datetime.date | None = None, warm=None) -> tuple[int, int]:
    """Build every board in warm_list. Returns (built, asked)."""
    if warm is None:
        from routers.leaderboard import warm_board as warm
    boards = warm_list(today or datetime.date.today())
    built = 0
    t0 = time.time()
    for b in boards:
        try:
            built += bool(warm(**b))
        except Exception:
            log.exception("board warm-up failed for %s", b)
    print(f"[board-warmup] {built} of {len(boards)} boards built in {time.time() - t0:.0f} s")
    return built, len(boards)


def _loop():
    time.sleep(START_DELAY_S)
    while True:
        try:
            warm_once()
        except Exception:
            log.exception("board warm-up round failed")
        time.sleep(REFRESH_S)


def start() -> bool:
    """Start the warm-up thread unless BOARD_WARMUP=off."""
    if os.getenv("BOARD_WARMUP", "on").strip().lower() in ("off", "0", "false", "no"):
        log.info("board warm-up off (BOARD_WARMUP)")
        return False
    threading.Thread(target=_loop, daemon=True, name="board-warmup").start()
    return True
