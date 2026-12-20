"""Part I1: one counter per catalogue item per day, nothing beside it.

Only items of ours are counted (a known symbol, an existing forecaster id, a
closed-list board, our own candidate id); anything else is dropped. Admin
views show an item only from 3 asks. Rows past 90 days are deleted."""
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from services import mcp_items as mi  # noqa: E402
from services import mcp_usage as u  # noqa: E402

DAY = date(2026, 12, 20)


class ItemsTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as c:
            c.execute(text("CREATE TABLE config (key VARCHAR PRIMARY KEY, value VARCHAR)"))
            c.execute(text("CREATE TABLE predictions (id INTEGER PRIMARY KEY, ticker VARCHAR)"))
            c.execute(text("CREATE TABLE forecasters (id INTEGER PRIMARY KEY, name VARCHAR)"))
            c.execute(text("INSERT INTO predictions (ticker) VALUES ('NVDA'), ('BRK.B')"))
            c.execute(text("INSERT INTO forecasters (id, name) VALUES (1106, 'x')"))
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def row(self, day=DAY):
        v = self.db.execute(text("SELECT value FROM config WHERE key = :k"),
                            {"k": f"mcp_items:{day.isoformat()}"}).scalar()
        return json.loads(v) if v else None

    def test_only_items_of_ours_are_counted(self):
        good = [("stock", "nvda"), ("stock", "BRK.B"), ("forecaster", "1106"),
                ("board", "youtube/Technology/2025"), ("board", "all/all/all"),
                ("candidate", "c1")]
        for kind, item in good:
            self.assertTrue(mi.record(self.db, kind, item, DAY), (kind, item))
        bad = [("stock", "ZZZQ"), ("stock", "Apple Inc"), ("stock", "<script>"),
               ("forecaster", "99"), ("forecaster", "Meet Kevin"), ("forecaster", "0"),
               ("board", "youtube/Gold/2025"), ("board", "all/all/1999"), ("board", "tiktok/all/all"),
               ("board", "all/all/2999"), ("candidate", "c99999"), ("candidate", "Mark Tilbury"),
               ("name", "Mark Tilbury"), ("stock", None), ("stock", "A" * 80)]
        for kind, item in bad:
            self.assertFalse(mi.record(self.db, kind, item, DAY), (kind, item))
        self.assertEqual(self.row(), {
            "stock|NVDA": 1, "stock|BRK.B": 1, "forecaster|1106": 1,
            "board|youtube/Technology/2025": 1, "board|all/all/all": 1, "candidate|c1": 1,
        })

    def test_row_holds_items_and_counts_only(self):
        for _ in range(3):
            mi.record(self.db, "stock", "NVDA", DAY)
        row = self.row()
        self.assertEqual(row, {"stock|NVDA": 3})
        # One row per day, keyed by the day only: no time, app or outcome.
        keys = [k for (k,) in self.db.execute(text("SELECT key FROM config")).fetchall()]
        self.assertEqual(keys, ["mcp_items:2026-12-20"])

    def test_top_shows_three_or_more_only(self):
        for _ in range(3):
            mi.record(self.db, "stock", "NVDA", DAY)
        mi.record(self.db, "stock", "BRK.B", DAY - timedelta(days=1))
        mi.record(self.db, "stock", "BRK.B", DAY)
        t = mi.top(self.db, days=7, today=DAY)
        self.assertEqual(t["stock"], [{"item": "NVDA", "asks": 3}])
        self.assertIn("NVDA 3", mi.summary_line(self.db, DAY))
        self.assertNotIn("BRK.B", mi.summary_line(self.db, DAY))

    def test_rows_past_90_days_are_deleted(self):
        old = DAY - timedelta(days=91)
        mi.record(self.db, "stock", "NVDA", old)
        mi.record(self.db, "stock", "NVDA", DAY - timedelta(days=89))
        mi.record(self.db, "stock", "NVDA", DAY)  # first count of the day purges
        days = sorted(k for (k,) in self.db.execute(text("SELECT key FROM config")).fetchall())
        self.assertEqual(days, ["mcp_items:2026-09-22", "mcp_items:2026-12-20"])

    def test_day_cap(self):
        self.db.execute(text("INSERT INTO config VALUES (:k, :v)"),
                        {"k": "mcp_items:2026-12-20",
                         "v": json.dumps({f"board|x{i}": 1 for i in range(mi.MAX_KEYS_PER_DAY)})})
        self.db.commit()
        self.assertFalse(mi.record(self.db, "stock", "NVDA", DAY))

    def test_candidate_ids_file_is_read(self):
        ids = mi.candidate_ids()
        self.assertIn("c1", ids)
        self.assertTrue(all(i.startswith("c") for i in ids))
        # Retired ids (red team IR4) are not counted and never come back.
        for gone in ("c21", "c27", "c29", "c30"):
            self.assertNotIn(gone, ids)


if __name__ == "__main__":
    unittest.main()
