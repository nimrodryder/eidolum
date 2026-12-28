"""B23 (12-27): X time words are counted from the post's date, not the insert time.

A back-filled or late post that says "EOY", "Q2" or "2027" must end on that
date counted from when it was posted. Before the fix the window was counted
from datetime.now() and then added to the post date.
"""
import pathlib
import re
from datetime import datetime, timedelta, timezone

from jobs.x_scraper import _parse_ai_timeframe, _stated_timeframe_days


def _end(post: datetime, words: str) -> datetime:
    return post + timedelta(days=_parse_ai_timeframe(words, now=post))


def test_eoy_counts_from_post_date():
    post = datetime(2026, 3, 1)  # naive UTC, as tweet_id_to_datetime returns
    assert _end(post, "EOY").date() == datetime(2026, 12, 31).date()
    assert _end(post, "by end of year").date() == datetime(2026, 12, 31).date()


def test_eoy_post_late_december_stays_in_that_year():
    post = datetime(2026, 12, 20)
    assert _end(post, "year-end").date() == datetime(2026, 12, 31).date()


def test_quarter_from_post_date():
    assert _end(datetime(2026, 2, 10), "Q2").date() == datetime(2026, 6, 30).date()
    # Q2 already past at the post date -> next year's Q2
    assert _end(datetime(2026, 8, 1), "Q2").date() == datetime(2027, 6, 30).date()
    assert _end(datetime(2026, 8, 1), "Q4 2026").date() == datetime(2026, 12, 31).date()


def test_year_from_post_date():
    assert _end(datetime(2026, 5, 1), "2027").date() == datetime(2027, 12, 31).date()
    # a year that was current at the post date is still a stated time
    assert _stated_timeframe_days("2026", now=datetime(2026, 5, 1)) is not None


def test_relative_words_do_not_depend_on_date():
    for post in (datetime(2025, 1, 1), datetime(2026, 9, 9)):
        assert _parse_ai_timeframe("30d", now=post) == 30
        assert _parse_ai_timeframe("6 months", now=post) == _parse_ai_timeframe("6 months")


def test_aware_and_naive_give_the_same_answer():
    naive = datetime(2026, 4, 15, 13, 0)
    aware = naive.replace(tzinfo=timezone.utc)
    assert _parse_ai_timeframe("EOY", now=naive) == _parse_ai_timeframe("EOY", now=aware)


def test_known_bad_old_behaviour_would_differ():
    # The old code counted from today; for a post a year back the two differ.
    post = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=400)
    assert _parse_ai_timeframe("Q2", now=post) != _parse_ai_timeframe("Q2")


def test_every_caller_passes_the_post_date():
    root = pathlib.Path(__file__).resolve().parents[1]
    files = [root / "jobs" / "x_scraper.py", root / "scripts" / "x_ingest.py",
             root / "scripts" / "requeue_haiku_billing_victims.py"]
    for f in files:
        src = f.read_text()
        calls = re.findall(r"(?<!def )_parse_ai_timeframe\(([^\n]*)\)", src)
        stated = re.findall(r"(?<!def )_stated_timeframe_days\(([^\n]*)\)", src)
        for args in calls + stated:
            if args.startswith("tf_str"):  # the internal call inside _parse_ai_timeframe
                continue
            assert "now=" in args, f"{f.name}: call without the post date: ({args})"
