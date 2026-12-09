"""Regression tests for the 2026-12-09 sector fix.

The bare ("electric", "Utilities") substring rule matched electrical
EQUIPMENT strings, so equipment makers (AEIS, IPGP, LASR, ...) were
stamped Utilities. Some SIC strings also fell through to Unknown and
leaked as raw uppercase labels on the leaderboard.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.sector import canonical_sector, display_sector


class TestElectricalEquipmentIsNotUtilities(unittest.TestCase):
    def test_equipment_strings_are_industrials(self):
        for raw in (
            "ELECTRICAL INDUSTRIAL APPARATUS",
            "MISC ELECTRICAL MACHINERY, EQUIPMENT & SUPPLIES",
            "ELECTRIC LIGHTING & WIRING EQUIPMENT",
            "ELECTRICAL WORK",
            "Electrical Equipment & Parts",
            "Heavy Electrical Equipment",
            "Electrical Components & Equipment",
        ):
            self.assertEqual(canonical_sector(raw), "Industrials", raw)

    def test_real_utilities_stay_utilities(self):
        for raw in (
            "ELECTRIC SERVICES",
            "ELECTRIC & OTHER SERVICES COMBINED",
            "Utilities - Regulated Electric",
            "Utilities—Renewable",
            "Electric Utilities",
            "Independent Power Producers",
            "COGENERATION SERVICES & SMALL POWER PRODUCERS",
            "NATURAL GAS DISTRIBUTION",
            "Utilities",
        ):
            self.assertEqual(canonical_sector(raw), "Utilities", raw)

    def test_medical_electro_still_healthcare(self):
        self.assertEqual(
            canonical_sector("ELECTROMEDICAL & ELECTROTHERAPEUTIC APPARATUS"),
            "Healthcare")

    def test_former_unknown_sic_strings_now_mapped(self):
        self.assertEqual(display_sector("AIRCRAFT ENGINES & ENGINE PARTS"), "Industrials")
        self.assertEqual(display_sector("Scientific & Technical Instruments"), "Technology")
        self.assertEqual(display_sector("HOUSEHOLD AUDIO & VIDEO EQUIPMENT"), "Technology")
        self.assertEqual(display_sector("PRINTED CIRCUIT BOARDS"), "Technology")
        self.assertEqual(display_sector("TELEPHONE & TELEGRAPH APPARATUS"), "Technology")


class TestOverrides(unittest.TestCase):
    def test_semi_equipment_overrides(self):
        from jobs.sector_lookup import get_sector
        for t in ("AEIS", "IPGP", "LASR"):
            self.assertEqual(get_sector(t, db=None), "Technology", t)


class TestLeaderboardSectorStrengths(unittest.TestCase):
    def test_raw_labels_are_folded_into_display_buckets(self):
        from routers import leaderboard as lb
        db = MagicMock()
        db.execute.return_value.fetchall.return_value = [
            # fid, raw ts.sector, total, score
            (7, "AIRCRAFT ENGINES & ENGINE PARTS", 2, 2.0),
            (7, "Industrials", 2, 1.0),
            (7, "ELECTRICAL INDUSTRIAL APPARATUS", 4, 1.0),
            (7, "SEMICONDUCTORS & RELATED DEVICES", 10, 6.0),
            (7, "gibberish", 9, 9.0),
        ]
        results = [{"id": 7}]
        lb._enrich_sector_strengths(results, db)
        got = results[0]["sector_strengths"]
        self.assertEqual([g["sector"] for g in got], ["Technology", "Industrials"])
        ind = got[1]
        self.assertEqual(ind["count"], 8)
        self.assertEqual(ind["accuracy"], 50.0)
        for g in got:
            self.assertEqual(set(g), {"sector", "accuracy", "count"})


if __name__ == "__main__":
    unittest.main()
