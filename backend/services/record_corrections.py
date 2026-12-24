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
    {
        "date": "2026-12-23",
        "title": "Corrected the result of 6,374 Wall Street calls on stocks that split",
        "what": (
            "When a stock splits, its past prices are restated on the new scale, "
            "but an analyst's price target stays in the money of its day. Our "
            "checker compared old targets with restated prices, so some calls "
            "were marked wrong or right by mistake. We checked these 6,374 calls "
            "again with the price and the target on the same scale. Calls where the "
            "split could not be read clearly were left as they were for review. "
            "We also hid 15 X posts about a coin or a futures contract that had "
            "been checked against a stock with the same letters."
        ),
        "unchanged": "The person, stock, up or down, price target, date and source of each call stayed the same, so no locked call changed.",
        "calls": 0,
    },
    {
        # Date = the day stage B is applied; change it if it goes in later.
        "date": "2026-12-23",
        "title": "Hid 195,881 Wall Street calls that were stored twice",
        "what": (
            "One of our Wall Street data feeds stored many analyst actions twice: "
            "once a day apart, or again under another listing of the same company "
            "(for example a German or London ticker). Both copies were being "
            "checked, so one action counted twice. We kept one row for each action "
            "and hid the 195,881 copies, so they no longer show or count. Nothing "
            "was deleted: each hidden copy points to the row that was kept."
        ),
        "unchanged": "The kept calls are unchanged, and the hidden copies are still stored as they were locked, so no locked call changed.",
        "calls": 0,
    },
    {
        "date": "2026-12-24",
        "title": "Corrected the date on 581 more YouTube calls",
        "what": (
            "The fix of 21 December did not reach the computer that reads new "
            "videos, so from then on it again saved some calls with the day it "
            "read the video instead of the day the video came out. We fixed that "
            "reader, set each of these 581 calls to the day its video was "
            "published, and checked again the 6 of them that already had a "
            "result, from that day."
        ),
        "unchanged": "The person, stock, up or down, price target and source of each call stayed the same.",
        "calls": 581,
    },
]


def explained_calls() -> int:
    return sum(int(c.get("calls") or 0) for c in CORRECTIONS)
