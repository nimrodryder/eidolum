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

Since 2026-12-25 it also builds the plug-in's boards with two filters (a
source with a sector, a timeframe, a direction or a year; a sector with a
timeframe or a year), a source with a sector and a timeframe, and every board
someone asked for since the API started, so a board asked once does not go
cold again until the next deploy.

Progress of the current round is kept in memory (status(), served counts-only
at /api/health/board-warmup) so a live check run right after a deploy can wait
for the first round instead of reporting a cold board as a fault.

Turn off with BOARD_WARMUP=off.
"""
from __future__ import annotations

import datetime
import logging
import os
import threading
import time
from collections import OrderedDict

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
SOURCES = ("wallst", "youtube", "x")
TIMEFRAMES = ("short", "medium", "long")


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
        out += [dict(base, source=s) for s in SOURCES]
        out += [dict(base, timeframe=t) for t in TIMEFRAMES]
        out.append(dict(base, direction="bearish"))
        if "sort" in ranking:  # "most accurate Wall St analysts in <sector>"
            out += [dict(base, source="wallst", sector=s) for s in SECTORS]
        else:  # "who is best at calling drops in <sector>"
            out += [dict(base, sector=s, direction="bearish") for s in SECTORS]
    out += two_filter_boards(years)
    out += three_filter_boards()
    unique: dict[tuple, dict] = {}
    for b in out:  # the same board twice is built once, at its first place
        unique.setdefault(tuple(sorted(b.items())), b)
    return list(unique.values())


def two_filter_boards(years: list[dict]) -> list[dict]:
    """Plug-in boards with two filters, after every single-filter board.

    Live 2026-12-25 a cold "YouTube + tech" and "Wall St + tech + short" board
    took 7.6-7.8 s (6 s wait, 503, the plug-in's retry), "Healthcare + short"
    5.2 s and "X + tech" 3.3 s, and none of them was in this list. A source with
    a sector, a timeframe, a direction or a year, and a sector with a timeframe
    or a year, on both rankings."""
    out: list[dict] = []
    for ranking in (dict(min_predictions=PLUGIN_MIN_UP_CALLS), dict(sort="accuracy")):
        base = dict(limit=PLUGIN_ROWS, **ranking)
        for src in SOURCES:
            out += [dict(base, source=src, sector=s) for s in SECTORS]
            out += [dict(base, source=src, timeframe=t) for t in TIMEFRAMES]
            out.append(dict(base, source=src, direction="bearish"))
            out += [dict(base, source=src, date_from=y["date_from"], date_to=y["date_to"])
                    for y in years]
        # "who called the drops best last year" (live sweep 2026-12-25: 7.6 s, 503 first)
        out += [dict(base, direction="bearish", date_from=y["date_from"], date_to=y["date_to"])
                for y in years]
        for s in SECTORS:
            out += [dict(base, sector=s, timeframe=t) for t in TIMEFRAMES]
            out += [dict(base, sector=s, date_from=y["date_from"], date_to=y["date_to"])
                    for y in years]
    return out


def three_filter_boards() -> list[dict]:
    """A source with a sector and a timeframe, on both rankings, after every
    board with fewer filters. Live 2026-12-25, right after the two-filter
    boards went in, a cold "Wall St + tech + short" took 12.2 s through the
    plug-in's retry (503 first) and "X + tech + short" 9.5 s."""
    out: list[dict] = []
    for ranking in (dict(min_predictions=PLUGIN_MIN_UP_CALLS), dict(sort="accuracy")):
        base = dict(limit=PLUGIN_ROWS, **ranking)
        for src in SOURCES:
            for s in SECTORS:
                out += [dict(base, source=src, sector=s, timeframe=t) for t in TIMEFRAMES]
    return out


# Boards people asked for that the list above does not hold (the last
# ASKED_MAX, newest kept). Each refresh round builds them again, so a board
# someone asked once stays quick until the next deploy instead of going cold
# after heavy_cache.STALE_S. Only the filters are kept, in this process's
# memory: nothing about who asked, and nothing is written anywhere.
ASKED_MAX = 100
_asked: "OrderedDict[tuple, dict]" = OrderedDict()
_asked_lock = threading.Lock()
_listed: set | None = None  # keys of the last warm_list, so they are not kept twice


def _board_key(b: dict) -> tuple:
    from routers.leaderboard import board_args, board_key
    return board_key(board_args(**b))


def note_asked(key: tuple, args: dict) -> None:
    """Remember a board a request asked for (see _asked). Called on every
    board request, so the boards asked most recently are the ones kept."""
    global _listed
    if _listed is None:
        try:
            _listed = {_board_key(b) for b in warm_list(datetime.date.today())}
        except Exception:
            log.exception("board warm-up list failed")
            _listed = set()
    if key in _listed:
        return
    with _asked_lock:
        _asked[key] = dict(args)
        _asked.move_to_end(key)
        while len(_asked) > ASKED_MAX:
            _asked.popitem(last=False)


def asked_boards() -> list[dict]:
    with _asked_lock:
        return [dict(a) for a in reversed(_asked.values())]  # newest first


def round_list(today: datetime.date, key=None) -> list[dict]:
    """warm_list, then the boards people asked for that it does not hold."""
    global _listed
    key = key or _board_key
    boards = warm_list(today)
    seen = {key(b) for b in boards}
    _listed = set(seen)
    for b in asked_boards():
        k = key(b)
        if k not in seen:
            seen.add(k)
            boards.append(b)
    return boards


# Counts only: which round, how far it got, whether the first round ended.
_status = {"on": False, "round": 0, "done_in_round": 0, "total": 0,
           "first_round_done": False, "last_round_seconds": None}
_status_lock = threading.Lock()


def status() -> dict:
    with _status_lock:
        return dict(_status)


def _set(**kw) -> None:
    with _status_lock:
        _status.update(kw)


def warm_once(today: datetime.date | None = None, warm=None) -> tuple[int, int]:
    """Build every board in round_list. Returns (built, asked)."""
    if warm is None:
        from routers.leaderboard import warm_board as warm
    boards = round_list(today or datetime.date.today())
    built = 0
    t0 = time.time()
    with _status_lock:
        _status.update(round=_status["round"] + 1, done_in_round=0, total=len(boards))
    for i, b in enumerate(boards, 1):
        try:
            built += bool(warm(**b))
        except Exception:
            log.exception("board warm-up failed for %s", b)
        _set(done_in_round=i)
    secs = round(time.time() - t0)
    _set(first_round_done=True, last_round_seconds=secs)
    print(f"[board-warmup] {built} of {len(boards)} boards built in {secs} s")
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
    _set(on=True)
    threading.Thread(target=_loop, daemon=True, name="board-warmup").start()
    return True
