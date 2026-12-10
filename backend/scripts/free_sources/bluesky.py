"""Bluesky public API client (no account, no key, no cost).

Bluesky documents two hosts that need no sign-in: public.api.bsky.app
(cached, for profiles and author feeds) and api.bsky.app (used here for
post search, which the cached host refuses). We only read public posts.
"""
from __future__ import annotations

import re
import urllib.parse

from .feeds import parse_date

PUBLIC = "https://public.api.bsky.app/xrpc/"
APPVIEW = "https://api.bsky.app/xrpc/"

CASHTAG_RE = re.compile(r"(?<![\w$])\$([A-Za-z]{1,5})\b")
_CRYPTO_RE = re.compile(r"\b(bitcoin|btc|ethereum|eth|solana)\b", re.I)
# A bare symbol with no "$" counts only next to stock words ("NVDA price target 55").
_SYMBOL_RE = re.compile(r"\b[A-Z]{2,5}\b")
_STOCK_WORD_RE = re.compile(r"\b(stock|shares|price target|pt|fair value)\b", re.I)
_CALL_RE = re.compile(
    r"\b(target|pt|long|short|calls?|puts?|buy|buying|sell|selling|bullish|bearish|"
    r"breakout|upside|downside|undervalued|overvalued|fair value|worth|"
    r"by (?:eoy|year|end|20\d\d|q[1-4])|going to|will (?:hit|reach|go|be|trade)|"
    r"next (?:week|month|year|quarter)|stop|entry)\b", re.I)
_NUMBER_RE = re.compile(r"\d")
# Accounts that are a program, a news wire or a paid-signals shop. None of
# these is a person whose record can be scored.
_AUTOMATED_RE = re.compile(
    r"\b(bot|automated|auto[- ]?post|news ?wire|newswire|alerts?|scanner|screener|"
    r"signals?|ai[- ]generated|ai[- ]powered|rss|feed)\b", re.I)
PROMO_RE = re.compile(
    r"join\s+(my|our|the)\s+\w*\s*(group|channel|discord|telegram)"
    r"|private\s+(group|channel)|vip\s+(group|channel|signals?)"
    r"|signals?\s+(group|channel|service)|whop\.com|patreon\.com", re.I)


def _url(base: str, method: str, **params) -> str:
    return base + method + "?" + urllib.parse.urlencode(
        {k: v for k, v in params.items() if v is not None})


def post_from_view(view: dict) -> dict | None:
    """Flatten one app.bsky.feed.defs#postView."""
    rec = view.get("record") or {}
    author = view.get("author") or {}
    uri = view.get("uri") or ""
    text = (rec.get("text") or "").strip()
    if not uri or not text or not author.get("did"):
        return None
    rkey = uri.rsplit("/", 1)[-1]
    return {
        "rkey": rkey, "uri": uri, "did": author["did"],
        "handle": author.get("handle") or "",
        "display": author.get("displayName") or author.get("handle") or "",
        "text": text, "published": parse_date(rec.get("createdAt") or ""),
        "is_reply": bool(rec.get("reply")),
        # did, not handle: the link keeps working if the handle changes
        "url": f"https://bsky.app/profile/{author['did']}/post/{rkey}",
    }


def author_feed(fetcher, actor: str, limit: int = 50) -> list[dict]:
    """The account's own recent posts: no replies, no reposts."""
    data = fetcher.get_json(_url(PUBLIC, "app.bsky.feed.getAuthorFeed", actor=actor,
                                 limit=min(limit, 100), filter="posts_no_replies"))
    out = []
    for item in data.get("feed") or []:
        if item.get("reason"):                       # a repost of someone else
            continue
        p = post_from_view(item.get("post") or {})
        if p and not p["is_reply"]:
            out.append(p)
    return out


def search_posts(fetcher, query: str, limit: int = 100) -> list[dict]:
    data = fetcher.get_json(_url(APPVIEW, "app.bsky.feed.searchPosts", q=query,
                                 sort="latest", lang="en", limit=min(limit, 100)))
    return [p for p in (post_from_view(v) for v in data.get("posts") or []) if p]


def profile(fetcher, actor: str) -> dict:
    d = fetcher.get_json(_url(PUBLIC, "app.bsky.actor.getProfile", actor=actor))
    return {"did": d.get("did"), "handle": d.get("handle") or "",
            "display": d.get("displayName") or d.get("handle") or "",
            "description": d.get("description") or "",
            "followers": d.get("followersCount") or 0,
            "posts": d.get("postsCount") or 0,
            "labels": [l.get("val") for l in d.get("labels") or []]}


def call_shaped(text: str) -> bool:
    """Cheap screen before any model call: names an asset, has a number and
    a word a call would use. Loose on purpose; the model does the judging."""
    if not (CASHTAG_RE.search(text) or _CRYPTO_RE.search(text)
            or (_SYMBOL_RE.search(text) and _STOCK_WORD_RE.search(text))):
        return False
    return bool(_CALL_RE.search(text) and _NUMBER_RE.search(text))


def looks_automated(prof: dict, posts: list[dict]) -> str:
    """Reason string when the account is a program / wire / signal seller,
    else ''. `posts` is the recent author feed."""
    ident = f"{prof.get('handle', '')} {prof.get('display', '')} {prof.get('description', '')}"
    if _AUTOMATED_RE.search(ident):
        return "automated_profile"
    if any(l in ("bot", "spam") for l in prof.get("labels") or []):
        return "labelled_bot"
    dates = sorted(p["published"] for p in posts if p.get("published"))
    if len(dates) >= 20:
        days = max((dates[-1] - dates[0]).total_seconds() / 86400, 1 / 24)
        if len(dates) / days > 40:
            return "posts_too_often"
    if posts and sum(1 for p in posts if PROMO_RE.search(p["text"])) / len(posts) > 0.30:
        return "promo_signal_seller"
    return ""


def to_doc(post: dict, doc_id: int) -> dict:
    return {"id": doc_id, "source": "bluesky", "author": post["display"],
            "title": "", "published": post["published"], "text": post["text"],
            "url": post["url"], "key": post["rkey"], "handle": post["handle"],
            "did": post["did"]}
