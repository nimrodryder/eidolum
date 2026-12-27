"""Index-level targets converted to the fund's price (his decision 2026-12-27)."""
import hashlib
import os
import sys
import unittest
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import index_level as il  # noqa: E402


class TestTable(unittest.TestCase):
    def test_table_is_the_pc_run(self):
        # the 32 rows the PC run returned (fund year 12 values), sha 7affff2f...
        rows = []
        for fund in ("SPY", "QQQ", "IWM", "DIA"):
            for y, vals in il._RATIO_MILLIONTHS[fund].items():
                rows.append(" ".join([fund, str(y)] + [str(v) for v in vals]))
        self.assertEqual(hashlib.sha256("\n".join(rows).encode()).hexdigest(),
                         "7affff2fa12c8ed76d37c9ac97d98e022f6acc42d1fb583cd065926e5f6b2419")

    def test_ratio_months(self):
        self.assertEqual(il.ratio("SPY", date(2026, 12, 22)), (0.099765, "2026-12"))
        self.assertEqual(il.ratio("SPY", datetime(2027, 3, 1))[1], "2026-12")    # after the table: last month
        self.assertEqual(il.ratio("SPY", date(2018, 5, 1)), (None, "before_table"))
        self.assertEqual(il.ratio("VOO", date(2026, 1, 1)), (None, "no_ratio_for_fund"))


class TestConvert(unittest.TestCase):
    def test_sp_level_on_spy_and_spx(self):
        for tk in ("SPY", "SPX", "$spx", "^GSPC"):
            r = il.convert(tk, 7600, "75 to 7600 on the S&P", date(2026, 12, 22))
            self.assertEqual((r["held"], r["fund"], r["target"]), (False, "SPY", 758.21), tk)

    def test_russell_and_dow(self):
        self.assertEqual(il.convert("IWM", 3000, "Russell to 3,000", date(2025, 3, 1))["target"], 297.6)
        self.assertEqual(il.convert("DIA", 50000, "Dow 50,000", date(2026, 12, 1))["target"], 499.95)

    def test_plain_nasdaq_is_held(self):
        r = il.convert("QQQ", 25000, "where would I expect the Nasdaq to go back to? above 25,000", date(2026, 12, 22))
        self.assertEqual((r["held"], r["reason"]), (True, "nasdaq_composite_or_100_unclear"))
        r = il.convert("QQQ", 25000, "the Nasdaq 100 above 25,000", date(2026, 12, 22))
        self.assertEqual((r["held"], r["fund"]), (False, "QQQ"))

    def test_qqq_level_without_index_name_is_held(self):
        # 785839: "if we break that, we go all the way down to the 20,000 level here."
        r = il.convert("QQQ", 20000, "if we break that, we go all the way down to the 20,000 level here.",
                       date(2026, 12, 22))
        self.assertEqual((r["held"], r["reason"]), (True, "nasdaq_100_not_named"))
        self.assertFalse(il.convert("NDX", 20000, "the 20,000 level", date(2026, 12, 22))["held"])
        self.assertFalse(il.convert("QQQ", 20000, "QQQ, i.e. NDX 20,000", date(2026, 12, 22))["held"])
        self.assertIsNone(il.convert("QQQ", 520, "QQQ to 520", date(2026, 12, 22)))   # a real fund price

    def test_left_alone(self):
        self.assertIsNone(il.convert("SPY", 720, "SPY to 720", date(2026, 1, 1)))      # a real fund price
        self.assertIsNone(il.convert("AAPL", 7600, "x", date(2026, 1, 1)))
        self.assertIsNone(il.convert("ES", 120, "utility stock", date(2026, 1, 1)))    # Eversource
        self.assertIsNone(il.convert("SPY", None, "x", date(2026, 1, 1)))

    def test_held_cases(self):
        self.assertEqual(il.convert("SPX", 2100, "x", date(2016, 1, 1))["reason"], "before_table")
        self.assertEqual(il.convert("VOO", 8000, "x", date(2026, 1, 1))["reason"], "fund_without_ratio")
        self.assertEqual(il.convert("SPX", 200, "earnings might reach below 200", date(2026, 1, 1))["reason"],
                         "target_not_an_index_level")

    def test_index_symbol_without_target_moves_to_fund(self):
        r = il.convert("SPX", None, "more upside", date(2026, 12, 1))
        self.assertEqual((r["held"], r["fund"], r["target"]), (False, "SPY", None))


class TestWired(unittest.TestCase):
    def test_classifier_converts(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "jobs", "youtube_classifier.py")).read()
        self.assertIn("from services.index_level import convert as _convert_index_level", src)
        self.assertIn("ticker = _idx[\"fund\"]", src)
        self.assertIn("INDEX_LEVEL_CONVERT", src)


if __name__ == "__main__":
    unittest.main()


def test_classifier_label_keeps_said_level():
    from jobs.youtube_classifier import _call_label
    idx = {"held": False, "fund": "SPY", "target": 753.23, "level": 7550.0}
    assert ". ".join(_call_label("Gareth Soloway", "bullish", "SPY", 753.23, idx)) == \
        "Gareth Soloway: Bullish on SPY. target $753.23 (said: S&P 500 7,550)"
    assert _call_label("A", "bearish", "AAPL", 150.0, None) == ["A: Bearish on AAPL", "target $150"]
    assert _call_label("A", "bullish", "SPY", None, {"held": True, "level": 7600.0}) == ["A: Bullish on SPY"]
