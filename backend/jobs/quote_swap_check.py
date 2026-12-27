"""Keep a YouTube call's quote and its second together (2026-12-27).

The representativeness guard may replace the reader's quote with another
sentence from up to 90 seconds around the call ("grounded quote"). Before
this check the second, method and confidence that had been found for the
ORIGINAL quote were kept, so a row could show a sentence spoken a minute
away from its stored second, with word_level / 1.000 beside it. Found on
prediction 785826 (Gareth Soloway): stored second 4:12 is where he says the
S&P goes to 7,500-7,600; the swapped-in sentence "I personally still think
the markets have more upside" was said at 2:56.

``checked_swap`` decides whether a proposed replacement may be stored:
  - the new quote is placed in time again with the same matcher;
  - it must land within MAX_SHIFT_SEC of the original second;
  - it must keep every number of the original quote that names the target
    (a swap may not turn "75 to 7600" into "more upside");
When it passes, the second, method and confidence of the NEW match are
stored with it. Otherwise the original quote and its timing stay.
QUOTE_SWAP_CHECK=off restores the old behaviour (swap, timing untouched).
"""
from __future__ import annotations

import os
import re

MAX_SHIFT_SEC = 20
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def enabled() -> bool:
    return (os.environ.get("QUOTE_SWAP_CHECK") or "on").strip().lower() != "off"


def _numbers(text: str) -> set[float]:
    out = set()
    for m in _NUM_RE.findall(text or ""):
        try:
            out.add(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def _target_numbers(quote: str, target) -> set[float]:
    """Numbers in the quote that stand for the target: the target itself, or
    any number from which the target can be read ("75 to 7600" -> 7600, and
    the shorthand 75 that means 7,500)."""
    if target is None:
        return set()
    try:
        t = float(target)
    except (TypeError, ValueError):
        return set()
    if t <= 0:
        return set()
    keep = set()
    for n in _numbers(quote):
        if n <= 0:
            continue
        if abs(n - t) / t < 0.02:
            keep.add(n)
        else:
            for k in (10, 100, 1000):      # spoken shorthand: "75" for 7,500
                if abs(n * k - t) / t < 0.05:
                    keep.add(n)
    return keep


def checked_swap(ts_fields: dict, new_quote: str | None, transcript_data: dict | None,
                 target_price=None, matcher=None) -> tuple[dict, str]:
    """(fields to store, reason). The fields are ``ts_fields`` unchanged when
    the swap is refused, or a copy carrying the new quote and its own timing."""
    if not new_quote or not isinstance(new_quote, str) or not new_quote.strip():
        return ts_fields, "no_swap"
    old_quote = ts_fields.get("source_verbatim_quote") or ""
    if new_quote.strip() == old_quote.strip():
        return ts_fields, "same_quote"
    if not enabled():
        return {**ts_fields, "source_verbatim_quote": new_quote[:2000]}, "check_off"
    old_sec = ts_fields.get("source_timestamp_seconds")
    if old_sec is None or not transcript_data:
        # nothing to compare with: a quote without a second is linked to the
        # video only, so the swap cannot misplace it
        return {**ts_fields, "source_verbatim_quote": new_quote[:2000]}, "no_second"
    need = _target_numbers(old_quote, target_price)
    if need and not (need & _numbers(new_quote)):
        return ts_fields, "refused_loses_target"
    if matcher is None:
        from jobs.timestamp_matcher import match_quote_to_timestamp as matcher
    sec, method, conf = matcher(new_quote, transcript_data, enable_two_pass=False)
    if sec is None:
        return ts_fields, "refused_not_placed"
    if abs(int(sec) - int(old_sec)) > MAX_SHIFT_SEC:
        return ts_fields, "refused_far"
    return {**ts_fields, "source_verbatim_quote": new_quote[:2000], "source_timestamp_seconds": int(sec),
            "source_timestamp_method": method, "source_timestamp_confidence": float(conf)}, "accepted"
