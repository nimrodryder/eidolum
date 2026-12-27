"""x_scout actor handling: a dead actor must fail the run, and any search
actor's input shape can be given by env (kaitoeasyapi's actor was
discontinued 2026-12-18 and runs kept "succeeding" with 0 tweets)."""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

import x_scout  # noqa: E402


def _resp(code, data=None, text=""):
    r = MagicMock()
    r.status_code = code
    r.text = text
    r.json.return_value = {"data": data or {}}
    return r


class SearchInputTest(unittest.TestCase):
    def test_template_filled(self):
        tpl = '{"searchTerms": ["{query}"], "maxItems": "{max}", "sort": "Latest", "x": {"q": "{query}"}}'
        got = x_scout.search_input("from:abc since:2026-12-01", 20, tpl)
        self.assertEqual(got, {"searchTerms": ["from:abc since:2026-12-01"], "maxItems": 20,
                               "sort": "Latest", "x": {"q": "from:abc since:2026-12-01"}})

    def test_ingest_payload_uses_template(self):
        tpl = '{"query": "{query}", "limit": "{max}"}'
        with patch.object(x_scout, "SEARCH_ACTOR", True), patch.object(x_scout, "SEARCH_INPUT", tpl), \
                patch.object(x_scout, "SKIP_REPLIES", True):
            got = x_scout.ingest_payload("abc", {"last_ingested": "2026-12-20T05:00:00+00:00"})
        self.assertEqual(got, {"query": "from:abc since:2026-12-19 -filter:replies",
                               "limit": x_scout.INGEST_DEPTH})

    def test_default_shape_unchanged(self):
        with patch.object(x_scout, "SEARCH_ACTOR", True), patch.object(x_scout, "SEARCH_INPUT", ""), \
                patch.object(x_scout, "SKIP_REPLIES", False):
            got = x_scout.ingest_payload("abc", {"last_ingested": "2026-12-20T05:00:00+00:00"})
        self.assertEqual(got["queryType"], "Latest")
        self.assertEqual(got["searchTerms"], ["from:abc since:2026-12-19"])


class XquikInputTest(unittest.TestCase):
    def test_server_and_wrapper_template_gives_tested_input(self):
        from jobs import server_collectors as sc
        got = x_scout.search_input("from:echoanalysis since:2026-12-14 -filter:replies", 20, sc.XQUIK_INPUT)
        # the shape that worked on the PC test run 2026-12-21 (depth per account)
        self.assertEqual(got, {"searchTerms": ["from:echoanalysis since:2026-12-14 -filter:replies"],
                               "queryType": "Latest", "maxItems": 20, "maxItemsPerTarget": 20,
                               "inputStatus": False})
        wrapper = (BACKEND.parent / "ops" / "x_scout_daily.sh").read_text()
        self.assertIn(sc.XQUIK_INPUT, wrapper.replace("\\\n", ""))
        self.assertEqual(sc.X_SCOUT_ENV["X_SCOUT_ACTOR"], "xquik~x-tweet-scraper")
        self.assertIn("X_SCOUT_ACTOR=xquik~x-tweet-scraper", wrapper)

    def test_input_status_row_is_dropped(self):
        self.assertTrue(x_scout.is_placeholder({"type": "Input status", "input": "from:x"}))
        self.assertFalse(x_scout.is_placeholder({"id": "2135004866179440890", "text": "$CELH"}))


class ActorBrokenTest(unittest.TestCase):
    def setUp(self):
        x_scout.RUN_STATS.update(tried=0, succeeded=0, failed=0, last_error="", items=0)
        self.state = {"spend": {}}
        self.p = [patch.object(x_scout, "real_guard_ok", return_value=True),
                  patch.object(x_scout, "spent_today", return_value=0.0),
                  patch.object(x_scout, "add_spend"), patch.object(x_scout, "save_json"),
                  patch.object(x_scout.time, "sleep")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_failed_runs_mark_broken(self):
        failed = {"id": "r1", "status": "FAILED", "usageTotalUsd": 0,
                  "statusMessage": "This Actor has been permanently discontinued (410 Gone)"}
        with patch.object(x_scout.httpx, "post", return_value=_resp(201, {"id": "r1"})), \
                patch.object(x_scout.httpx, "get", return_value=_resp(200, failed)):
            items, _ = x_scout.apify_run({"q": 1}, 10, self.state)
            x_scout.apify_run({"q": 1}, 10, self.state)
        self.assertEqual(items, [])
        self.assertTrue(x_scout.actor_broken())
        self.assertIn("410", x_scout.RUN_STATS["last_error"])

    def test_start_error_counts(self):
        with patch.object(x_scout.httpx, "post", return_value=_resp(404, text="not found")):
            x_scout.apify_run({"q": 1}, 10, self.state)
        self.assertTrue(x_scout.actor_broken())

    def test_one_success_is_not_broken(self):
        ok = {"id": "r1", "status": "SUCCEEDED", "usageTotalUsd": 0.001, "defaultDatasetId": "d"}
        bad = {"id": "r2", "status": "FAILED", "usageTotalUsd": 0}
        gets = [_resp(200, ok), MagicMock(json=MagicMock(return_value=[{"id": "1"}])), _resp(200, bad)]
        with patch.object(x_scout.httpx, "post", return_value=_resp(201, {"id": "r"})), \
                patch.object(x_scout.httpx, "get", side_effect=gets):
            items, _ = x_scout.apify_run({"q": 1}, 10, self.state)
            x_scout.apify_run({"q": 1}, 10, self.state)
        self.assertEqual(items, [{"id": "1"}])
        self.assertFalse(x_scout.actor_broken())

    def test_no_runs_is_not_broken(self):
        self.assertFalse(x_scout.actor_broken())

    def test_paid_plan_message_counts_as_failed(self):
        # xquik from 2026-12-24: SUCCEEDED, 0 items, "requires a paid Apify plan"
        blocked = {"id": "r1", "status": "SUCCEEDED", "usageTotalUsd": 0.0001, "defaultDatasetId": "d",
                   "statusMessage": "This Actor requires a paid Apify plan. This run returned no results."}
        with patch.object(x_scout.httpx, "post", return_value=_resp(201, {"id": "r1"})), \
                patch.object(x_scout.httpx, "get", return_value=_resp(200, blocked)):
            items, _ = x_scout.apify_run({"q": 1}, 10, self.state)
        self.assertEqual(items, [])
        self.assertEqual(x_scout._LAST_RUN["status"], "PLAN_BLOCKED")   # account not marked scanned
        self.assertTrue(x_scout.actor_broken())
        self.assertIn("paid", x_scout.RUN_STATS["last_error"])

    def test_many_empty_successes_count_as_broken(self):
        x_scout.RUN_STATS.update(tried=12, succeeded=12, items=0)
        self.assertTrue(x_scout.actor_broken())
        x_scout.RUN_STATS.update(tried=12, succeeded=12, items=3)
        self.assertFalse(x_scout.actor_broken())
        x_scout.RUN_STATS.update(tried=3, succeeded=3, items=0, last_error="")
        self.assertFalse(x_scout.actor_broken())   # a few quiet accounts are normal


if __name__ == "__main__":
    unittest.main()
