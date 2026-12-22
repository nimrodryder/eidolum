"""The locked-record jobs run on their own thread (2026-12-22).

On the single 'maintenance' thread they queued behind the 5-minute cache
refreshes and the stat sweep, waited past their misfire grace and were
skipped until the next 6/12 h slot. The worker's scheduler setup is one long
function, so this checks the source."""
import os
import re
import unittest

SRC = open(os.path.join(os.path.dirname(__file__), "..", "worker.py")).read()


def _job_block(job_id):
    m = re.search(r'sched\.add_job\((?:(?!sched\.add_job\().)*?id="%s".*?\n    \)' % job_id, SRC, re.S)
    assert m, job_id
    return m.group(0)


class TestRecordJobsExecutor(unittest.TestCase):
    def test_record_executor_exists(self):
        self.assertIn("'record': APThreadPool(max_workers=1)", SRC)

    def test_record_jobs_use_it(self):
        for job_id in ("lock_record", "anchor_record", "verify_record"):
            block = _job_block(job_id)
            self.assertIn("executor='record'", block, job_id)
            self.assertNotIn("executor='maintenance'", block, job_id)

    def test_nothing_else_uses_it(self):
        self.assertEqual(SRC.count("executor='record'"), 3)


if __name__ == "__main__":
    unittest.main()
