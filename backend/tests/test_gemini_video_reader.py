"""Tests for jobs/gemini_video_reader.py.

Pure-logic tests always run. The end-to-end test (real production insert
path on a full schema) needs a throwaway Postgres: TEST_PG_DSN=postgresql://...
"""
import json
import os
import sys
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import gemini_video_reader as g  # noqa: E402


class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._p = payload
        self.text = text or json.dumps(payload or {})

    def json(self):
        return self._p


def _answer(obj, video_tokens=None):
    usage = {"promptTokenCount": 10, "candidatesTokenCount": 5}
    if video_tokens:
        usage["promptTokensDetails"] = [{"modality": "VIDEO", "tokenCount": video_tokens}]
    return _Resp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}],
                       "usageMetadata": usage})


class PureLogic(unittest.TestCase):
    def test_merge_union_and_contradiction(self):
        v = [{"ticker": "NVDA", "direction": "bullish", "source_timestamp_seconds": 30},
             {"ticker": "TSLA", "direction": "bearish"}]
        t = [{"ticker": "nvda", "direction": "Bullish"},
             {"ticker": "AAPL", "direction": "bullish"},
             {"ticker": "TSLA", "direction": "bullish"}]
        out = g.merge_predictions(v, t)
        keys = sorted((p["ticker"].upper(), p["direction"].lower()) for p in out)
        self.assertEqual(keys, [("AAPL", "bullish"), ("NVDA", "bullish")])
        nv = [p for p in out if p["ticker"].upper() == "NVDA"][0]
        self.assertEqual(nv.get("source_timestamp_seconds"), 30)  # video pass wins ties

    def test_duration_and_transcript_shape(self):
        self.assertEqual(g.iso_duration_seconds("PT1H2M3S"), 3723)
        self.assertEqual(g.iso_duration_seconds("PT45S"), 45)
        self.assertIsNone(g.iso_duration_seconds("garbage"))
        td = g.build_transcript_data([{"t": 0, "text": "hello"}, {"t": 12, "text": "NVDA to 300"}])
        self.assertEqual(td["status"], "ok")
        self.assertEqual(td["segments"][1]["start_ms"], 12000)
        self.assertEqual(td["segments"][0]["duration_ms"], 12000)
        self.assertEqual(td["text"], "hello NVDA to 300")

    def test_settings_need_key(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            self.assertFalse(g.settings()["enabled"])
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}, clear=False):
            os.environ.pop("GEMINI_READER_MODE", None)
            self.assertTrue(g.settings()["enabled"])
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k", "GEMINI_READER_MODE": "off"}):
            self.assertFalse(g.settings()["enabled"])

    def test_prompts_reuse_production_rules(self):
        v = {"video_id": "abcdefghijk", "channel_name": "C", "title": "T",
             "publish_iso": "2026-01-02T00:00:00Z"}
        p = g.video_prompt(v)
        self.assertIn("TIMEFRAME — HARD RULE", p)          # long_horizon_rule on
        self.assertIn("price_target — HYGIENE RULE", p)    # target_hygiene on
        self.assertIn("CONDITIONAL CALLS", p)              # conditional on
        self.assertIn('"transcript"', p)
        self.assertIn("Video id: abcdefghijk", p)
        self.assertIn("some words", g.text_prompt(v, "some words"))

    def test_errors_are_classified(self):
        with mock.patch.object(g.requests, "post",
                               return_value=_Resp(429, text="Quota exceeded: requests per day")):
            with self.assertRaises(g.QuotaExhausted):
                g.gemini_generate("k", "m", [], video=True)
        with mock.patch.object(g.requests, "post",
                               return_value=_Resp(400, text="video is private")):
            with self.assertRaises(g.VideoRejected):
                g.gemini_generate("k", "m", [], video=True)
        with mock.patch.object(g.time, "sleep"), \
                mock.patch.object(g.requests, "post",
                                  side_effect=[_Resp(503, text="busy"), _answer({"a": 1})]):
            ans, _ = g.gemini_generate("k", "m", [], video=False)
            self.assertEqual(ans, {"a": 1})

    def test_read_one_two_passes(self):
        video_ans = {"transcript": [{"t": 5, "text": "Intro."},
                                    {"t": 61, "text": "I think Nvidia goes to 300 this year."}],
                     "results": [{"video_id": "abcdefghijk", "predictions": [
                         {"ticker": "NVDA", "direction": "bullish",
                          "verbatim_quote": "I think Nvidia goes to 300 this year.",
                          "source_timestamp_seconds": 61}]}]}
        text_ans = [{"video_id": "abcdefghijk", "predictions": [
            {"ticker": "AMD", "direction": "bullish", "verbatim_quote": "Intro."}]}]
        posts = []

        def fake_post(url, headers, json, timeout):  # noqa: A002
            posts.append(json)
            return _answer(video_ans, 6000) if len(posts) == 1 else _answer(text_ans)

        cfg = {"key": "k", "model": "m"}
        v = {"video_id": "abcdefghijk", "channel_name": "C", "title": "T",
             "publish_iso": "2026-01-02T00:00:00Z"}
        with mock.patch.object(g.requests, "post", side_effect=fake_post), \
                mock.patch.object(g.time, "sleep"):
            got = g.read_one(cfg, v)
        self.assertIn("file_data", posts[0]["contents"][0]["parts"][0])
        self.assertEqual(posts[0]["generationConfig"]["mediaResolution"], "MEDIA_RESOLUTION_LOW")
        self.assertIn("I think Nvidia goes to 300", posts[1]["contents"][0]["parts"][0]["text"])
        self.assertEqual(sorted(p["ticker"] for p in got["merged"]), ["AMD", "NVDA"])
        self.assertEqual(g.video_seconds_from_usage(got["usage"][0]), 61)


