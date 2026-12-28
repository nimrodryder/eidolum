"""Index-level targets converted to the fund's price.

His decision (2026-12-27, card "Convert to the fund's price"): a call stated
as an index level ("75 to 7600 on the S&P", "Russell to 3,000") is scored on
the fund that tracks the index, with the level converted by the fund/index
price ratio of the call's month. Monthly means from Yahoo daily closes,
2019-01 .. 2026-12 (scripts/index_fund_ratio_2026_12_27.py, PC run
2026-12-27 13:28Z, rows sha256 7affff2f...); in-month spread median ~0.2%,
worst 2.9% (IWM, March 2020).

Held instead of converted ("any doubt stays out"):
  * plain "Nasdaq": the Composite sits ~10% below the Nasdaq-100 that QQQ
    tracks (0.86-1.06 since 2019), so the level is ambiguous unless the
    quote says Nasdaq 100 / NDX / QQQ;
  * VOO / IVV (other ratios, not in the table);
  * a call month before the table starts.
A month after the table's last month uses the last month.
"""
import re
from datetime import date, datetime

# fund -> year -> 12 monthly ratios (fund close / index close) in millionths
_RATIO_MILLIONTHS = {
    "SPY": {
        2019: (99756, 99908, 99870, 99788, 99942, 99990, 99784, 99950, 99961, 99782, 99934, 99944),
        2020: (99742, 99893, 99822, 99713, 99893, 99899, 99760, 99875, 99844, 99740, 99863, 99826),
        2021: (99685, 99778, 99805, 99708, 99806, 99796, 99707, 99803, 99773, 99698, 99789, 99772),
        2022: (99665, 99763, 99782, 99702, 99829, 99811, 99693, 99824, 99783, 99719, 99837, 99777),
        2023: (99654, 99781, 99791, 99703, 99822, 99805, 99699, 99817, 99777, 99700, 99830, 99778),
        2024: (99659, 99755, 99745, 99673, 99789, 99813, 99678, 99767, 99791, 99681, 99765, 99774),
        2025: (99639, 99741, 99754, 99662, 99740, 99773, 99672, 99751, 99764, 99672, 99753, 99753),
        2026: (99651, 99721, 99742, 99662, 99741, 99733, 99669, 99738, 99735, 99672, 99746, 99765),
    },
    "QQQ": {
        2019: (24351, 24376, 24377, 24363, 24386, 24394, 24363, 24386, 24390, 24366, 24390, 24393),
        2020: (24362, 24374, 24357, 24364, 24390, 24392, 24373, 24380, 24385, 24365, 24382, 24375),
        2021: (24352, 24363, 24371, 24359, 24372, 24374, 24362, 24368, 24372, 24360, 24372, 24369),
        2022: (24352, 24364, 24374, 24363, 24376, 24376, 24359, 24376, 24378, 24362, 24384, 24373),
        2023: (24349, 24364, 24371, 24355, 24368, 24368, 24352, 24365, 24365, 24356, 24369, 24363),
        2024: (24331, 24339, 24347, 24338, 24347, 24356, 24334, 24341, 24352, 24335, 24344, 24346),
        2025: (24326, 24333, 24339, 24321, 24335, 24345, 24332, 24339, 24342, 24331, 24340, 24341),
        2026: (24327, 24332, 24337, 24326, 24336, 24336, 24324, 24334, 24336, 24327, 24328, 24337),
    },
    "IWM": {
        2019: (99361, 99479, 99506, 99481, 99527, 99483, 99460, 99532, 99608, 99421, 99550, 99495),
        2020: (99433, 99478, 99379, 99291, 99524, 99488, 99451, 99537, 99520, 99370, 99414, 99355),
        2021: (99258, 99297, 99338, 99289, 99312, 99323, 99340, 99384, 99428, 99254, 99303, 99197),
        2022: (99149, 99211, 99299, 99248, 99319, 99272, 99278, 99419, 99427, 99149, 99270, 99132),
        2023: (99097, 99192, 99231, 99114, 99222, 99194, 99161, 99254, 99299, 99057, 99186, 99237),
        2024: (99058, 99096, 99215, 99137, 99235, 99170, 99205, 99237, 99318, 99116, 99226, 99158),
        2025: (99050, 99169, 99200, 99186, 99287, 99318, 99257, 99327, 99327, 99295, 99388, 99333),
        2026: (99228, 99297, 99321, 99317, 99385, 99395, 99329, 99420, 99412, 99399, 99464, 99421),
    },
    "DIA": {
        2019: (9999, 10003, 10002, 9997, 10003, 10011, 9999, 10005, 10008, 9999, 10004, 10013),
        2020: (9998, 10007, 10008, 10000, 10009, 10015, 10003, 10008, 10008, 10000, 10005, 10008),
        2021: (10001, 10004, 10007, 10000, 10006, 10006, 10001, 10004, 10006, 10000, 10004, 10007),
        2022: (9999, 10003, 10006, 10000, 10006, 10006, 10000, 10005, 10009, 10002, 10004, 10007),
        2023: (9999, 10001, 10007, 10001, 10004, 10007, 10000, 10003, 10008, 9999, 10003, 10008),
        2024: (10000, 10000, 10006, 9999, 10002, 10009, 10001, 10004, 10014, 10001, 10005, 10015),
        2025: (9998, 10002, 10006, 9998, 10003, 10012, 10000, 10003, 10012, 9999, 10004, 10009),
        2026: (9999, 10001, 10007, 10000, 10004, 10011, 9987, 9990, 9996, 9988, 9991, 9999),
    },
}

