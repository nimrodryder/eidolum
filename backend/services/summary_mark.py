"""The mark at the end of a call's evaluation_summary must agree with its result.

jobs/historical_evaluator._build_summary ends the sentence with a mark:
"✓" for hit/correct, "~" for near, "✗" for miss/incorrect. The public API
returns the sentence next to the result (routers/forecasters._get_preds).

2026-12-26: the write of plan c2c7f949 (698 Wall St calls given the
direction of their own rating) changed 660 results and left the old
sentence on every row, so 578 rows showed "✓" next to a miss or "✗" next to
a hit. This module is the one place that knows the marks, used by

  * jobs/replay_check: the nightly check counts shown calls whose mark
    contradicts their result (health email line, red above its baseline);
  * scripts/wallst_fix_2026_12_25._write: a plan that changes a result and
    leaves a contradicting sentence is refused before anything is written.
"""
from __future__ import annotations

MARKS = {"✓": ("hit", "correct"), "~": ("near",), "✗": ("miss", "incorrect")}
SCORED = ("hit", "near", "miss", "correct", "incorrect")


def summary_mark(text: str | None) -> str | None:
    """The result mark a summary ends with, or None (no sentence, or a
    sentence another writer made without a mark)."""
    if not text:
        return None
    t = text.rstrip()
    return t[-1] if t and t[-1] in MARKS else None


def mark_conflicts(text: str | None, outcome: str | None) -> bool:
    """True when the summary ends with a mark that says another result."""
    m = summary_mark(text)
    return bool(m) and outcome in SCORED and outcome not in MARKS[m]


def conflict_sql(alias: str = "p") -> str:
    """SQL condition, same rule as mark_conflicts (for counting in the DB)."""
    s = f"RIGHT(RTRIM({alias}.evaluation_summary), 1)"
    o = f"{alias}.outcome"
    return (f"({o} IN ('hit','near','miss','correct','incorrect') AND ("
            f"({s} = '✓' AND {o} NOT IN ('hit','correct')) OR "
            f"({s} = '~' AND {o} <> 'near') OR "
            f"({s} = '✗' AND {o} NOT IN ('miss','incorrect'))))")