class RecitationFallback(unittest.TestCase):
    def test_quotes_only_when_transcript_refused(self):
        refused = _Resp(200, {"candidates": [{"finishReason": "RECITATION"}]})
        calls_only = [{"video_id": "abcdefghijk", "predictions": [
            {"ticker": "TSLA", "direction": "bearish", "verbatim_quote": "Tesla drops from here",
             "source_timestamp_seconds": 140}]}]
        posts = []

        def fake_post(url, headers, json, timeout):  # noqa: A002
            posts.append(json)
            return refused if len(posts) == 1 else _answer(calls_only)

        v = {"video_id": "abcdefghijk", "channel_name": "C", "title": "T",
             "publish_iso": "2026-01-02T00:00:00Z"}
        with mock.patch.object(g.requests, "post", side_effect=fake_post), \
                mock.patch.object(g.time, "sleep"):
            got = g.read_one({"key": "k", "model": "m"}, v)
        self.assertEqual(len(posts), 2)  # no text pass on a quotes-only read
        self.assertNotIn('"transcript"', posts[1]["contents"][0]["parts"][1]["text"].split("VIDEO")[-1])
        self.assertTrue(got["quotes_only"])
        self.assertEqual(got["segments"], [{"t": 140, "text": "Tesla drops from here"}])
        self.assertEqual([p["ticker"] for p in got["merged"]], ["TSLA"])


