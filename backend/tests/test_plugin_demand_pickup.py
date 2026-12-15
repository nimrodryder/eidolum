"""Daily pickup of requested videos (jobs/plugin_demand_pickup.py): the most
asked go to the YouTube queue up to the daily cap, known or unavailable ones
leave the request list, finished ones are counted and their markers dropped.
Runs on SQLite; also on Postgres when TEST_PG_DSN is set."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from jobs import plugin_demand_pickup as pk  # noqa: E402
from services import video_requests as vr  # noqa: E402

NOW = datetime(2026, 12, 16, 5, 0)
IDS = [f"vid{i:08d}" for i in range(30)]  # 11-character ids


def _meta(ids):
    return {v: {"channel": "Some Channel", "title": f"Title {v}", "description": "d",
                "published": "2026-12-10T14:00:00Z"} for v in ids}


class _Base:
    dsn = "sqlite://"

    def setUp(self):
        self.engine = create_engine(self.dsn)
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS config"))
            c.execute(text("DROP TABLE IF EXISTS youtube_videos"))
            c.execute(text("CREATE TABLE config (key VARCHAR PRIMARY KEY, value VARCHAR)"))
            c.execute(text("""CREATE TABLE youtube_videos (
                youtube_video_id VARCHAR UNIQUE NOT NULL, channel_name VARCHAR NOT NULL,
                title VARCHAR NOT NULL, description VARCHAR, publish_date TIMESTAMP,
                predictions_extracted INTEGER DEFAULT 0, pipeline_version VARCHAR,
                transcript_status VARCHAR, transcript_chars INTEGER)"""))
        self.db = sessionmaker(bind=self.engine)()
        os.environ.pop("PLUGIN_VIDEO_PICKUP", None)
        os.environ.pop("PLUGIN_VIDEO_PICKUP_PER_DAY", None)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def ask(self, vid, times=1, when=NOW - timedelta(hours=3)):
        for _ in range(times):
            vr.record(self.db, vid, now=when)

    def queue_rows(self):
        return self.db.execute(text(
            "SELECT youtube_video_id, channel_name, transcript_status, pipeline_version "
            "FROM youtube_videos ORDER BY youtube_video_id")).fetchall()

    def test_most_asked_first_up_to_the_cap(self):
        os.environ["PLUGIN_VIDEO_PICKUP_PER_DAY"] = "2"
        self.ask(IDS[0], 1)
        self.ask(IDS[1], 3)
        self.ask(IDS[2], 2)
        with mock.patch.object(pk, "fetch_snippets", side_effect=lambda ids, key=None: _meta(ids)):
            res = pk.run_pickup(self.db, now=NOW)
            self.assertEqual(res["queued"], 2)
            rows = self.queue_rows()
            self.assertEqual([r[0] for r in rows], [IDS[1], IDS[2]])
            self.assertTrue(all(r[2] == "classifier_error" and r[3] == "plugin_request"
                                and r[1] == "Some Channel" for r in rows))
            self.assertEqual([r["video_id"] for r in vr.pending(self.db)], [IDS[0]])
            # Same day again: the cap is used up.
            self.assertEqual(pk.run_pickup(self.db, now=NOW + timedelta(hours=2))["queued"], 0)
            # Next day: the rest goes.
            self.assertEqual(pk.run_pickup(self.db, now=NOW + timedelta(days=1))["queued"], 1)
        marker = self.db.execute(text("SELECT value FROM config WHERE key = :k"),
                                 {"k": "video_queued:" + IDS[1]}).scalar()
        self.assertEqual(json.loads(marker)["asks"], 3)

    def test_known_and_unavailable_leave_the_list(self):
        self.db.execute(text("INSERT INTO youtube_videos (youtube_video_id, channel_name, title, "
                             "transcript_status) VALUES (:v, 'c', 't', 'ok')"), {"v": IDS[3]})
        self.db.commit()
        self.ask(IDS[3])
        self.ask(IDS[4])
        with mock.patch.object(pk, "fetch_snippets", return_value={}):
            res = pk.run_pickup(self.db, now=NOW)
        self.assertEqual(res["already_known"], 1)
        self.assertIn("note", res)  # YouTube gave nothing: request kept for tomorrow
        self.assertEqual([r["video_id"] for r in vr.pending(self.db)], [IDS[4]])
        with mock.patch.object(pk, "fetch_snippets", return_value=_meta([IDS[9]])):
            res = pk.run_pickup(self.db, now=NOW)
        self.assertEqual((res["queued"], res["unavailable"]), (0, 1))  # private/deleted
        self.assertEqual(vr.pending(self.db), [])

    def test_finished_videos_are_counted_and_settled(self):
        self.ask(IDS[5])
        self.ask(IDS[6])
        with mock.patch.object(pk, "fetch_snippets", side_effect=lambda ids, key=None: _meta(ids)):
            pk.run_pickup(self.db, now=NOW)
        self.db.execute(text("UPDATE youtube_videos SET transcript_status = 'ok', "
                             "predictions_extracted = 4 WHERE youtube_video_id = :v"), {"v": IDS[5]})
        self.db.commit()
        got = pk.settle_queued(self.db, now=NOW + timedelta(days=1))
        self.assertEqual(got, {"done": 1, "with_calls": 1, "calls": 4})
        left = [k for (k,) in self.db.execute(text(
            "SELECT key FROM config WHERE key LIKE 'video_queued:%'")).fetchall()]
        self.assertEqual(left, ["video_queued:" + IDS[6]])
        # A marker still waiting after 60 days stops jumping the queue.
        pk.settle_queued(self.db, now=NOW + timedelta(days=61))
        self.assertEqual(self.db.execute(text(
            "SELECT COUNT(*) FROM config WHERE key LIKE 'video_queued:%'")).scalar(), 0)

    def test_switch_off_and_summary(self):
        os.environ["PLUGIN_VIDEO_PICKUP"] = "off"
        self.assertEqual(pk.run_pickup(self.db, now=NOW), {"skipped": "off"})
        self.assertIsNone(pk.summary_line(self.db))
        pk._remember_last_run(self.db, {"queued": 3, "settled": {"done": 2, "with_calls": 1,
                                                                 "calls": 5}})
        line = pk.summary_line(self.db)
        self.assertIn("נכנסו לתור 3", line)
        self.assertIn("(5 קריאות)", line)

    def test_errors_never_raise(self):
        self.ask(IDS[7])
        with mock.patch.object(pk, "fetch_snippets", side_effect=RuntimeError("boom")):
            res = pk.run_pickup(self.db, now=NOW)
        self.assertIn("boom", res["error"])

    def test_fetch_snippets_without_key_does_nothing(self):
        self.assertEqual(pk.fetch_snippets(IDS[:2], api_key=""), {})


class TestSqlite(_Base, unittest.TestCase):
    pass


@unittest.skipUnless(os.environ.get("TEST_PG_DSN"), "TEST_PG_DSN not set")
class TestPostgres(_Base, unittest.TestCase):
    dsn = os.environ.get("TEST_PG_DSN", "")


if __name__ == "__main__":
    unittest.main()
