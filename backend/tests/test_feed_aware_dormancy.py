"""Feed-aware dormancy: our own feed outage must not mark forecasters inactive.

The Python twin always runs. The SQL runs against a real Postgres when
TEST_PG_URL is set (e.g. a throwaway local cluster); otherwise it is skipped.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.dormancy import (
    FEED_AWARE_DORMANCY_UPDATE_SQL,
    feed_key,
    is_dormant,
)

NOW = dt.datetime(2026, 12, 9)


class TestPythonRule(unittest.TestCase):
    def test_feed_key_groups_classifier_versions(self):
        self.assertEqual(feed_key("youtube_haiku_v1"), "youtube")
        self.assertEqual(feed_key("youtube_qwen_v1"), "youtube")
        self.assertEqual(feed_key("x_scraper_requeue"), "x")
        self.assertEqual(feed_key("massive_benzinga"), "massive_benzinga")
        self.assertIsNone(feed_key(None))

    def test_live_feed_is_the_old_rule(self):
        self.assertTrue(is_dormant(NOW - dt.timedelta(days=45), NOW, NOW))
        self.assertFalse(is_dormant(NOW - dt.timedelta(days=10), NOW, NOW))

    def test_dead_feed_keeps_status_from_when_it_stopped(self):
        feed_end = dt.datetime(2026, 6, 29)
        # Called 2 weeks before the feed died: not inactive.
        self.assertFalse(is_dormant(dt.datetime(2026, 6, 15), feed_end, NOW))
        # Quiet for months before the feed died: inactive.
        self.assertTrue(is_dormant(dt.datetime(2026, 2, 1), feed_end, NOW))

    def test_no_calls_is_dormant(self):
        self.assertTrue(is_dormant(None, NOW, NOW))


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestSqlOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text

        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters"))
            c.execute(text(
                "CREATE TABLE forecasters (id int PRIMARY KEY, "
                "last_prediction_at timestamp, is_dormant boolean NOT NULL DEFAULT false)"
            ))
            c.execute(text(
                "CREATE TABLE predictions (id serial, forecaster_id int, "
                "verified_by text, prediction_date timestamp)"
            ))

    def _add(self, c, fid, vb, days_ago):
        c.execute(self.text(
            "INSERT INTO predictions (forecaster_id, verified_by, prediction_date) "
            "VALUES (:f, :v, NOW() - make_interval(days => :d))"
        ), {"f": fid, "v": vb, "d": days_ago})

    def test_update(self):
        t = self.text
        with self.engine.begin() as c:
            # Benzinga feed died 163 days ago (forecaster 9 is its last call).
            for fid in (1, 2, 3, 4, 5, 6, 7):
                c.execute(t("INSERT INTO forecasters (id) VALUES (:f)"), {"f": fid})
            self._add(c, 9, "massive_benzinga", 163)
            c.execute(t("INSERT INTO forecasters (id) VALUES (9)"))
            # 1: analyst, benzinga only, last call 5 days before the feed died
            for d in (168, 200, 300):
                self._add(c, 1, "massive_benzinga", d)
            # 2: analyst, benzinga only, quiet 6 months before the feed died
            self._add(c, 2, "massive_benzinga", 400)
            # 3: firm on a live feed, recent call
            self._add(c, 3, "massive_benzinga", 300)
            self._add(c, 3, "marketbeat_rss", 2)
            # 4: YouTube channel, feed live (another channel posted today), quiet 60d
            self._add(c, 4, "youtube_haiku_v1", 60)
            self._add(c, 4, "youtube_haiku_v1", 90)
            self._add(c, 7, "youtube_cc_recovery", 0)
            # 5: analyst mainly benzinga with one stray manual row; manual feed live
            for d in (170, 180, 190):
                self._add(c, 5, "massive_benzinga", d)
            self._add(c, 5, "manual", 400)
            self._add(c, 7, "manual", 1)
            # 6: no calls at all
            c.execute(t(
                "UPDATE forecasters f SET last_prediction_at = "
                "(SELECT MAX(prediction_date) FROM predictions p WHERE p.forecaster_id = f.id)"
            ))
            c.execute(t(FEED_AWARE_DORMANCY_UPDATE_SQL))
            got = dict(c.execute(t("SELECT id, is_dormant FROM forecasters")).fetchall())
        self.assertFalse(got[1], "feed outage must not make an analyst inactive")
        self.assertTrue(got[2], "quiet long before the outage stays inactive")
        self.assertFalse(got[3])
        self.assertTrue(got[4], "live YouTube feed: 60 quiet days is inactive")
        self.assertFalse(got[5], "main feed decides, not a stray row")
        self.assertTrue(got[6])
        self.assertFalse(got[7])


if __name__ == "__main__":
    unittest.main()
