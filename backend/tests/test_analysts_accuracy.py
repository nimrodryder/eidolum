"""/api/analysts accuracy uses the site-wide three-tier definition.

Regression: search showed UBS at 43.7% (right / scored, close = 0) while the
profile showed 49.3% (close = 1/2). Runs the real SQL on Postgres when
TEST_PG_URL is set; skipped otherwise.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestListAnalystsAccuracy(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters"))
            c.execute(text(
                "CREATE TABLE forecasters (id int PRIMARY KEY, name text, handle text, "
                "platform text, firm text, total_predictions int, correct_predictions int, "
                "accuracy_score float)"
            ))
            c.execute(text(
                "CREATE TABLE predictions (id serial, forecaster_id int, outcome text, "
                "prediction_date timestamp DEFAULT NOW())"
            ))
            # 1: cached stats (UBS numbers)
            c.execute(text(
                "INSERT INTO forecasters VALUES (1, 'UBS', NULL, 'institutional', NULL, "
                "9095, 3974, 49.3)"
            ))
            # 2: no cached stats -> computed from predictions: 2 right, 2 close, 1 wrong
            c.execute(text(
                "INSERT INTO forecasters VALUES (2, 'Timothy Arcuri', NULL, 'institutional', "
                "'UBS', 0, 0, NULL)"
            ))
            for o in ("hit", "hit", "near", "near", "miss", "pending"):
                c.execute(text(
                    "INSERT INTO predictions (forecaster_id, outcome) VALUES (2, :o)"
                ), {"o": o})
        self.Session = sessionmaker(bind=self.engine)

    def _call(self, **kw):
        from routers.analysts import list_analysts

        fn = getattr(list_analysts, "__wrapped__", list_analysts)
        db = self.Session()
        try:
            args = dict(q="", platform=None, sort="volume", limit=100, offset=0)
            args.update(kw)
            resp = fn(request=None, db=db, **args)
        finally:
            db.close()
        return {r["id"]: r for r in json.loads(resp.body)}

    def test_fast_path(self):
        rows = self._call()
        self.assertEqual(rows[1]["accuracy"], 49.3)  # not 43.7
        self.assertEqual(rows[2]["accuracy"], 60.0)  # (2 + 0.5*2) / 5
        self.assertEqual(rows[2]["scored_predictions"], 5)
        self.assertEqual(rows[2]["firm"], "UBS")
        self.assertEqual(rows[1]["accuracy_basis"], "three_tier")

    def test_accuracy_sort_path(self):
        rows = self._call(sort="accuracy")
        self.assertEqual(rows[1]["accuracy"], 49.3)
        self.assertEqual(rows[2]["accuracy"], 60.0)

    def test_search(self):
        rows = self._call(q="ubs")
        self.assertEqual(list(rows), [1])


if __name__ == "__main__":
    unittest.main()
