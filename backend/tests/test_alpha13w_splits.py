"""13-week table: splits inside the window (services/alpha13w_splits)."""
import os
import unittest
from datetime import date

from services.alpha13w_splits import adjust_exit, values, window_jumps

E, X = date(2026, 8, 3), date(2026, 11, 2)


def test_no_jump_keeps_the_close():
    assert adjust_exit(E, X, 50.0, [], []) == (50.0, "none")
    # a jump outside the window does not count
    assert adjust_exit(E, X, 50.0, [(date(2026, 12, 1), 0.5)], []) == (50.0, "none")
    assert adjust_exit(E, X, 50.0, [(E, 0.5)], []) == (50.0, "none")  # on the entry day itself


def test_listed_split_puts_the_exit_back_at_the_entry_scale():
    x, st = adjust_exit(E, X, 25.0, [(date(2026, 10, 1), 0.5)], [(date(2026, 10, 2), 2.0)])
    assert st == "split" and abs(x - 50.0) < 1e-9


def test_reverse_split_listed():
    x, st = adjust_exit(E, X, 100.0, [(date(2026, 9, 1), 10.0)], [(date(2026, 9, 1), 0.1)])
    assert st == "split" and abs(x - 10.0) < 1e-9


def test_unlisted_big_rise_is_a_real_move():
    # rule v4 (Yahoo check 2026-12-27): only the split table's own splits are taken out
    assert adjust_exit(E, X, 6.25, [(date(2026, 9, 1), 15.0)], []) == (6.25, "none")


def test_stretch_at_another_scale_is_left_as_is():
    # a listed split next to another lasting big move: the raw reading stands
    jumps = [(date(2026, 10, 1), 0.5)]
    assert adjust_exit(E, X, 25.0, jumps, [(date(2026, 10, 1), 2.0)], [date(2026, 9, 15)]) == (25.0, "none")
    # jumps both ways (x6 then /6, MCD.BA-like): left as is
    jumps = [(date(2026, 9, 1), 6.0), (date(2026, 9, 8), 1 / 6.0)]
    assert adjust_exit(E, X, 25.0, jumps, [(date(2026, 9, 1), 1 / 6.0)]) == (25.0, "none")


def test_unlisted_drop_is_a_real_move():
    # biotech-style -50% that lasts: kept, no row taken away
    assert adjust_exit(E, X, 9.5, [(date(2026, 10, 1), 0.5)], []) == (9.5, "none")
    # listed far from the jump day = not listed
    assert adjust_exit(E, X, 25.0, [(date(2026, 10, 1), 0.5)], [(date(2026, 10, 20), 2.0)]) == (25.0, "none")
    # an unlisted 3x rise is kept too
    assert adjust_exit(E, X, 31.0, [(date(2026, 10, 1), 3.0)], []) == (31.0, "none")


def test_mixed_jumps_take_out_only_the_split():
    jumps = [(date(2026, 9, 1), 0.5), (date(2026, 10, 1), 0.25)]
    x, st = adjust_exit(E, X, 5.0, jumps, [(date(2026, 9, 1), 2.0)])
    assert st == "split" and abs(x - 10.0) < 1e-9


def test_window_jumps_bounds():
    j = [(date(2026, 8, 3), 0.5), (date(2026, 8, 4), 0.5), (date(2026, 11, 2), 0.5), (date(2026, 11, 3), 0.5)]
    assert window_jumps(j, E, X) == [(date(2026, 8, 4), 0.5), (date(2026, 11, 2), 0.5)]


def test_values_match_the_job_formula_and_bounds():
    # bullish: +10% stock vs +5% SPY = +5.00 alpha
    assert values(1, 100, 110, 400, 420) == (5.0, 10.0, 5.0)
    # bearish flips the sign of the excess
    assert values(-1, 100, 110, 400, 420) == (-5.0, 10.0, 5.0)
    # stock return beyond +200% is out of bounds
    assert values(1, 10, 31, 400, 400) is None
    assert values(1, 10, 30, 400, 400) == (200.0, 200.0, 0.0)
    # half away from zero like Postgres ROUND(numeric, 2)
    assert values(1, 100, 100.125, 100, 100)[1] == 0.13
    assert values(1, 0, 10, 400, 400) is None and values(1, 10, None, 400, 400) is None


def test_candidates_sql_is_the_fill_without_insert_or_bounds():
    from jobs.refresh_alpha_13w import _candidates_sql, _FILL_SQL
    s = _candidates_sql()
    assert s.lstrip().startswith("SELECT c.id")
    assert "INSERT" not in s and "ON CONFLICT" not in s and "ABS(x.close" not in s
    assert s.count("JOIN LATERAL") == _FILL_SQL.count("JOIN LATERAL") == 4
    assert "AND p.id = ANY(:ids)" in _candidates_sql(ids=True)
    # the job's eligibility rules are carried over unchanged
    for rule in ("rechecking%", "COALESCE(p.sector, '') <> 'Crypto'", "NOT EXISTS"):
        assert rule in s


class ApplyComparesOnlyRowsThatChange(unittest.TestCase):
    """2026-12-27: one new 13-week row (action 'same') arrived between plan and
    apply and the whole-file check stopped an approved run. Apply compares
    the update/remove rows only."""

    def _plan(self, tmp, rows):
        import csv as _csv
        p = os.path.join(tmp, f"plan{len(os.listdir(tmp))}.csv")
        with open(p, "w", newline="") as f:
            w = _csv.writer(f, lineterminator="\n")
            w.writerow(["prediction_id", "action", "new_alpha"])
            w.writerows(rows)
        return p

    def test_new_same_row_is_ignored_and_changed_update_is_caught(self):
        import tempfile
        from scripts.alpha13w_split_fix_2026_12 import change_rows
        with tempfile.TemporaryDirectory() as tmp:
            base = self._plan(tmp, [[1, "update", "5.0"], [2, "same", ""]])
            more = self._plan(tmp, [[1, "update", "5.0"], [2, "same", ""], [3, "same", ""]])
            moved = self._plan(tmp, [[1, "update", "6.0"], [2, "same", ""]])
            self.assertEqual(change_rows(base), change_rows(more))
            self.assertNotEqual(change_rows(base), change_rows(moved))
