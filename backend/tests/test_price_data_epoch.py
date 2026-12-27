"""A price repair must reach the site within about a minute, not 6 hours.

services/return_display caches each ticker's split jumps per process for 6 h.
After the 27 Dec bar repair the live site kept the pre-repair jumps and showed
"RIGHT -61%" (SITM 151753) and "WRONG +812%" (LEXX 152723). Scripts that
rewrite stored prices now bump config.price_data_epoch, and return_display
drops its jump cache when that value changes.

    cd backend && python -m unittest tests.test_price_data_epoch -v
"""
import os
import re
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from services import return_display as rd  # noqa: E402
from services import price_data_epoch as pde  # noqa: E402

D0, D1, SPLIT = date(2026, 10, 1), date(2026, 12, 20), date(2026, 12, 7)
HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)


class _Res:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class _Db:
    """price_bars jumps + split table + config row, all changeable."""

    def __init__(self):
        self.jumps, self.listed, self.epoch = [], [], None
        self.closes = {("SITM", D0): 100.0, ("SITM", D1): 50.0}
        self.config_reads = 0

    def begin_nested(self):
        return mock.MagicMock(__enter__=lambda s: s, __exit__=lambda s, *a: False)

    def execute(self, sql, params):
        sql = str(sql)
        if "FROM config" in sql:
            self.config_reads += 1
            return _Res([(self.epoch,)] if self.epoch is not None else [])
        if "LAG(close)" in sql:
            return _Res([j for j in self.jumps if j[0] in params["tks"]])
        if "fmp_splits" in sql:
            return _Res([l for l in self.listed if l[0] in params["tks"]])
        return _Res([(i, self.closes.get((tk, td))) for i, tk, td in
                     zip(params["idxs"], params["tks"], params["tds"])])


def _shown(db):
    return rd.verified_true_returns_batch(db, [
        ("k", "SITM", "bullish", 100.0, D0, D1, 80, "miss")])["k"]


class EpochTest(unittest.TestCase):
    def setUp(self):
        rd._JUMP_CACHE.clear()
        rd._EPOCH_STATE.update(checked=0.0, value=None, seen=False)
        self.clock = [1_000_000.0]
        p = mock.patch.object(rd.time, "time", lambda: self.clock[0])
        p.start()
        self.addCleanup(p.stop)

    def test_repair_reaches_the_display_after_the_bump(self):
        db = _Db()
        db.epoch = "t0|start"
        self.assertEqual(_shown(db), -50.0)          # before: 2:1 drop not in the bars
        # repair: bars now show the 2:1 jump and the split table lists it
        db.jumps = [("SITM", SPLIT, 50.0, 100.0, 50.0)]
        db.listed = [("SITM", SPLIT, 2, 1)]
        self.clock[0] += 120
        self.assertEqual(_shown(db), -50.0)          # no bump: old (empty) jump list kept
        db.epoch = "t1|repair"
        self.clock[0] += 61
        self.assertEqual(_shown(db), 0.0)            # bump seen: split taken out

    def test_config_is_read_at_most_once_a_minute(self):
        db = _Db()
        for _ in range(5):
            _shown(db)
            self.clock[0] += 10
        self.assertEqual(db.config_reads, 1)
        self.clock[0] += 60
        _shown(db)
        self.assertEqual(db.config_reads, 2)

    def test_first_look_does_not_clear_and_a_missing_row_is_fine(self):
        db = _Db()
        _shown(db)
        rd._JUMP_CACHE["XXX"] = (self.clock[0], [], [])
        self.clock[0] += 61
        _shown(db)                                    # still no row: nothing changes
        self.assertIn("XXX", rd._JUMP_CACHE)
        db.epoch = "t1|first bump"
        self.clock[0] += 61
        _shown(db)
        self.assertNotIn("XXX", rd._JUMP_CACHE)

    def test_a_failed_config_read_changes_nothing(self):
        class Broken(_Db):
            def execute(self, sql, params):
                if "FROM config" in str(sql):
                    raise RuntimeError("no config table")
                return super().execute(sql, params)
        db = Broken()
        self.assertEqual(_shown(db), -50.0)

    def test_bump_value_carries_time_and_reason(self):
        cur = mock.MagicMock()
        v = pde.bump_cursor(cur, "unit test")
        self.assertRegex(v, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z\|unit test$")
        sql, params = cur.execute.call_args[0]
        self.assertIn("ON CONFLICT (key)", sql)
        self.assertEqual(params["k"], "price_data_epoch")


# Writers of stored prices that need no bump, with the reason.
EXEMPT = {
    "services/price_store.py": "fills missing days only (ON CONFLICT DO NOTHING); the 6 h TTL covers it",
    "jobs/price_bars_daily_increment.py": "today's bars; replaces only 'live' intraday rows",
    "scripts/harvest_price_bars.py": "one-shot FMP backfill of empty history (ON CONFLICT DO NOTHING)",
}
WRITE = re.compile(r"(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+(price_bars|fmp_splits)\b", re.I)


class EveryPriceWriterBumpsTest(unittest.TestCase):
    def test_every_price_writer_bumps_the_epoch(self):
        missing = []
        for sub in ("scripts", "jobs", "services", "routers"):
            root = os.path.join(BACKEND, sub)
            for dirpath, _, files in os.walk(root):
                for f in files:
                    if not f.endswith(".py"):
                        continue
                    path = os.path.join(dirpath, f)
                    rel = os.path.relpath(path, BACKEND).replace(os.sep, "/")
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        src = fh.read()
                    if WRITE.search(src) and rel not in EXEMPT and "price_data_epoch" not in src:
                        missing.append(rel)
        self.assertEqual(missing, [], "these write price_bars/fmp_splits but never bump "
                         "price_data_epoch (call services.price_data_epoch.bump or add to EXEMPT with a reason)")


if __name__ == "__main__":
    unittest.main()
