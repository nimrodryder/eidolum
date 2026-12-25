"""Heavy summaries (decided soon, source showdown) answer inside the 8 s cut.

services/heavy_cache.cached_heavy builds each value on its own thread, once
per key, serves an older value while a new one is built, and answers 503
"being built" instead of letting requests queue into the API's 8 s cut.
"""
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException  # noqa: E402

from services import heavy_cache as hc  # noqa: E402


class SlowBuild:
    def __init__(self, seconds, value="v"):
        self.seconds, self.value, self.calls = seconds, value, 0
        self.lock = threading.Lock()

    def __call__(self, db):
        with self.lock:
            self.calls += 1
        time.sleep(self.seconds)
        return self.value


class TestCachedHeavy(unittest.TestCase):
    def setUp(self):
        self._orig = hc._heavy
        hc._heavy = lambda fn, gate: fn(None)  # no database here
        hc._building.clear()

    def tearDown(self):
        hc._heavy = self._orig

    def test_fresh_value_is_returned_without_a_build(self):
        build = SlowBuild(0)
        cache = {"k": ("old", time.time())}
        self.assertEqual(hc.cached_heavy(cache, "k", 60, build), "old")
        self.assertEqual(build.calls, 0)

    def test_quick_build_answers_the_first_request(self):
        build = SlowBuild(0.05, "new")
        cache = {}
        self.assertEqual(hc.cached_heavy(cache, "k", 60, build, wait_s=2), "new")
        self.assertEqual(build.calls, 1)

    def test_slow_build_answers_503_and_still_fills_the_cache(self):
        build = SlowBuild(0.4, "late")
        cache = {}
        with self.assertRaises(HTTPException) as e:
            hc.cached_heavy(cache, "k", 60, build, wait_s=0.05)
        self.assertEqual(e.exception.status_code, 503)
        self.assertIn("still being built", e.exception.detail)
        time.sleep(0.6)
        self.assertEqual(hc.cached_heavy(cache, "k", 60, build, wait_s=0.05), "late")
        self.assertEqual(build.calls, 1)

    def test_many_requests_during_a_build_share_one_build(self):
        build = SlowBuild(0.3, "one")
        cache, out = {}, []

        def ask():
            out.append(hc.cached_heavy(cache, "k", 60, build, wait_s=2))

        threads = [threading.Thread(target=ask) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(out, ["one"] * 8)
        self.assertEqual(build.calls, 1)

    def test_stale_value_is_served_at_once_while_a_new_one_is_built(self):
        build = SlowBuild(0.3, "new")
        cache = {"k": ("old", time.time() - 120)}
        t0 = time.time()
        self.assertEqual(hc.cached_heavy(cache, "k", 60, build), "old")
        self.assertLess(time.time() - t0, 0.2)
        time.sleep(0.5)
        self.assertEqual(hc.cached_heavy(cache, "k", 60, build), "new")
        self.assertEqual(build.calls, 1)

    def test_failed_build_lets_the_next_request_try_again(self):
        calls = []

        def boom(db):
            calls.append(1)
            raise RuntimeError("statement timeout")

        cache = {}
        for _ in range(2):
            with self.assertRaises(HTTPException):
                hc.cached_heavy(cache, "k", 60, boom, wait_s=0.5)
        self.assertEqual(len(calls), 2)
        self.assertEqual(hc._building, {})

    def test_a_bad_request_error_reaches_the_asker(self):
        def bad(db):
            raise HTTPException(status_code=400, detail="date_from must be a date")

        with self.assertRaises(HTTPException) as e:
            hc.cached_heavy({}, "k", 60, bad, wait_s=1)
        self.assertEqual(e.exception.status_code, 400)

    def test_parallel_builds_for_different_keys(self):
        build = SlowBuild(0.3, "x")
        cache, out = {}, []
        threads = [threading.Thread(target=lambda k=k: out.append(
            hc.cached_heavy(cache, k, 60, build, parallel=3, wait_s=2))) for k in range(3)]
        t0 = time.time()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(out, ["x"] * 3)
        self.assertLess(time.time() - t0, 0.8)  # not one after another

    def test_cache_size_is_capped_by_dropping_the_oldest_build(self):
        # It used to empty the whole cache, warmed boards and all (2026-12-25).
        now = time.time()
        cache = {0: ("x", now - 30), 1: ("x", now - 90), 2: ("x", now - 10)}
        hc.cached_heavy(cache, "new", 60, SlowBuild(0, "y"), max_size=3, wait_s=1)
        self.assertEqual(sorted(cache, key=str), [0, 2, "new"])

    def test_rebuilding_a_key_that_is_there_drops_nothing(self):
        now = time.time()
        cache = {0: ("x", now - 900), 1: ("x", now - 900), 2: ("x", now - 900)}
        hc.build_now(cache, 1, SlowBuild(0, "y"), max_size=3, timeout=2)
        self.assertEqual(sorted(cache), [0, 1, 2])
        self.assertEqual(cache[1][0], "y")


if __name__ == "__main__":
    unittest.main()
