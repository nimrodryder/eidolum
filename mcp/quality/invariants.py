"""Rules every tool answer must satisfy, whatever the data.

Used two ways: on the test fixtures in CI (tests/test_quality.py) and on real
answers from api.eidolum.com in the weekly live check (scripts/live_check.py).
Plain Python, no AI model involved.
"""

from __future__ import annotations

import re
from typing import Any

from eidolum_mcp import evidence, proof, shape

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ADVICE = re.compile(r"\b(you should (buy|sell)|buy now|sell now|strong buy|price target)\b", re.I)
_DATE_KEYS = ("_date", "updated_through")


def problems(answer: Any, whole: bool = False) -> list[str]:
    """Every rule the answer breaks, as plain sentences. Empty list = all good.

    ``whole`` = this is a complete tool answer (not a piece of one), so it
    must also say when it was built (as_of)."""
    found: list[str] = []
    try:
        shape.assert_safe(answer)
    except shape.UnsafeOutput as e:
        found.append(f"Shares something it must not: {e}")
    _walk(answer, "$", found)
    _proof_rules(answer, found, whole)
    return found


def _proof_rules(answer: Any, found: list[str], whole: bool) -> None:
    """The proof every answer carries (proof.py): a time it was built, a seal
    phrase on every listed call, and the seal note. Two ways to find a call:
    by its call link (what the seal lookup uses) and, independently, any
    object with both call_date and direction, so a call row without a link
    cannot slip past both."""
    if not isinstance(answer, dict):
        return
    if whole and not isinstance(answer.get("as_of"), str):
        found.append("$: no as_of (when the answer was built)")
    rows = proof.call_rows(answer)
    if rows and answer.get("seal_note") != proof.SEAL_NOTE:
        found.append(f"$: lists {len(rows)} call(s) but has no seal_note")
    for row, pid in rows:
        where = f"call {pid}"
        seal = row.get("seal")
        if seal is None:
            if answer.get("seal_note"):
                found.append(f"{where}: no seal")
            continue
        m = proof.SEAL_PHRASE_RE.match(seal) if isinstance(seal, str) else None
        if not m:
            found.append(f"{where}: seal '{seal}' is not one of the seal phrases")
            continue
        on = m.group(1) or m.group(2)
        if on and on < proof.SEAL_START.isoformat():
            found.append(f"{where}: sealed on {on}, before sealing began on {proof.SEAL_START}")
    if answer.get("seal_note"):
        for where, node in _call_like(answer, "$"):
            if "seal" in node:
                continue
            if "call_id" not in node and re.search(_NO_ID_YET, where):
                continue  # the API does not send these calls' ids yet (QUALITY.md says so)
            found.append(f"{where}: a call (call_date + direction) with no seal")
    if re.search(r"\block(ed|s)?\b", _texts(answer), re.I):
        found.append("$: says 'locked'; a call is 'sealed' or 'corrected'")


# The two places whose calls carry no seal while the API sends no call id
# for them (backend change in PR 158): a stock's top-ranked open calls and a
# top-calls row's call.
_NO_ID_YET = r"(\.top_ranked_forecasters_now\.calls\[\d+\]$|\.their_call$)"


def _call_like(node: Any, path: str) -> list[tuple[str, dict]]:
    """Every object with both call_date and direction: a call, whatever its key."""
    out: list[tuple[str, dict]] = []
    if isinstance(node, dict):
        if "call_date" in node and "direction" in node:
            out.append((path, node))
        for k, v in node.items():
            out.extend(_call_like(v, f"{path}.{k}"))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out.extend(_call_like(v, f"{path}[{i}]"))
    return out


def _texts(node: Any) -> str:
    """Every string value in an answer (not its keys), joined."""
    if isinstance(node, dict):
        return " ".join(_texts(v) for v in node.values())
    if isinstance(node, list):
        return " ".join(_texts(v) for v in node)
    return node if isinstance(node, str) else ""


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
