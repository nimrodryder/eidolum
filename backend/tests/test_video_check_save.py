"""/api/simple/video-check?save=false only reads: the plug-in's lookup never
adds a video to the requested list (its tools are marked read-only)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from starlette.requests import Request  # noqa: E402

from routers import simple_views as sv  # noqa: E402
from services import video_requests  # noqa: E402

VID = "Ab3_dEf-9hI"


def _req():
    return Request({"type": "http", "method": "GET", "path": "/api/simple/video-check",
                    "headers": [], "query_string": b"", "client": ("1.2.3.4", 1)})


class TestSaveSwitch(unittest.TestCase):
    def run_check(self, status, save):
        with mock.patch.object(sv, "_cached", return_value={"status": status}), \
             mock.patch.object(video_requests, "record", return_value=True) as rec, \
             mock.patch.object(video_requests, "forget") as forget:
            out = sv.get_video_check.__wrapped__(_req(), url=VID, save=save, db=object())
        return out, rec, forget

    def test_default_still_saves_an_unknown_video(self):
        out, rec, _ = self.run_check("not_tracked", True)
        rec.assert_called_once()
        self.assertTrue(out.get("requested"))

    def test_save_false_never_touches_the_list(self):
        out, rec, forget = self.run_check("not_tracked", False)
        rec.assert_not_called()
        self.assertNotIn("requested", out)
        out, rec, forget = self.run_check("found", False)
        forget.assert_not_called()


if __name__ == "__main__":
    unittest.main()