FUND_INDEX = {"SPY": "SPX", "QQQ": "NDX", "IWM": "RUT", "DIA": "DJI"}
INDEX_FUND = {"SPX": "SPY", "^GSPC": "SPY", "GSPC": "SPY", "NDX": "QQQ", "^NDX": "QQQ",
              "RUT": "IWM", "^RUT": "IWM", "DJI": "DIA", "^DJI": "DIA", "DJIA": "DIA"}
# lowest stated "price" on a fund that can only be its index's level
INDEX_LEVEL_FLOOR = {"SPY": 2000.0, "VOO": 2000.0, "IVV": 2000.0, "QQQ": 5000.0, "DIA": 5000.0, "IWM": 1200.0}

INDEX_NAME = {"SPY": "S&P 500", "QQQ": "Nasdaq-100", "IWM": "Russell 2000", "DIA": "Dow"}
# The generated row label the classifier writes into context / exact_quote:
# "<Channel>: Bullish on SPX. target $7600" (youtube_classifier, context_str),
# and the conditional label "<Channel>: IF ... THEN Bearish SPX".
_LABEL_RE = re.compile(r"^(?P<name>[^\n]{0,200}?): (?P<dir>Bullish|Bearish|Neutral) on \$?(?P<tk>[A-Z^]{1,6})"
                       r"(?:\. target \$(?P<tg>\d[\d,]*(?:\.\d+)?)(?: \([^)\n]{0,80}\))?)?")
_COND_RE = re.compile(r"^(?P<head>[^\n]{0,300}? THEN (?:Bullish|Bearish|Neutral) )\$?(?P<tk>[A-Z^]{1,6})\b")


def level_text(fund, said):
    """'(S&P 500 at 7,550)' / '(S&P 500 at 7,500 to 7,600)': the index level
    beside a converted fund price. ``said`` is a number or the speaker's own
    range text; never "said:" for a number we derived (12-27, PC check: the
    middle of a range was shown as if spoken)."""
    if isinstance(said, (int, float)):
        said = format(float(said), ",g")
    return f"({INDEX_NAME.get(fund, fund)} at {said})"


