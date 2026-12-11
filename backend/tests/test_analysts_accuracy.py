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
                "accuracy_score float, last_prediction_at timestamp)"
            ))
            c.execute(text(
                "CREATE TABLE predictions (id serial, forecaster_id int, outcome text, "
                "prediction_date timestamp DEFAULT NOW())"
            ))
            # 1: cached stats (UBS numbers)
            c.execute(text(
                "INSERT INTO forecasters VALUES (1, 'UBS', NULL, 'institutional', NULL, "
                "9095, 3974, 49.3, '2026-06-03 05:34:20')"
            ))
            # A newer row the site does not show (the stats refresh left it
            # out of last_prediction_at): search must not date UBS by it.
            c.execute(text(
                "INSERT INTO predictions (forecaster_id, outcome, prediction_date) "
                "VALUES (1, 'pending', '2026-12-10 09:00:00')"
            ))
            # 2: no cached stats -> computed from predictions: 2 right, 2 close, 1 wrong
            c.execute(text(
                "INSERT INTO forecasters VALUES (2, 'Timothy Arcuri', NULL, 'institutional', "
                "'UBS', 0, 0, NULL, NULL)"
            ))
            for o in ("hit", "hit", "near", "near", "miss", "pending"):
                c.execute(text(
                    "INSERT INTO predictions (forecaster_id, outcome, prediction_date) "
                    "VALUES (2, :o, '2026-05-11 14:00:00')"
                ), {"o": o})
            # 3: bigger record that only contains "ubs" inside a word
            c.execute(text(
                "INSERT INTO forecasters VALUES (3, 'Hubstone Capital', NULL, 'institutional', "
                "NULL, 20000, 9000, 45.0, '2026-06-01 00:00:00')"
            ))
            # 4: "ubs" at the start of a later word
            c.execute(text(
                "INSERT INTO forecasters VALUES (4, 'Group UBS Securities', NULL, 'institutional', "
                "NULL, 15000, 7000, 46.0, '2026-06-01 00:00:00')"
            ))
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

    def test_last_call_is_the_date_the_profile_shows(self):
        """Regression (live, 2026-12-10): search said a channel's last call was
        2026-12-10 while its profile and the leaderboard said 2026-06-03."""
        for sort in ("volume", "accuracy", "recent"):
            rows = self._call(sort=sort)
            self.assertEqual(rows[1]["most_recent"], "2026-06-03T05:34:20", sort)
            # Not reached by the stats refresh yet: the newest row stands in.
            self.assertEqual(rows[2]["most_recent"], "2026-05-11T14:00:00", sort)

    def test_recent_sort_follows_the_date_shown(self):
        rows = self._call(sort="recent", platform="institutional")
        self.assertEqual([i for i in rows if i in (1, 2)], [1, 2])  # 06-03 before 05-11

    def test_search(self):
        # Whole name, then a word start, then inside a word, whatever the
        # volume (live finding 2026-12-10: search matched inside words).
        for sort in ("volume", "accuracy", "recent"):
            rows = self._call(q="ubs", sort=sort)
            self.assertEqual(list(rows), [1, 4, 3], sort)

    def test_search_name_start(self):
        rows = self._call(q="tim")
        self.assertEqual(list(rows), [2])


if __name__ == "__main__":
    unittest.main()
