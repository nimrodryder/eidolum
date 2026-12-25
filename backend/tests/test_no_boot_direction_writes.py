"""No startup code may rewrite a stored call's direction (2026-12-25).

The API's startup block "Reclassify hold/neutral predictions" set direction =
'neutral' on every boot without re-scoring: phase 3 turned 3,595 shown Buy/Sell
Wall St calls neutral (read-only check 12-25, PR 223). direction is written
once at insert and is part of the record-seal fingerprint. A fix of stored
directions is a reviewed script with a backup, never boot code.
"""
import os
import re
import unittest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIRECTION_WRITE = re.compile(r"UPDATE\s+predictions\s+SET\s+(?:[^;\"']*?,\s*)?direction\s*=", re.I | re.S)
STARTUP_FILES = ("main.py", "worker.py")


class TestNoBootDirectionWrites(unittest.TestCase):
    def test_startup_files_never_set_direction(self):
        for name in STARTUP_FILES:
            with open(os.path.join(BACKEND, name), encoding="utf-8") as fh:
                src = fh.read()
            lines = [src.count("\n", 0, m.start()) + 1 for m in DIRECTION_WRITE.finditer(src)]
            self.assertEqual(lines, [], f"{name} writes predictions.direction at lines {lines}")

    def test_pattern_catches_the_removed_block(self):
        self.assertTrue(DIRECTION_WRITE.search("UPDATE predictions SET direction = 'neutral' WHERE x"))
        self.assertTrue(DIRECTION_WRITE.search("UPDATE predictions SET outcome=:o, direction=:d WHERE id=:id"))
        self.assertFalse(DIRECTION_WRITE.search("SELECT direction FROM predictions"))


if __name__ == "__main__":
    unittest.main()
