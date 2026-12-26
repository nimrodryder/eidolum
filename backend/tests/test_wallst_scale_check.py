"""Files-only scale check of a direction plan (12-26): a rebuilt entry that the
call's own target contradicts is held; a confirmed split scale is kept."""
import csv
import gzip
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from scripts import wallst_scale_check_2026_12_26 as sc  # noqa: E402


def _change(i, group, before_out, after_out, summary, direction="bullish"):
    return {"id": i, "kind": "direction_rating", "group": group,
            "before": {"direction": "bearish", "outcome": before_out, "actual_return": 1.0},
            "after": {"direction": direction, "outcome": after_out, "actual_return": 1.0,
                      "evaluation_summary": summary}}


class ScaleCheck(unittest.TestCase):
    def test_judge(self):
        self.assertEqual(sc.judge(103, 80.48, 8.05), "held")          # COL 217726: target fits stored
        self.assertEqual(sc.judge(25, 333.2, 16.66), "ours_fits")     # LPI: 1-for-20 split, target fits ours
        self.assertEqual(sc.judge(30, 29, 31), "same_scale")
        # a 1.2-1.5x gap is judged, not passed (Yahoo sample 12-26): WCN 262915 and KRC 279593
        self.assertEqual(sc.judge(41, 25.09, 18.1, "bullish"), "unclear_both")
        self.assertEqual(sc.judge(49, 48.1, 34.36, "bullish"), "unclear_both")
        self.assertEqual(sc.judge(None, 80, 8), "no_target")
        self.assertEqual(sc.judge(10, None, 8), "no_price")
        # side sign first (run7): a Buy with target above ours, below stored -> ours (CLNN 45555)
        self.assertEqual(sc.judge(15, 22.2, 1.11, "bullish"), "ours_fits")
        # target right side of stored, wrong side of ours -> stored (KLAC 31924, 10x entry)
        self.assertEqual(sc.judge(400, 327.86, 3278.7, "bullish"), "held")
        # right side of both: distance decides (COL)
        self.assertEqual(sc.judge(103, 80.48, 8.05, "bullish"), "held")
        # wrong side of both (COR 254242): distance decides
        self.assertEqual(sc.judge(35, 69.46, 694.6, "bullish"), "held")

    def test_summary_prices(self):
        self.assertEqual(sc.summary_prices("Target $103 on COL — entry $8.05, ended at $9.09 +12.9% ✓"), (8.05, 9.09))
        self.assertEqual(sc.summary_prices("Called BULL on X at $1,761.40, stock moved to $3,204.40 (+81.9%) ✓"),
                         (1761.4, 3204.4))

    def test_run(self):
        d = tempfile.mkdtemp()
        changes = [
            _change(1, "main|stored_differs:entry_differs_and_explains", "hit", "hit",
                    "Called BULL on COL at $8.05, stock moved to $9.09 (+12.9%) ✓"),
            _change(2, "main|stored_differs:rule_or_threshold", "near", "miss",
                    "Target $25 on LPI — entry $16.66, ended at $12.24 -26.5% ✗"),
            {"id": 3, "kind": "direction_rating_only", "group": "boot_direction_only",
             "before": {"direction": "neutral"}, "after": {"direction": "bullish"}},
        ]
        with gzip.open(os.path.join(d, "plan_direction.json.gz"), "wt") as fh:
            json.dump({"changes": changes, "alpha13w": []}, fh)
        rows = [
            {"id": 1, "ticker": "COL", "old_direction": "bearish", "new_direction": "bullish", "old_outcome": "hit",
             "hold": "", "target": "103", "entry": "80.48"},
            {"id": 2, "ticker": "LPI", "old_direction": "bearish", "new_direction": "bullish", "old_outcome": "near",
             "hold": "", "target": "25", "entry": "333.2"},
            {"id": 3, "ticker": "K", "old_direction": "neutral", "new_direction": "bullish", "old_outcome": "hit",
             "hold": "", "target": "60", "entry": "61"},
            {"id": 4, "ticker": "Z", "old_direction": "bearish", "new_direction": "bullish", "old_outcome": "hit",
             "hold": "cannot_rebuild:no_bars", "target": "9", "entry": "8"},
            {"id": 5, "ticker": "Y", "old_direction": "bullish", "new_direction": "bullish", "old_outcome": "delisted",
             "hold": "cannot_rebuild:no_price", "target": "9", "entry": "8"},
        ]
        keys = ["id", "ticker", "old_direction", "new_direction", "old_outcome", "hold", "target", "entry", "context"]
        with gzip.open(os.path.join(d, "plan.csv.gz"), "wt", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        out = os.path.join(d, "out")
        res = sc.run(d, out)
        self.assertEqual(open(os.path.join(out, "skip_ids.txt")).read(), "1\n")
        self.assertEqual(res["held_rows"], 1)
        self.assertEqual(res["rows_left_to_write"], 2)
        self.assertEqual(res["outcome_changes_left"], 1)
        self.assertEqual(res["by_group"]["boot_direction_only"], {"direction_only": 1})
        self.assertTrue(os.path.exists(os.path.join(out, "cannot_rebuild_by_forecaster.csv")))
        # a written plan's sentence file (summary fix shape: outcome in before and after) via --plan
        sp = os.path.join(d, "summary_plan.json.gz")
        with gzip.open(sp, "wt") as fh:
            json.dump({"changes": [{"id": 1, "kind": "summary",
                                    "before": {"outcome": "hit", "evaluation_summary": "old"},
                                    "after": {"outcome": "hit", "evaluation_summary":
                                              "Called BULL on COL at $8.05, stock moved to $9.09 (+12.9%) ✓"}}]}, fh)
        res2 = sc.run(d, os.path.join(d, "out2"), plan_path=sp)
        self.assertEqual(res2["held_rows"], 1)
        self.assertEqual(res2["held_outcome_changes"], {"hit>hit": 1})
        # summary-plan shape carries no direction (run6 bug, 12-26): the csv's new_direction must be used.
        # CLNN 45555 shape: Buy, target 15, stored 22.2, ours 1.11 -> ours_fits by side (held by distance alone).
        with gzip.open(os.path.join(d, "plan6.csv.gz"), "wt", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            w.writerows([{"id": 7, "ticker": "CLNN", "old_direction": "bearish", "new_direction": "bullish",
                          "old_outcome": "hit", "hold": "", "target": "15", "entry": "22.2"},
                         {"id": 8, "ticker": "NODIR", "old_direction": "", "new_direction": "",
                          "old_outcome": "hit", "hold": "", "target": "15", "entry": "22.2"}])
        sp6 = os.path.join(d, "summary6.json.gz")
        clnn = {"id": 7, "kind": "summary", "before": {"outcome": "hit", "evaluation_summary": "old"},
                "after": {"outcome": "miss", "evaluation_summary":
                          "Target $15 on CLNN — entry $1.11, ended at $0.40 -64.0% ✗"}}
        with gzip.open(sp6, "wt") as fh:
            json.dump({"changes": [clnn]}, fh)
        res6 = sc.run(d, os.path.join(d, "out6"), plan_path=sp6, csv_path=os.path.join(d, "plan6.csv.gz"))
        self.assertEqual((res6["held_rows"], res6["result"], res6["direction_not_in_plan_rows"]),
                         (0, {"ours_fits": 1}, 1))
        # no target and entries 2x apart: nothing tells the scale -> unclear list (CECO 423599, Yahoo sample)
        with gzip.open(os.path.join(d, "plan8.csv.gz"), "wt", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            w.writerow({"id": 9, "ticker": "CECO", "old_direction": "neutral", "new_direction": "bullish",
                        "old_outcome": "near", "hold": "", "target": "", "entry": "6.91"})
        sp8 = os.path.join(d, "summary8.json.gz")
        with gzip.open(sp8, "wt") as fh:
            json.dump({"changes": [{"id": 9, "before": {"outcome": "near"}, "after": {
                "outcome": "hit", "evaluation_summary": "Called BULL on CECO at $3.60, stock moved to $4.56 (+26.7%) ✓"}}]}, fh)
        res8 = sc.run(d, os.path.join(d, "out8"), plan_path=sp8, csv_path=os.path.join(d, "plan8.csv.gz"))
        self.assertEqual((res8["result"], res8["unclear_scale_rows"], res8["held_rows"]), ({"no_target": 1}, 1, 0))
        self.assertEqual(open(os.path.join(d, "out8", "unclear_scale_ids.txt")).read(), "9\n")
        # a row with no direction anywhere stops the run instead of skipping the side rule
        nodir = dict(clnn, id=8)
        with gzip.open(sp6, "wt") as fh:
            json.dump({"changes": [nodir]}, fh)
        with self.assertRaises(SystemExit):
            sc.run(d, os.path.join(d, "out7"), plan_path=sp6, csv_path=os.path.join(d, "plan6.csv.gz"))
        cb = res["cannot_rebuild"]
        self.assertEqual((cb["rows"], cb["direction_contradicts_rating"], cb["counted_verdict"],
                          cb["counted_and_direction_contradicts"]), (2, 1, 1, 1))


if __name__ == "__main__":
    unittest.main()
