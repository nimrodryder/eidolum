"""Daily check: calls scored before their exit-day close was in price_bars."""
from datetime import date, datetime

from services.price_bars_check import find_scored_early


def test_flags_score_taken_before_close_only():
    rows = [
        (1, "AAPL", datetime(2026, 12, 16), datetime(2026, 12, 16, 20, 15)),   # the old early score
        (2, "AAPL", datetime(2026, 12, 16), datetime(2026, 12, 17, 4, 30)),    # after the bar landed
        (3, "MSFT", date(2026, 12, 19), datetime(2026, 12, 21, 23, 0)),        # Sat -> Mon close not in yet
        (4, "MSFT", date(2026, 12, 19), datetime(2026, 12, 22, 5, 0)),
        (5, "X", None, datetime(2026, 12, 22, 5, 0)),
    ]
    assert [r[0] for r in find_scored_early(rows)] == [1, 3]
