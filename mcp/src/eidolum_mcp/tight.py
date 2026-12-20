"""The "tight" standing sentences (red team CR4), behind a switch.

Every answer of some tools repeats the same explanation sentences
(how_to_read, how_chosen, record_bar). This file holds the same sentences
edited to about half their length, still inside each answer (not moved to
the tool descriptions). They are used only in the text the model reads
(modeltext.py) and only when EIDOLUM_STANDING_TEXT=tight; the default is the
full sentences. The data (structuredContent) and the card never change.

Kept word for word: the not-advice note (DISCLAIMER is not in this file) and
the close-call rule of accuracy ("a close call as 1/2", "close = 1/2").

Part E compares three variants on the same questions: as is, tight, and the
sentences moved to the descriptions.
"""

from __future__ import annotations

import os
import re
from typing import Any

from . import shape

VARIANTS = ("full", "tight")


def variant() -> str:
    v = os.environ.get("EIDOLUM_STANDING_TEXT", "full").strip().lower()
    return v if v in VARIANTS else "full"


_H = shape.HOW_TO_READ

# Full sentence -> tight sentence.
FIXED: dict[str, str] = {
    _H["accuracy"]: _H["accuracy"],  # the close-call rule stays word for word
    _H["return_vs_sp500"]: (
        "Up calls are measured over 13 weeks: lead with avg_13_week_stock_return_pct (their "
        "stocks' average rise) and avg_13_week_sp500_return_pct (the S&P 500, same days); "
        "avg_13_week_return_above_sp500_pct is the gap. Down-call boards: negative = the stocks "
        "fell. Return boards weight longer records; never call a figure weighted or adjusted."
    ),
    _H["vs_always_saying_up"]: (
        "Their up/down calls next to saying 'up' every time on the same stocks and dates "
        "(stocks rise more often than they fall)."
    ),
    _H["sample_warning"]: "Under 30 calls behind the number: say so with it.",
    _H["still_active"]: (
        "false = no new call in 30+ days, feed running; 'unknown' = the feed paused."
    ),
    _H["record"]: (
        "One verdict per row, on the whole history, the same on every board: 'proven' (30+ "
        "checked calls, right at least half the time, up calls beat the S&P 500 on 30+ calls "
        "over 3 months), 'not_proven' (fewer) or 'weak' (under half right or behind the S&P "
        "500). Filters only set the order (10+ calls in them); card_top = proven only. Say "
        "verdicts plainly, never as a hedge."
    ),
    shape.CHECK_CALL_HOW_TO_READ: (
        "This stock's record matters most but rests on few calls; sector and overall on more. "
        "Say when they differ. None of it says whether the new call will be right."
    ),
    shape.SHOWDOWN_HOW_TO_READ: (
        "Accuracy: right = 1, close = 1/2, wrong = 0 over calls checked in the period. Up "
        "calls vs the S&P 500: 13-week return minus the S&P 500's, averaged (median = middle "
        "call). Direction vs always up: next to saying 'up' every time. Beating the S&P 500: "
        "of those with 10+ up calls. Sources differ and have gaps: compare measures, not "
        "counts. A good record does not make the next call right."
    ),
    shape.DECIDED_SOON_HOW_TO_READ: (
        "Still open; each is checked on its check date. Not a forecast: a good record does not "
        "make this call likelier right, and several callers is not a consensus. 30+ checked "
        "calls first. eidolum_recently_scored shows results after the date."
    ),
    shape.VIDEO_HOW_TO_READ: (
        "Only checkable calls (stock, direction, time frame); the video may say more. 'open' = "
        "not known yet. One video is not skill: use the overall record. A video Eidolum lacks "
        "is saved to a requested list and added later, not right away."
    ),
    shape.WATCHLIST_HOW_TO_READ: (
        "'checked': window ended in the period; 'new_calls': made in it (mostly open). A week "
        "is not skill; eidolum_get_forecaster has the full record."
    ),
    shape.COMPARE_HOW_TO_READ: (
        "Leaderboard rules; a sector limits to its stocks. 'head_to_head' = stocks both "
        "called. A lead needs 10+ calls a side and a clear gap, else too few or about even."
    ),
    shape.PORTFOLIO_HOW_TO_READ: (
        "Per holding: the best checked records on it (10+ calls, or 5+ on a thin stock, "
        "flagged), how their calls ended, and each one's newest call and date. Not a forecast: "
        "Eidolum's test found a good record on a stock does not make the next call likelier "
        "right. No buy / sell / hold, no portfolio score, never 'the experts expect a rise / "
        "fall'. Name holdings with no data; give dates. over_a_year_ago true = no call since, "
        "the record says nothing about now."
    ),
    shape.PROVEN_RECORD: (
        "Proven: whole history, 30+ checked calls, half or more right, up calls beat the "
        "S&P 500 over 3 months."
    ),
    shape.RECENTLY_SCORED_HOW_TO_READ: (
        "Window ended in the period. A week is not skill; eidolum_get_forecaster has the full "
        "record."
    ),
}


