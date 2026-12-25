"""Copying the feed's raw rows to files (scripts/keep_feed_raw_rows.py).

Pins the promises: it never starts the actor (no POST at all), it is off
without EVIDENCE_DIR, every row is written exactly as returned with the
fields the feed job drops, a saved run is never downloaded again, unfinished
runs are left for the next pass and one failing run does not stop the rest.
Mocked HTTP; no network, no database.
"""
import gzip
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import evidence_files as ef
from scripts import keep_feed_raw_rows as kf

ROW = {"action": "target_raised", "analyst": "A. Analyst", "brokerage": "Some Firm",
       "exchange": "NASDAQ", "newRating": "Buy", "priorRating": "Hold", "newTarget": 250,
       "priorTarget": 200, "ratingId": 77, "targetCurrency": "USD", "ticker": "XYZ",
       "extraFieldNobodyReads": "kept too"}
SKIPPED = dict(ROW, ratingId=78, exchange="LON", targetCurrency="GBP")

RUNS = [
    {"id": "runB", "status": "SUCCEEDED", "startedAt": "2026-12-23T14:00:05.000Z",
     "finishedAt": "2026-12-23T14:00:40.000Z", "defaultDatasetId": "dsB", "defaultKeyValueStoreId": "kvB"},
    {"id": "runR", "status": "RUNNING", "startedAt": "2026-12-23T15:00:00.000Z",
     "defaultDatasetId": "dsR", "defaultKeyValueStoreId": "kvR"},
    {"id": "runA", "status": "SUCCEEDED", "startedAt": "2026-12-22T14:00:05.000Z",
     "finishedAt": "2026-12-22T14:00:41.000Z", "defaultDatasetId": "dsA", "defaultKeyValueStoreId": "kvA"},
]


def fake_get(fail_dataset=None):
    calls = []

    def get(url, headers=None, params=None, timeout=None):
        calls.append(url)
        res = MagicMock()
        res.status_code = 200
        if url.endswith("/runs"):
            res.json.return_value = {"data": {"items": RUNS}}
        elif "/datasets/" in url:
            if fail_dataset and f"/datasets/{fail_dataset}/" in url:
                res.raise_for_status.side_effect = RuntimeError("gone")
            res.json.return_value = [ROW, SKIPPED]
        elif "/key-value-stores/" in url:
            res.json.return_value = {"market": "us", "maxItems": 250}
        else:
            raise AssertionError(f"unexpected url {url}")
        return res

    get.calls = calls
    return get


def read_lines(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return [json.loads(x) for x in fh.read().splitlines()]


class KeepRawRows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {ef.ENV_DIR: self.tmp.name, "APIFY_API_TOKEN": "t"})
        env.start()
        self.addCleanup(env.stop)
        self.post = patch.object(kf.httpx, "post", side_effect=AssertionError("must never start the actor"))
        self.post.start()
        self.addCleanup(self.post.stop)
        self.folder = Path(self.tmp.name) / kf.SUBDIR

    def test_off_without_the_folder(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ef.ENV_DIR, None)
            with patch.object(kf.httpx, "get", side_effect=AssertionError("no request when off")):
                self.assertEqual(kf.run()["status"], "off")

    def test_saves_every_row_as_returned_with_a_header(self):
        with patch.object(kf.httpx, "get", fake_get()):
            res = kf.run()
        self.assertEqual([s["run_id"] for s in res["saved"]], ["runB", "runA"])
        self.assertEqual(res["not_finished"], 1)
        files = sorted(p.name for p in self.folder.iterdir())
        self.assertEqual(files, ["20261222T140005_runA.jsonl.gz", "20261223T140005_runB.jsonl.gz"])
        header, first, second = read_lines(self.folder / files[1])
        self.assertTrue(header["_header"])
        self.assertEqual((header["run_id"], header["rows"]), ("runB", 2))
        self.assertEqual(header["input"], {"market": "us", "maxItems": 250})
        self.assertEqual(first, ROW)                      # previous target, rating, analyst, unknown fields
        self.assertEqual(second, SKIPPED)                 # a row the feed job would skip is kept too
        self.assertEqual(len(header["rows_sha256"]), 64)

    def test_a_saved_run_is_never_downloaded_again(self):
        with patch.object(kf.httpx, "get", fake_get()):
            kf.run()
        again = fake_get()
        with patch.object(kf.httpx, "get", again):
            res = kf.run()
        self.assertEqual(res["saved"], [])
        self.assertEqual(res["already"], 2)
        self.assertEqual([u for u in again.calls if "/datasets/" in u], [])

    def test_dry_run_writes_and_downloads_nothing(self):
        g = fake_get()
        with patch.object(kf.httpx, "get", g):
            res = kf.run(dry_run=True)
        self.assertEqual(len(res["saved"]), 2)
        self.assertFalse(self.folder.exists())
        self.assertEqual(len(g.calls), 1)                 # the run list only

    def test_one_failing_run_does_not_stop_the_others(self):
        with patch.object(kf.httpx, "get", fake_get(fail_dataset="dsB")):
            res = kf.run()
        self.assertEqual([f["run_id"] for f in res["failed"]], ["runB"])
        self.assertEqual([s["run_id"] for s in res["saved"]], ["runA"])
        self.assertEqual([p.name for p in self.folder.iterdir()], ["20261222T140005_runA.jsonl.gz"])

    def test_a_run_that_returned_as_many_rows_as_allowed_is_flagged(self):
        self.assertTrue(kf.hit_row_cap([ROW, SKIPPED], {"maxItems": 2}))
        self.assertFalse(kf.hit_row_cap([ROW], {"maxItems": 2}))
        self.assertFalse(kf.hit_row_cap([ROW], None))
        self.assertFalse(kf.hit_row_cap([ROW], {"maxItems": "many"}))
        with patch.object(kf.httpx, "get", fake_get()):       # 2 rows, cap 250: not flagged
            res = kf.run()
        self.assertEqual(res["hit_row_cap"], [])
        header = read_lines(sorted(self.folder.iterdir())[0])[0]
        self.assertIs(header["hit_row_cap"], False)

    def test_main_reports_an_error_without_raising(self):
        with patch.object(kf.httpx, "get", side_effect=RuntimeError("network down")):
            self.assertEqual(kf.main([]), 1)


if __name__ == "__main__":
    unittest.main()
