"""The StockTwits job stays off unless STOCKTWITS_ENABLED=1 (2026-12-11).

Each run costs about $0.10 of the free Apify credit and it ran on every
worker start. The worker's scheduler setup is one long function, so this
checks the source: the job is only added inside the switch."""
import os
import re
import unittest

SRC = open(os.path.join(os.path.dirname(__file__), "..", "worker.py")).read()


class TestStockTwitsOff(unittest.TestCase):
    def test_job_is_added_only_behind_the_switch(self):
        adds = [m.start() for m in re.finditer(r'id="stocktwits_scraper"', SRC)]
        self.assertEqual(len(adds), 1)
        guard = SRC.rfind('if os.getenv("STOCKTWITS_ENABLED", "").strip() == "1":', 0, adds[0])
        self.assertGreater(guard, 0)
        # Nothing at the guard's indent level between the guard and the add.
        between = SRC[guard:adds[0]].splitlines()[1:]
        self.assertTrue(all(l.startswith("        ") or not l.strip() for l in between))


if __name__ == "__main__":
    unittest.main()
