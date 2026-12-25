"""Build slow read-only answers off the request, once per key.

Every API request has to answer inside the 8 s cut (RequestTimeoutMiddleware
in main.py), and user queries stop at 5 s (database.py). Some answers take
longer when the cache is empty and the database is busy: the summaries in
routers/activity_hub.py and the filtered leaderboards. So such an answer is
built on its own thread with the background pool (30 s statement limit), at
most one build per key, and

- a fresh cached value is returned at once;
- an older value (up to STALE_S) is returned at once while a new one is built
  behind it;
- with nothing cached, the request waits up to WAIT_S for the build and
  otherwise answers 503 "being built" (the build keeps going and fills the
  cache for the next request).

Before this, requests that came during a slow build each started the same
build again, and all of them ran into the 8 s cut (live 2026-12-16:
"decided soon" and filtered leaderboards answered HTTP 504 after 8 s, twice).
"""
from __future__ import annotations

import logging
import threading
import time

from fastapi import HTTPException

log = logging.getLogger(__name__)

WAIT_S = 6.0
STALE_S = 24 * 3600

_building_lock = threading.Lock()
_building: dict = {}
_errors: dict = {}
_gates: dict = {}


def _heavy(fn, gate):
    from database import BgSessionLocal
    with gate:
        bdb = BgSessionLocal()
        try:
            return fn(bdb)
        finally:
            bdb.close()


def _make_room(cache, key, max_size):
    """Drop the oldest builds until ``key`` fits. It used to empty the whole
    cache, so one board past the cap threw away every warmed board with it and
    the next people to ask each waited for a cold build (2026-12-25)."""
    if key in cache:
        return
    while cache and len(cache) >= max_size:
        try:
            oldest = min(cache, key=lambda k: cache[k][1])
            cache.pop(oldest, None)
        except (ValueError, RuntimeError):  # changed under us: try again
            continue


def _build_into(cache, key, build, max_size, done, gate):
    slot = (id(cache), key)
    try:
        value = _heavy(build, gate)
        _make_room(cache, key, max_size)
        cache[key] = (value, time.time())
    except HTTPException as e:  # e.g. 400 for a bad filter: the asker gets it
        _errors[slot] = e
    except Exception:  # the next request starts a new build
        log.exception("heavy build failed for %s", key)
    finally:
        with _building_lock:
            _building.pop(slot, None)
        done.set()


def _start(cache, key, build, max_size, parallel):
    """The build of ``key`` that is running, or a new one."""
    slot = (id(cache), key)
    with _building_lock:
        done = _building.get(slot)
        if done is None:
            _errors.pop(slot, None)
            gate = _gates.setdefault((id(cache), parallel), threading.BoundedSemaphore(parallel))
            done = threading.Event()
            _building[slot] = done
            threading.Thread(target=_build_into, args=(cache, key, build, max_size, done, gate),
                             daemon=True, name="heavy-build").start()
    return done


def build_now(cache, key, build, max_size=256, parallel=1, timeout=120.0):
    """Build ``key`` now, fresh or not (unless its build already runs), and
    wait for it up to ``timeout``. For warm-ups: one key at a time, so they
    take one build slot and leave the rest to people. True when built."""
    t0 = time.time()
    _start(cache, key, build, max_size, parallel).wait(timeout)
    _errors.pop((id(cache), key), None)
    hit = cache.get(key)
    return bool(hit) and hit[1] >= t0


def cached_heavy(cache, key, ttl, build, max_size=256, parallel=1,
                 wait_s=None, stale_s=None):
    """Value for ``key`` from ``cache`` ({key: (value, built_at)}), built with
    ``build(db)`` off the request when missing or older than ``ttl``. At most
    ``parallel`` builds for one cache run at the same time."""
    wait_s = WAIT_S if wait_s is None else wait_s
    stale_s = STALE_S if stale_s is None else stale_s
    slot = (id(cache), key)
    hit = cache.get(key)
    age = time.time() - hit[1] if hit else None
    if hit and age < ttl:
        return hit[0]
    done = _start(cache, key, build, max_size, parallel)
    if hit and age < stale_s:
        return hit[0]
    done.wait(wait_s)
    err = _errors.pop(slot, None)
    if err is not None:
        raise err
    hit = cache.get(key)
    if hit:
        return hit[0]
    raise HTTPException(
        status_code=503,
        detail="This answer is still being built. Try again in a minute.",
        headers={"Retry-After": "30"},
    )
