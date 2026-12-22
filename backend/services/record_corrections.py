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
            "2,824 calls to the right person, corrected 100 calls where the same "
            "stock was spelled two ways (for example BRK-B and BRK.B), and "
            "removed 4 calls that were exact copies of another call."
        ),
        "unchanged": "The company, up or down, price target and date of each call stayed the same.",
        "calls": 2928,
    },
    {
        "date": "2026-12-17",
        "title": "Corrected misread stock symbols on 10 YouTube calls",
        "what": (
            "Our reader turned a few spoken company names into the wrong stock "
            "symbol, so these calls could not be checked. We changed the symbol "
            "on 10 calls to the company the speaker named: VCI to VICI (VICI "
            "Properties, 7 calls), MCP to MCHP (Microchip), OZRK to OZK (Bank "
            "OZK) and WIN to WYNN (Wynn Resorts)."
        ),
        "unchanged": "The person, up or down, price target, date and source of each call stayed the same.",
        "calls": 10,
    },
    {
        "date": "2026-12-21",
        "title": "Corrected the date on 6,574 YouTube calls",
        "what": (
            "Our video reader saved some YouTube calls with the day it read the "
            "video instead of the day the video came out, usually about 7 months "
            "late. We set each of these 6,574 calls to the day its video was "
            "published, and checked again the 2,248 of them that already had a "
            "result, from that day."
        ),
        "unchanged": "The person, stock, up or down, price target and source of each call stayed the same.",
        "calls": 6574,
    },
]


def explained_calls() -> int:
    return sum(int(c.get("calls") or 0) for c in CORRECTIONS)
