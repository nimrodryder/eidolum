"""RSS / Atom parsing and HTML-to-text, standard library only.

A feed item becomes a plain dict:
  {guid, url, title, author, published (aware datetime | None), text}
`text` is the article body as paragraphs joined by blank lines. Quoted
blocks keep a leading "> " so the model can tell the author's own words
from a passage the author is quoting.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

_BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "tr", "pre",
          "blockquote", "br", "figcaption", "section", "article"}
_SKIP = {"script", "style", "noscript", "svg", "form", "button", "iframe", "figure"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.buf: list[str] = []
        self.skip = 0
        self.quote = 0

    def _flush(self):
        s = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if s:
            self.parts.append(("> " if self.quote else "") + s)

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip += 1
        elif tag in _BLOCK:
            self._flush()
            if tag == "blockquote":
                self.quote += 1

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCK:
            self._flush()
            if tag == "blockquote":
                self.quote = max(0, self.quote - 1)

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    try:
        p.feed(html or "")
        p.close()
    except Exception:
        pass
    p._flush()
    return "\n\n".join(p.parts)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(node, *names: str) -> str:
    """Text of the first direct child whose local name is in `names`
    (namespace-insensitive; names are checked in the order given)."""
    kids = list(node)
    for want in names:
        for k in kids:
            if _local(k.tag) == want and (k.text or "").strip():
                return k.text.strip()
    return ""


def parse_date(s: str) -> datetime | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)                      # RFC 822 (RSS)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))   # ISO (Atom)
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def parse_feed(body: bytes) -> dict:
    """Returns {"title": str, "items": [...]}. Raises ValueError on a
    document that is not a feed. Documents that declare a DTD or entities
    are refused (no entity expansion from an untrusted feed)."""
    head = body[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in body.lower():
        raise ValueError("feed declares a DTD or entities; refused")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise ValueError(f"not XML: {e}") from None
    kind = _local(root.tag)
    if kind == "rss":
        channel = next((c for c in root if _local(c.tag) == "channel"), root)
        nodes = [n for n in channel if _local(n.tag) == "item"]
    elif kind == "feed":
        channel = root
        nodes = [n for n in root if _local(n.tag) == "entry"]
    elif kind == "rdf":
        channel = next((c for c in root if _local(c.tag) == "channel"), root)
        nodes = [n for n in root if _local(n.tag) == "item"]
    else:
        raise ValueError(f"not a feed (root <{kind}>)")
    items = []
    for n in nodes:
        link = ""
        for k in n:
            if _local(k.tag) != "link":
                continue
            href = k.attrib.get("href")
            if href:                                   # Atom
                if k.attrib.get("rel", "alternate") == "alternate":
                    link = href.strip()
            elif (k.text or "").strip():               # RSS
                link = k.text.strip()
            if link:
                break
        html = (_child_text(n, "encoded") or _child_text(n, "content")
                or _child_text(n, "description") or _child_text(n, "summary"))
        if not html:                                   # Atom type="xhtml": markup as child nodes
            box = next((k for k in n if _local(k.tag) in ("content", "summary") and len(k)), None)
            if box is not None:
                html = "".join(ET.tostring(c, encoding="unicode") for c in box)
        author = _child_text(n, "creator")
        if not author:
            a = next((k for k in n if _local(k.tag) == "author"), None)
            if a is not None:
                author = _child_text(a, "name") or (a.text or "").strip()
        guid = _child_text(n, "guid", "id") or link
        if not guid:
            continue
        items.append({
            "guid": guid, "url": link or (guid if guid.startswith("http") else ""),
            "title": _child_text(n, "title"), "author": author,
            "published": parse_date(_child_text(n, "pubdate", "published",
                                                "date", "updated")),
            "text": html_to_text(html),
        })
    return {"title": _child_text(channel, "title"), "items": items}


def item_key(guid: str) -> str:
    """Short stable id for a feed item (used in dedup keys)."""
    return hashlib.sha1(guid.encode("utf-8")).hexdigest()[:16]


def word_count(text: str) -> int:
    return len(text.split())


def clip_long(text: str, max_chars: int = 24_000, head: int = 14_000) -> str:
    """Keep the start and the end of a very long article: the thesis opens
    it and targets usually sit in the conclusion."""
    if len(text) <= max_chars:
        return text
    return text[:head] + "\n\n[... middle of the article omitted ...]\n\n" + text[-(max_chars - head):]
