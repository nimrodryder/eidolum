"""Public list of corrections made to calls AFTER they were locked.

The locked record makes every later edit visible. When we fix something on
purpose (a duplicate profile, a misspelled stock symbol), we say so here, in
plain words, and the /record page shows it next to the live count of changed
calls. Add an entry for every deliberate fix to a locked call; never re-seal.

``calls`` is the most calls this fix can explain (some fixes overlap).
"""

CORRECTIONS = [
    {
        "date": "2026-12-10",
        "title": "Merged duplicate analyst profiles and stock symbols",
        "what": (
            "Some analysts appeared twice under slightly different names "
            "(for example \"Ken Goldman\" and \"Kenneth Goldman\"). We moved "
            "2,824 calls to the right person, fixed 100 calls where the same "
            "stock was spelled two ways (for example BRK-B and BRK.B), and "
            "removed 4 calls that were exact copies of another call."
        ),
        "unchanged": "The stock, up or down, price target and date of each call stayed the same.",
        "calls": 2928,
    },
]


def explained_calls() -> int:
    return sum(int(c.get("calls") or 0) for c in CORRECTIONS)
