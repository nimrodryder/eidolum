"""jobs.sector_lookup._normalize_sector must not turn electrical EQUIPMENT
into Utilities (2026-12-10: APH, GEV, HUBB, PLUG, KEYS... were cached as
Utilities in ticker_sectors through this path) and must keep real
utilities, including gas and water, as Utilities."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs.sector_lookup import _normalize_sector  # noqa: E402


class TestNormalizeSector(unittest.TestCase):
    def test_equipment_is_not_utilities(self):
        for raw in ("Electrical Equipment", "ELECTRICAL INDUSTRIAL APPARATUS",
                    "MISCELLANEOUS ELECTRICAL MACHINERY, EQUIPMENT & SUPPLIES",
                    "Electrical Equipment & Parts"):
            with self.subTest(raw=raw):
                self.assertEqual(_normalize_sector(raw), "Industrials")

    def test_electronics_stay_technology(self):
        for raw in ("Electronic Equipment, Instruments & Components", "ELECTRONIC CONNECTORS",
                    "Semiconductors"):
            with self.subTest(raw=raw):
                self.assertEqual(_normalize_sector(raw), "Technology")

    def test_real_utilities(self):
        for raw in ("Utilities", "Electric Utilities", "Gas Utilities", "Water Utilities",
                    "ELECTRIC SERVICES", "ELECTRIC & OTHER SERVICES COMBINED",
                    "NATURAL GAS DISTRIBUTION", "WATER SUPPLY",
                    "COGENERATION SERVICES & SMALL POWER PRODUCERS",
                    "Utilities—Regulated Electric"):
            with self.subTest(raw=raw):
                self.assertEqual(_normalize_sector(raw), "Utilities")

    def test_oil_and_gas_is_energy(self):
        self.assertEqual(_normalize_sector("Oil & Gas E&P"), "Energy")


if __name__ == "__main__":
    unittest.main()