@unittest.skipUnless(os.environ.get("TEST_PG_DSN"), "TEST_PG_DSN not set")
class EndToEndPostgres(unittest.TestCase):
    """Real production write path (validator, timestamp gate, insert) on a
    full schema, with Gemini replaced by a canned answer."""

    VID = "abcdefghijk"

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        from database import Base
        import models  # noqa: F401
        self.engine = create_engine(os.environ["TEST_PG_DSN"])
        Base.metadata.drop_all(self.engine)
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS youtube_videos, youtube_channels CASCADE"))
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        from jobs.youtube_channel_monitor import _ensure_tables
        _ensure_tables(self.db)
        # Tables/columns prod gets from main.py startup migrations.
        self.db.execute(text("ALTER TABLE predictions ADD COLUMN IF NOT EXISTS generating_model TEXT"))
        self.db.execute(text("DROP TABLE IF EXISTS ticker_sectors"))
        self.db.execute(text(
            "CREATE TABLE ticker_sectors (ticker VARCHAR(10) PRIMARY KEY, sector VARCHAR(50), "
            "last_updated TIMESTAMP DEFAULT NOW(), company_name VARCHAR(255), "
            "industry VARCHAR(255), description VARCHAR(300), logo_url VARCHAR(500), "
            "logo_domain VARCHAR(100))"))
        self.db.execute(text("INSERT INTO ticker_sectors (ticker, sector, company_name) "
                             "VALUES ('NVDA', 'Technology', 'NVIDIA Corporation')"))
        self.db.execute(text("DROP TABLE IF EXISTS company_profiles"))
        self.db.execute(text("CREATE TABLE company_profiles (ticker VARCHAR(20) PRIMARY KEY, "
                             "company_name TEXT, sector VARCHAR(100), is_etf BOOLEAN DEFAULT FALSE)"))
        self.db.execute(text("DROP TABLE IF EXISTS company_name_aliases"))
        self.db.execute(text(open(os.path.join(
            os.path.dirname(__file__), "..", "migrations", "0014_company_name_aliases.sql")).read()))
        self.db.execute(text("INSERT INTO company_name_aliases (ticker, alias) VALUES ('NVDA', 'nvidia')"))
        # 25 channels with history so "best channels" has a top third.
        for i in range(25):
            ch = "Top Channel" if i == 0 else f"Other {i}"
            for j in range(20):
                self.db.execute(text(
                    "INSERT INTO youtube_videos (youtube_video_id, channel_name, title, "
                    "transcript_status, predictions_extracted) VALUES (:v, :c, 't', :s, :p)"),
                    {"v": f"h{i:02d}{j:08d}", "c": ch, "s": "ok_inserted",
                     "p": 5 if i == 0 else 0})
        self.db.execute(text(
            "INSERT INTO youtube_channels (channel_name, channel_id) VALUES ('Top Channel', 'UCtop')"
        )) if self._has_col("youtube_channels", "channel_id") else None
        self.db.execute(text(
            "INSERT INTO youtube_videos (youtube_video_id, channel_name, title, description, "
            "publish_date, transcript_status) VALUES (:v, 'Top Channel', 'Nvidia update', 'd', "
            "'2026-03-04 15:00:00', 'classifier_error')"), {"v": self.VID})
        self.db.commit()

    def _has_col(self, table, col):
        from sqlalchemy import text
        return bool(self.db.execute(text(
            "SELECT 1 FROM information_schema.columns WHERE table_name=:t AND column_name=:c"),
            {"t": table, "c": col}).fetchone())

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_reads_queue_and_inserts_tagged_call_with_upload_date(self):
        from sqlalchemy import text
        canned = {
            "segments": [{"t": 3, "text": "Welcome back everyone."},
                         {"t": 95, "text": "I think Nvidia is going to 300 dollars by the end of the year."}],
            "video_preds": [{"ticker": "NVDA", "direction": "bullish", "price_target": 300,
                             "timeframe_days": 280, "timeframe_category": "macro_thesis",
                             "conviction_level": "moderate",
                             "verbatim_quote": "I think Nvidia is going to 300 dollars by the end of the year."}],
            "text_preds": [],
            "usage": [{"promptTokensDetails": [{"modality": "VIDEO", "tokenCount": 98 * 600}]}, {}],
        }
        canned["merged"] = g.merge_predictions(canned["video_preds"], [])
        env = {"GEMINI_API_KEY": "k", "GEMINI_READER_MODE": "on", "YOUTUBE_API_KEY": ""}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(g, "read_one", return_value=canned) as ro:
            out = g.run_gemini_reader(self.db, max_videos=2)
        self.assertEqual(ro.call_count, 1)
        self.assertEqual(out["videos"], 1)
        status = self.db.execute(text(
            "SELECT transcript_status FROM youtube_videos WHERE youtube_video_id=:v"),
            {"v": self.VID}).scalar()
        rows = self.db.execute(text(
            "SELECT ticker, direction, generating_model, prediction_date, source_timestamp_seconds "
            "FROM predictions WHERE transcript_video_id=:v"), {"v": self.VID}).fetchall()
        self.assertEqual(status, "ok_inserted", rows)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "NVDA")
        self.assertTrue(rows[0][2].startswith("gemini_reader_v1:"))
        self.assertEqual(rows[0][3].date(), datetime(2026, 3, 4).date())  # upload date, not today
        self.assertEqual(rows[0][4], 95)
        usage = g.load_usage(self.db)
        self.assertEqual(usage["videos"], 1)
        self.assertEqual(usage["video_seconds"], 600)

    def test_failure_returns_video_to_queue(self):
        from sqlalchemy import text
        env = {"GEMINI_API_KEY": "k", "GEMINI_READER_MODE": "on", "YOUTUBE_API_KEY": ""}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(g, "read_one", side_effect=RuntimeError("boom")):
            g.run_gemini_reader(self.db, max_videos=1)
        status = self.db.execute(text(
            "SELECT transcript_status FROM youtube_videos WHERE youtube_video_id=:v"),
            {"v": self.VID}).scalar()
        self.assertEqual(status, "classifier_error")
        self.assertIn(self.VID, g.load_usage(self.db)["failed_ids"])
        # next run skips it today instead of burning quota again
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(g, "read_one", side_effect=RuntimeError("boom")) as ro:
            g.run_gemini_reader(self.db, max_videos=1)
        self.assertEqual(ro.call_count, 0)

    def test_quota_stops_for_the_day(self):
        env = {"GEMINI_API_KEY": "k", "GEMINI_READER_MODE": "on", "YOUTUBE_API_KEY": ""}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(g, "read_one", side_effect=g.QuotaExhausted("per day")):
            g.run_gemini_reader(self.db, max_videos=1)
        self.assertTrue(g.load_usage(self.db)["exhausted"])
        with mock.patch.dict(os.environ, env), mock.patch.object(g, "read_one") as ro:
            out = g.run_gemini_reader(self.db, max_videos=1)
        self.assertEqual(out["skipped"], "exhausted")
        self.assertEqual(ro.call_count, 0)


if __name__ == "__main__":
    unittest.main()


def test_cut_off_transcript_is_flagged_not_no_calls():
    from jobs import gemini_video_reader as g
    seg = lambda n: {"t": 0, "text": " ".join(["w"] * n)}
    # 10-minute video, 300 words = 30 wpm -> cut off
    assert g.transcript_cut_off({"segments": [seg(300)]}, 600, 110)
    # 10-minute video, 1,500 words = 150 wpm -> fine
    assert not g.transcript_cut_off({"segments": [seg(1500)]}, 600, 110)
    # unknown length, or calls-only fallback: never flagged
    assert not g.transcript_cut_off({"segments": [seg(10)]}, None, 110)
    assert not g.transcript_cut_off({"segments": [], "quotes_only": True}, 600, 110)