def relabel(text, old_tickers, fund, target, level, said=None):
    """The row label with the fund, the converted target and the index level,
    keeping everything after the label (the quote). ``said`` (optional) is the
    speaker's own wording of the level, e.g. "7,500 to 7,600"; else the level.
    None when ``text`` is not such a label for one of ``old_tickers`` (spoken
    words are never touched)."""
    olds = {t.upper().lstrip("^$") for t in old_tickers}
    text = text or ""
    m = _LABEL_RE.match(text)
    if m and m.group("tk").upper().lstrip("^") in olds:
        new = f"{m.group('name')}: {m.group('dir')} on {fund}"
        if target is not None:
            new += f". target ${float(target):.2f}"
            if level is not None and level != "clear":
                new += " " + level_text(fund, said if said else level)
        return new + text[m.end():]
    c = _COND_RE.match(text)
    if c and c.group("tk").upper().lstrip("^") in olds:
        return c.group("head") + fund + text[c.end():]
    return None


_NDX_RE = re.compile(r"nasdaq[\s-]*100|\bndx\b|\bqqq\b", re.I)
_NASDAQ_RE = re.compile(r"\bnasdaq\b|\bnas\s*daq\b", re.I)

_FIRST = min(min(y) for y in _RATIO_MILLIONTHS.values())
_LAST = max(max(y) for y in _RATIO_MILLIONTHS.values())


def ratio(fund, when):
    """(ratio, 'YYYY-MM' used) for the fund in the call's month, or (None, reason)."""
    fund = (fund or "").upper()
    years = _RATIO_MILLIONTHS.get(fund)
    if not years:
        return None, "no_ratio_for_fund"
    if isinstance(when, datetime):
        when = when.date()
    if not isinstance(when, date):
        return None, "no_date"
    y, m = when.year, when.month
    if y < _FIRST:
        return None, "before_table"
    if y > _LAST:
        y, m = _LAST, 12
    vals = years.get(y)
    if not vals:
        return None, "before_table"
    return vals[m - 1] / 1_000_000, f"{y}-{m:02d}"


def _fund_for(ticker, quote):
    """(fund, None) for an index or its fund, (None, reason) when it must be
    held, ("", None) when the ticker has nothing to do with an index."""
    tk = (ticker or "").upper().lstrip("$")
    if tk in ("VOO", "IVV"):
        return None, "fund_without_ratio"
    fund = INDEX_FUND.get(tk) or (tk if tk in FUND_INDEX else None)
    if not fund:
        return "", None
    if fund == "QQQ" and tk != "NDX" and not _NDX_RE.search(quote or ""):
        # A QQQ level converts only when the quote names the Nasdaq-100 (or
        # NDX / QQQ): plain "Nasdaq" may be the Composite, about 10% lower,
        # and a bare "the 20,000 level" names no index at all (785839).
        if _NASDAQ_RE.search(quote or ""):
            return None, "nasdaq_composite_or_100_unclear"
        return None, "nasdaq_100_not_named"
    return fund, None


def convert(ticker, target, quote, when):
    """None when nothing is to be done (not an index, or an ordinary fund
    price), else a dict:
       held=True  + reason                     -> keep as being re-checked
       held=False + fund, target, level, ratio, month
    An index symbol with no target moves to its fund with no target."""
    tk = (ticker or "").upper().lstrip("$")
    try:
        t = float(target) if target is not None else None
    except (TypeError, ValueError):
        t = None
    on_index_symbol = tk in INDEX_FUND
    fund, why = _fund_for(ticker, quote)
    if fund == "":
        return None
    floor = INDEX_LEVEL_FLOOR.get(fund or tk, float("inf"))
    is_level = t is not None and t >= floor
    if not is_level and not on_index_symbol:
        return None                                   # an ordinary fund price
    if why:
        return {"held": True, "reason": why, "level": t}
    if t is not None and not is_level:                # e.g. "earnings below 200" on SPX
        return {"held": True, "reason": "target_not_an_index_level", "level": t}
    if not is_level:
        return {"held": False, "fund": fund, "target": None, "level": None, "ratio": None, "month": None}
    r, month = ratio(fund, when)
    if r is None:
        return {"held": True, "reason": month, "level": t}
    return {"held": False, "fund": fund, "target": round(t * r, 2), "level": t, "ratio": r, "month": month}
