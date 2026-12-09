"""Forecaster call list filters (GET /forecaster/{id}?filter=...).

The main query in _get_preds self-joins predictions (prior) and joins
ticker_sectors, so filter columns must be p.-qualified: a bare "outcome" or
"sector" is ambiguous in Postgres and the whole query errors out. The fallback
query must also roll back the aborted transaction first, or it fails too and
the page silently shows no calls (the expert page's open-calls list and every
?filter=evaluated request came back empty). Mocked Session, no real database.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import forecasters as fc


def _db(fail_first=False):
    captured = []
    db = MagicMock()

    def _execute(stmt, params=None):
        captured.append({"sql": str(stmt), "params": params or {}})
        if fail_first and len(captured) == 1:
            raise RuntimeError("column does not exist")
        res = MagicMock()
        res.fetchall.return_value = []
        res.fetchone.return_value = None
        return res

    db.execute.side_effect = _execute
    return db, captured


class TestFilterColumnsQualified(unittest.TestCase):
    def _sql(self, filter_type, sector=None):
        db, captured = _db()
        fc._get_preds(1, 1, 20, filter_type, sector, db)
        return captured[0]["sql"], captured[0]["params"]

    def test_evaluated(self):
        sql, _ = self._sql("evaluated")
        self.assertIn("AND p.outcome IN ('hit','near','miss','correct','incorrect')", sql)

    def test_pending(self):
        sql, _ = self._sql("pending")
        self.assertIn("AND p.outcome = 'pending'", sql)

    def test_hit_and_miss(self):
        self.assertIn("AND p.outcome IN ('hit','correct')", self._sql("hit")[0])
        self.assertIn("AND p.outcome IN ('miss','incorrect')", self._sql("miss")[0])

    def test_sector(self):
        sql, params = self._sql(None, sector="Technology")
        self.assertIn("AND p.sector = :sec", sql)
        self.assertEqual(params["sec"], "Technology")

    def test_no_bare_filter_columns(self):
        for f in ("evaluated", "pending", "correct", "incorrect"):
            sql, _ = self._sql(f, sector="Energy")
            self.assertNotIn(" AND outcome", sql)
            self.assertNotIn(" AND sector", sql)


class TestFallbackRollsBack(unittest.TestCase):
    def test_rollback_before_fallback_query(self):
        db, captured = _db(fail_first=True)
        order = []
        db.rollback.side_effect = lambda: order.append(("rollback", len(captured)))
        fc._get_preds(1, 1, 20, "evaluated", None, db)
        self.assertGreaterEqual(len(captured), 2)
        # Rolled back after the failed main query, before the fallback ran.
        self.assertEqual(order[0], ("rollback", 1))
        self.assertIn("AND p.outcome IN", captured[1]["sql"])


if __name__ == "__main__":
    unittest.main()
