"""The plug-in's privacy text, served at /privacy on the plug-in's own host.

One source: the landing page links here, and the words must match what the
code sends (usage.py, client.py, hosting.py). Change this file in the same
pull request as any change to what the plug-in sends. The wording is
Nimrod's statement; a draft until he approves it.

Kept in step with section 9 of www.eidolum.com/privacy, which says the same
for the site.
"""

from __future__ import annotations

import html

CONTACT = "nimrodryder@gmail.com"  # the same address the site's privacy page gives

# (heading, text). Plain text; a blank line (\n\n) starts a new paragraph.
# Escaped when drawn.
SECTIONS: list[tuple[str, str]] = [
    (
        'What this is',
        "Eidolum's plug-in lets AI assistants such as Claude look up forecasters' public "
        "track records. It only reads Eidolum's own data. It works the same whether you "
        "add it by its address ({url}) or run it on your own computer. It needs no account "
        "and no sign-in.",
    ),
    (
        'What it sends to Eidolum for each tool call',
        "One anonymous count: the tool's name, whether it ran hosted or locally, the AI "
        "app's family (for example \"claude\" or \"cursor\"; anything else becomes \"other\"), "
        "and, each from a fixed list: how the call went (worked, empty, not found, "
        "unusable input, slow or failed), the kind of input it could not use as typed (a "
        "company name instead of a symbol, an index fund, Hebrew, a theme word, a date in "
        "another format), whether the app shows the plug-in's visual cards, and the "
        "plug-in's version number.\n\n"
        "A call to a tool that does not exist is counted without its name.\n\n"
        "When the call was answered, the count also says which one item of Eidolum's own "
        "the answer was about: a stock symbol Eidolum has calls on, a forecaster's Eidolum "
        "id, a leaderboard filter from fixed lists (source, sector, year), or the id of a "
        "name on Eidolum's own list of well-known channels it does not track yet (the "
        "plug-in matches the name against that list itself and sends only the id). Eidolum "
        "counts these per day, one number per item, with nothing beside them, and deletes "
        "them after 90 days.\n\n"
        "A portfolio check and a watchlist never send an item: a portfolio check sends "
        "only three words, each from a fixed list: how many holdings (1, 2-5, 6-10, 11 or "
        "more), how many got a solid answer (all, most, some, none) and the window it was "
        "asked for (none, 7, 14 or 30 days), never the symbols. "
        "Your question, your name and an account id are never sent with it.\n\n"
        "When your AI app opens one of the plug-in's four ready-made questions (Check my "
        "stocks, My weekly check, Check a call, Check a video), one count says which of the "
        "four it was, whether it ran hosted or locally, the app's family and the version. "
        "What you fill in (stocks, names, a link) only goes into the question your app shows "
        "you; it is not sent with the count and not stored.\n\n"
        "Like any website, Eidolum's server sees the network address a request comes from; "
        "Eidolum's own code uses it only for a one-minute rate limit kept in memory and "
        "does not store it with the count (the hosting company's request log is described "
        "below). When the plug-in runs on your own computer, the count leaves from your "
        "computer's network address; with the hosted plug-in, it leaves from the plug-in's "
        "server, not from you.",
    ),
    (
        'Calls that went wrong',
        "When a call fails, comes back empty or does not find what was asked, the count "
        "also carries that call's public inputs only: a stock symbol, a forecaster's "
        "numeric id, a sector from a fixed list, a year or dates, and switches such as the "
        "source or up / down. Typed names, Hebrew or any other free text are never sent. "
        "Eidolum keeps each such case for 90 days after it was last seen and asks it again "
        "every night with an automated test. These cases never change anyone's record or "
        "ranking.",
    ),
    (
        'Requested videos',
        "Checking a YouTube video through the plug-in only reads: nothing is saved. "
        "(Eidolum's own video check page on the website can save a video's public id on a "
        "list of requested videos, and so does the request page below when you press Send "
        "there; nothing about you is saved with it.)",
    ),
    (
        'Gaps in an answer',
        "When an answer comes up short, the plug-in sends one more anonymous note saying "
        "what was missing: a stock symbol with no calls (kept only when it is on Eidolum's "
        "list of listed companies and coins; anything else is dropped), a quoted call "
        "newer than anything Eidolum has (the forecaster's Eidolum id, the stock symbol, "
        "up or down), or the Eidolum id of a forecaster someone asked about.\n\n"
        "Never a name you typed, your question or anything about you. A portfolio check "
        "and a watchlist send no such note at all. Each note keeps only the day it was "
        "sent, not the time, and is deleted after 90 days.",
    ),
    (
        'Asking Eidolum to add something',
        "The plug-in never keeps text typed in a conversation.\n\n"
        "When an answer finds no one by a name, or a video Eidolum has not checked, it may "
        "give a link to a page on the plug-in's address where you can ask Eidolum to add "
        "it. The link carries the name or video after a \"#\", a part of a link that "
        "browsers never send to any server, so opening the page sends nothing. The page "
        "shows it in a box you can change, and sends it only when you press Send.\n\n"
        "Text a person sends by their own press on the request page is kept, screened, for "
        "90 days: a name (no e-mail addresses, links or phone numbers, at most 6 words and "
        "60 characters) on the list of requested names, or a video's public id on the list "
        "of requested videos, each with the first and last day it was asked and how many "
        "asked. Nothing about you: no account, no e-mail field, nothing stored in your "
        "browser.",
    ),
    (
        'The first page',
        "The page at the plug-in's address lets you check stock symbols without adding the "
        "plug-in. The symbols you type are used only to answer you: they are not logged, "
        "not counted and not sent anywhere but the lookup itself. The box takes stock "
        "symbols only; names, links and other text are refused before anything is sent.\n\n"
        "The page sets no cookie, stores nothing in your browser, has no sign-up and loads "
        "nothing from other websites.\n\n"
        "Its server sends Eidolum one anonymous count per event, each from a fixed list of "
        "six words and nothing else: page (the page was opened; this includes automated "
        "visitors), try_example (an example was tapped), try_own (your own symbols were "
        "checked), add_claude (the address was copied), add_after_try (the address was "
        "copied after a check on the same visit; the page remembers that only until it is "
        "closed or reloaded) and copy_question (a starter question was copied or opened in "
        "Claude). Your browser never talks to Eidolum's data server directly.",
    ),
    (
        'The hosted service',
        "To stop abuse, the hosted plug-in counts requests per network address for one "
        "minute, in memory only; that count is not written down or sent anywhere. The "
        "plug-in itself keeps no request logs with addresses or questions.\n\n"
        "The plug-in and Eidolum's data server run on Railway, which keeps a log of every "
        "request it carries: the network address, the browser or app type and the time of "
        "each request, for up to 90 days, under Railway's own policy, and Eidolum cannot "
        "turn that log off. The plug-in's lookups to Eidolum's data server carry what is "
        "looked up (a stock symbol, a forecaster's name or id) in the web address, so that "
        "log holds them, next to the address of whoever sent the lookup: with the hosted "
        "plug-in that is the plug-in's server; on your own computer it is yours.\n\n"
        "When you use the hosted plug-in through Claude or ChatGPT, the address that "
        "reaches the plug-in is the assistant company's, not yours. The plug-in reaches "
        "Eidolum's data with a key of its own, which says nothing about you.",
    ),
    (
        'Turning it off',
        "If you run the plug-in on your own computer, set EIDOLUM_MCP_USAGE=off and it "
        "sends no counts or notes at all.",
    ),
    (
        'Contact',
        "Questions or requests about this: {contact}.",
    ),
]


def privacy_html(url: str, version: str) -> str:
    """The privacy page, self-contained (no outside requests)."""
    body = []
    for head, text in SECTIONS:
        paras = "".join(
            f"<p>{html.escape(p, quote=False)}</p>"
            for p in text.format(url=url, contact=CONTACT).split("\n\n")
        )
        body.append(f"<h2>{html.escape(head, quote=False)}</h2>\n{paras}")
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        "<title>Eidolum plug-in: privacy</title>\n"
        "<style>body{font-family:system-ui,sans-serif;max-width:640px;margin:40px auto;"
        "padding:0 16px;line-height:1.55;color:#1a1a1a;background:#fff}"
        "@media (prefers-color-scheme: dark){body{color:#e8e6e1;background:#0d0f13}a{color:#D4A843}}"
        "h2{font-size:1.05rem;margin-top:1.6em}</style></head><body>\n"
        "<h1>Eidolum plug-in: privacy</h1>\n"
        + "\n".join(body)
        + f"\n<p><a href=\"/\">Back</a> &middot; Version {html.escape(version)}.</p>\n</body></html>"
    )
