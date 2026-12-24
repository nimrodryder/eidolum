"""Calls are dated by the day the video came out (2026-12-18 fix).

The recovery worker sends youtube_videos.publish_date (a naive TIMESTAMP) as
``datetime.isoformat()``: "2026-02-25T14:30:00", no zone. The old parser
knew only YouTube's "...Z" form, returned None, and the caller fell back to
"now", so every recovered call was dated the moment it was processed.
"""
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import youtube_backfill as bf
from jobs import youtube_channel_monitor as cm


class TestParsePublishDate(unittest.TestCase):
    CASES = {
        "2026-04-09T13:21:18Z": datetime(2026, 4, 9, 13, 21, 18),
        "2026-04-09T13:21:18.250Z": datetime(2026, 4, 9, 13, 21, 18, 250000),
        "2026-04-09T13:21:18+00:00": datetime(2026, 4, 9, 13, 21, 18),
        "2026-04-09T15:21:18+02:00": datetime(2026, 4, 9, 13, 21, 18),
        datetime(2026, 2, 25, 14, 30).isoformat(): datetime(2026, 2, 25, 14, 30),
        datetime(2026, 2, 25, 14, 30, 15, 7).isoformat(): datetime(2026, 2, 25, 14, 30, 15, 7),
        "2026-02-25": datetime(2026, 2, 25),
    }

    def test_every_form_parses_in_both_jobs(self):
        for parse in (cm._parse_publish_date, bf._parse_publish_date):
            for raw, want in self.CASES.items():
                self.assertEqual(parse(raw), want, raw)
            self.assertEqual(parse(datetime(2026, 2, 25, 14, 30)), datetime(2026, 2, 25, 14, 30))
            for bad in ("", None, "not a date", "25/02/2026"):
                self.assertIsNone(parse(bad), bad)


class TestNoDateNoCall(unittest.TestCase):
    def test_monitor_skips_a_video_without_a_date(self):
        with patch.object(cm, "fetch_transcript_with_timestamps") as fetch:
            out = cm._process_one_video(None, "Chan", "UC1", "abc", "t", "", {})
        self.assertEqual(out, (0, 0, "no_publish_date"))
        fetch.assert_not_called()

    def test_backfill_skips_a_video_without_a_date(self):
        with patch.object(bf, "fetch_transcript_with_timestamps") as fetch:
            out = bf._process_one_video(None, "Chan", "UC1", "abc", "t", "garbage")
        self.assertEqual(out, (0, 0, "no_publish_date"))
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
