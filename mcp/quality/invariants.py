"""Rules every tool answer must satisfy, whatever the data.

Used two ways: on the test fixtures in CI (tests/test_quality.py) and on real
answers from api.eidolum.com in the weekly live check (scripts/live_check.py).
Plain Python, no AI model involved.
"""

from __future__ import annotations

import re
from typing import Any

from eidolum_mcp import evidence, shape

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ADVICE = re.compile(r"\b(you should (buy|sell)|buy now|sell now|strong buy|price target)\b", re.I)
_DATE_KEYS = ("_date", "updated_through")


def problems(answer: Any) -> list[str]:
    """Every rule the answer breaks, as plain sentences. Empty list = all good."""
    found: list[str] = []
    try:
        shape.assert_safe(answer)
    except shape.UnsafeOutput as e:
        found.append(f"Shares something it must not: {e}")
    _walk(answer, "$", found)
    return found


def _walk(node: Any, path: str, found: list[str]) -> None:
    if isinstance(node, list):
        for i, v in enumerate(node):
            _walk(v, f"{path}[{i}]", found)
        return
    if not isinstance(node, dict):
        return

    counts = [node.get(k) for k in ("right", "close", "wrong")]
    total = node.get("scored_calls", node.get("calls_checked"))
    if all(isinstance(c, int) for c in counts) and isinstance(total, int):
        right, close, wrong = counts
        if right + close + wrong != total:
            found.append(f"{path}: right + close + wrong = {right + close + wrong}, but it says {total} calls")
        acc = node.get("accuracy_pct")
        if total and isinstance(acc, (int, float)):
            expect = evidence._round1((right + close / 2) / total * 100)
            if abs(acc - expect) > 0.11:
                found.append(f"{path}: accuracy {acc}% does not match its counts ({expect}%)")
        # A row with a whole-record verdict ("proven", "not_proven", "weak")
        # carries that instead of a small-sample note (Nimrod, 2026-12-16: one
        # verdict, no "small sample" hedging; PR 142 dropped the notes there).
        warned = (node.get("sample_warning") or node.get("sample_warnings")
                  or node.get("record") in shape.VERDICTS)
        # A record on one stock is judged on the stock thresholds (5 / 10).
        one_stock = ".on_this_stock" in path
        small = evidence.STOCK_SMALL_SAMPLE if one_stock else evidence.SMALL_SAMPLE
        if "scored_calls" in node and "accuracy_pct" in node and total < small and not warned:
            found.append(f"{path}: {total} calls with no small-sample warning")
        if one_stock and 0 < total < evidence.STOCK_VERY_SMALL_SAMPLE and "accuracy_pct" in node:
            found.append(f"{path}: a percentage on {total} calls (counts only under 5)")

    for key, value in node.items():
        here = f"{path}.{key}"
        # A return, or how far a stock lagged the index, can be negative or above 100.
        if key.endswith("_pct") and isinstance(value, (int, float)) and "return" not in key and "_lag_" not in key:
            if not 0 <= value <= 100:
                found.append(f"{here}: {value} is not a percentage between 0 and 100")
        if isinstance(value, str):
            if key.endswith(_DATE_KEYS) and not _DAY.match(value):
                found.append(f"{here}: '{value}' is not a plain date")
            if key == "summary" and _ADVICE.search(value):
                found.append(f"{here}: reads like advice")
            if key == "eidolum_url" and not value.startswith("https://www.eidolum.com/"):
                found.append(f"{here}: link does not point to eidolum.com")
        _walk(value, here, found)