def _pattern(template: str, names: tuple[str, ...]) -> re.Pattern[str]:
    p = re.escape(template)
    for n in names:
        p = p.replace(re.escape("{" + n + "}"), f"(?P<{n}>[0-9]+)")
    return re.compile("^" + p + "$")


# Sentences with numbers in them: (pattern of the full one, tight template).
TEMPLATES: list[tuple[re.Pattern[str], str]] = [
    (
        _pattern(shape.TOP_NOW_HOW_TO_READ, ("days",)),
        "Open calls (last {days} days, one per person per stock) of the top-ranked forecasters "
        "(up calls beat the S&P 500 over 13 weeks, last 2 years): what the best checked records "
        "say now, not what to buy. All have a proven record (record_bar): say so once, no "
        "small-sample hedging; it is about the record, never the stock. No stock is a "
        "recommendation, safe or sure to rise / fall; no amounts. Give how many back each "
        "stock, each one's accuracy AND return vs the S&P 500 with call counts, and dates. A "
        "good record does not make the next call right: following top forecasters did not "
        "reliably beat holding the S&P 500 lately (Eidolum's tests). Say what Eidolum does not "
        "track (risk, dividends, valuation, price targets, amounts, day trading).",
    ),
    (
        _pattern(shape.TOP_NOW_HOW_CHOSEN, ("n", "up", "checked", "days")),
        "Top-ranked = the {n} highest on Eidolum's ranking: up calls beat the S&P 500 over 13 "
        "weeks (last 2 years), {up}+ up calls, {checked}+ checked calls, right at least half "
        "the time. Open calls from the last {days} days, one per person per stock; up or down "
        "needs two thirds of them agreeing.",
    ),
    (
        _pattern(shape.TOP_RANKED_HOW_CHOSEN, ("up",)),
        "Top-ranked: up calls beat the S&P 500 over 13 weeks (last 2 years, {up}+ up calls, "
        "right at least half the time); eidolum_top_calls_now lists their records. Their newest "
        "open call on the stock counts. What they say, not a forecast: give how many people "
        "and the dates.",
    ),
]


def short(v: str) -> str | None:
    """The tight form of one standing sentence, or None when ``v`` is not one."""
    if v in FIXED:
        return FIXED[v]
    for pat, tight in TEMPLATES:
        m = pat.match(v)
        if m:
            return tight.format(**m.groupdict())
    return None


def apply(o: Any) -> Any:
    """A copy of an answer with every standing sentence in its tight form."""
    if isinstance(o, dict):
        return {k: apply(v) for k, v in o.items()}
    if isinstance(o, list):
        return [apply(v) for v in o]
    if isinstance(o, str):
        s = short(o)
        return o if s is None else s
    return o
