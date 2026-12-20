"""The text the assistant's model reads (Part C).

Every tool answer has two forms:

- ``structuredContent``: the full answer as data. The card draws from it, and
  programs (and Claude Code, which passes only this form to its model when
  both are present) read it.
- the text block: what most hosts hand to the model (Claude on the web, the
  Claude API's MCP connector, Cursor; ChatGPT passes both). The SDK default
  wrote the whole answer again as JSON with ``indent=2``: every field name
  repeated on every row, every link written out in full.

This module writes that text instead, from the same answer, losing nothing
that is about the answer:

- one ``key: value`` line per plain field;
- a list of rows becomes a small table: the column names once, then one line
  per row, values split by `` | ``;
- a column that holds the same value on every row is said once above the
  table;
- a column of Eidolum links of one kind (``/prediction/781573``) becomes the
  bare ids, with the link pattern said once above the table; when the id is
  already another column, the link column is dropped.

While the website does not answer (EIDOLUM_SITE_LINKS off, the default since
the site went dark on 2026-12-20; red team CR3) the text carries no link to
it at all: no pattern line, no link value, and no column that exists only to
rebuild a link (a call's id; forecaster ids and symbols stay, tools take
them). The data and the card are unchanged.

Sentences are never shortened or dropped here.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import hosting, tight

SITE = "https://www.eidolum.com"
_LINK = re.compile(r"^https://www\.eidolum\.com/([a-z][a-z-]*)/([A-Za-z0-9._-]+)$")
# What the id in a link is called in the text. The rest are "<kind>_id".
_ID_NAME = {"prediction": "call_id", "asset": "symbol"}
SEP = " | "
NOTE_MIN = 40  # a repeated cell this long becomes a numbered note
# Ids a tool takes as input: kept in the text even with site links off.
_ARG_KINDS = {"forecaster", "asset"}
# Whether this render writes site links (set by render()).
_links_on = True


def _site_link(v: Any) -> bool:
    return isinstance(v, str) and (v == SITE or v.startswith(SITE + "/") or v.startswith(SITE + "?"))


def _shown(v: Any) -> bool:
    """False for a value the text leaves out (a site link while links are off)."""
    return _links_on or not _site_link(v)


def _scalar(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return json.dumps(v)
    if v is None:
        return ""
    return str(v).replace("\r", " ").replace("\n", " ")


def _cell(v: Any) -> str:
    # The separator may not appear inside a value; a slash reads the same.
    return _scalar(v).replace(" | ", " / ").replace("|", "/")


def _is_rows(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(r, dict) for r in v)


def _flatten(d: dict[str, Any], prefix: str = "") -> tuple[dict[str, Any], dict[str, Any]]:
    """(scalar leaves by dotted path, lists by dotted path) of one dict."""
    flat: dict[str, Any] = {}
    lists: dict[str, Any] = {}
    for k, v in d.items():
        path = f"{prefix}{k}"
        if isinstance(v, dict):
            f, lst = _flatten(v, path + ".")
            flat.update(f)
            lists.update(lst)
        elif isinstance(v, list):
            if v:
                lists[path] = v
        elif v is not None:
            flat[path] = v
    return flat, lists


def _links(cols: list[str], rows: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Turn link columns into ids or drop them. Changes ``rows`` in place.
    Returns (new column list, header notes)."""
    notes: list[str] = []
    out_cols: list[str] = []
    for c in cols:
        vals = [r[c] for r in rows if r.get(c) not in (None, "")]
        hits = [_LINK.match(v) if isinstance(v, str) else None for v in vals]
        kinds = {m.group(1) for m in hits if m}
        if not vals or not all(hits) or len(kinds) != 1:
            out_cols.append(c)
            continue
        kind = kinds.pop()
        prefix = c.rsplit(".", 1)[0] + "." if "." in c else ""
        # Is the id already in a column of the same row?
        same = None
        for other in cols:
            if other == c:
                continue
            if all(
                r.get(c) in (None, "") or _scalar(r.get(other)) == _LINK.match(r[c]).group(2)
                for r in rows
            ):
                same = other
                break
        if same is not None:
            if _links_on:
                notes.append(f"{c}: {SITE}/{kind}/{{{same}}}")
            for r in rows:
                r.pop(c, None)
            continue
        if not _links_on and kind not in _ARG_KINDS:
            for r in rows:
                r.pop(c, None)
            continue
        name = prefix + _ID_NAME.get(kind, f"{kind}_id")
        if name in cols:
            name = c + "_id"
        for r in rows:
            if r.get(c) not in (None, ""):
                r[name] = _LINK.match(r.pop(c)).group(2)
            else:
                r.pop(c, None)
        if _links_on:
            notes.append(f"{c}: {SITE}/{kind}/{{{name}}}")
        out_cols.append(name)
    return out_cols, notes


def _table(name: str, rows: list[dict[str, Any]], indent: str, cap: int | None = None) -> list[str]:
    total = len(rows)
    if cap is not None and total > cap:
        rows = rows[:cap]
    flats: list[dict[str, Any]] = []
    subs: list[dict[str, Any]] = []
    cols: list[str] = []
    for r in rows:
        f, lst = _flatten(r)
        flats.append(f)
        subs.append(lst)
        for k in f:
            if k not in cols:
                cols.append(k)
    cols, link_notes = _links(cols, flats)
    if not _links_on:
        for f in flats:
            for c in [c for c, v in f.items() if _site_link(v)]:
                del f[c]
        cols = [c for c in cols if any(c in f for f in flats)]
    head: list[str] = []
    if len(rows) > 1:
        # A value every row shares is said once.
        for c in list(cols):
            vals = [f.get(c) for f in flats]
            if all(c in f for f in flats) and all(v == vals[0] for v in vals):
                head.append(f"{c}={_scalar(vals[0])}")
                cols.remove(c)
    # A long sentence that several rows carry is written once, as a note the
    # rows point to ([1], [2]...).
    notes: dict[str, str] = {}
    counts: dict[str, int] = {}
    for f in flats:
        for c in cols:
            v = f.get(c)
            if isinstance(v, str) and len(v) >= NOTE_MIN:
                counts[v] = counts.get(v, 0) + 1
    for f in flats:
        for c in cols:
            v = f.get(c)
            if isinstance(v, str) and counts.get(v, 0) > 1:
                notes.setdefault(v, f"[{len(notes) + 1}]")
                f[c] = notes[v]
    title = f"{indent}{name} ({len(rows)} row{'s' if len(rows) != 1 else ''}"
    if total > len(rows):
        title = f"{indent}{name} (first {len(rows)} of {total} rows"
    if head:
        title += "; every row: " + ", ".join(head)
    if link_notes:
        title += "; links: " + ", ".join(link_notes)
    lines = [title + ")"]
    lines.extend(f"{indent}{mark} {text}" for text, mark in notes.items())
    if cols:
        lines.append(indent + SEP.join(cols))
    for f, lst in zip(flats, subs):
        if cols:
            lines.append(indent + SEP.join(_cell(f.get(c)) for c in cols))
        for k, v in lst.items():
            lines.extend(_value(k, v, indent + "  ", cap))
    return lines


def _plain(x: Any) -> bool:
    return isinstance(x, dict) and bool(x) and not any(isinstance(y, (dict, list)) for y in x.values())


def _periods(v: dict[str, Any]) -> dict[str, Any]:
    """The children of a dict that read best as one table: 2+ dicts of plain
    values sharing at least 2 keys (career, last_12_months, last_2_years)."""
    subs = {k: x for k, x in v.items() if _plain(x)}
    if len(subs) < 2:
        return {}
    shared = set.intersection(*(set(x) for x in subs.values()))
    return subs if len(shared) >= 2 else {}


def _value(key: str, v: Any, indent: str = "", cap: int | None = None) -> list[str]:
    if isinstance(v, dict):
        periods = _periods(v)
        rest = {k: x for k, x in v.items() if k not in periods}
        lines = []
        flat = {k: x for k, x in rest.items()
                if not isinstance(x, (dict, list)) and x is not None and _shown(x)}
        if flat:
            if len(flat) <= 12 and all(len(_scalar(x)) <= 80 for x in flat.values()):
                lines.append(f"{indent}{key}: " + ", ".join(f"{k}={_scalar(x)}" for k, x in flat.items()))
            else:
                lines.extend(f"{indent}{key}.{k}: {_scalar(x)}" for k, x in flat.items())
        if periods:
            lines.extend(_table(key, [{"of": k, **x} for k, x in periods.items()], indent))
        for k, x in rest.items():
            if isinstance(x, (dict, list)):
                lines.extend(_value(f"{key}.{k}", x, indent, cap))
        return lines
    if _is_rows(v):
        return _table(key, v, indent, cap)
    if isinstance(v, list):
        if not v:
            return []
        parts = [
            json.dumps(x, separators=(",", ":"), ensure_ascii=False)
            if isinstance(x, (dict, list)) else _scalar(x)
            for x in v if _shown(x)
        ]
        return [f"{indent}{key}: " + "; ".join(parts)] if parts else []
    if v is None or not _shown(v):
        return []
    return [f"{indent}{key}: {_scalar(v)}"]


MAX_TEXT_BYTES = 20_000  # AM3: no answer gives the model more than this


def _lines(out: dict[str, Any], cap: int | None) -> list[str]:
    lines: list[str] = []
    for k, v in out.items():
        lines.extend(_value(k, v, "", cap))
    return lines


def _longest_list(o: Any) -> int:
    if isinstance(o, dict):
        return max((_longest_list(v) for v in o.values()), default=0)
    if isinstance(o, list):
        return max([len(o)] + [_longest_list(v) for v in o])
    return 0


def render(
    out: dict[str, Any], more: str | None = None, budget: int = MAX_TEXT_BYTES,
    links: bool | None = None, standing: str | None = None,
) -> str:
    """The model-facing text of one answer. Over ``budget`` bytes, every list
    is cut to the same number of rows, the most that fits, each cut list says
    "first N of M", and a last line says how to ask for the rest (``more``).
    ``links`` defaults to the EIDOLUM_SITE_LINKS switch; ``standing``
    ("full" or "tight", tight.py) to EIDOLUM_STANDING_TEXT."""
    global _links_on
    before = _links_on
    _links_on = hosting.site_links_on() if links is None else links
    if (standing or tight.variant()) == "tight":
        out = tight.apply(out)
    try:
        return _render(out, more, budget)
    finally:
        _links_on = before


def _render(out: dict[str, Any], more: str | None, budget: int) -> str:
    text = "\n".join(_lines(out, None))
    if len(text.encode()) <= budget:
        return text
    for cap in range(_longest_list(out) - 1, 0, -1):
        lines = _lines(out, cap)
        lines.append(
            f"Cut to fit: lists above show their first {cap} rows. "
            + (more or "Ask a narrower question for the rest.")
        )
        text = "\n".join(lines)
        if len(text.encode()) <= budget:
            return text
    return text


def is_short_form(out: dict[str, Any], text: str) -> bool:
    """True when ``text`` is this answer's model text (cut or not), whatever
    the tool's hint for getting the rest says, and whichever way the server's
    site-links and standing-text switches are set (a sweep may run apart
    from the server)."""
    for links in (True, False):
        for standing in tight.VARIANTS:
            if text == render(out, links=links, standing=standing):
                return True
            if "\nCut to fit: " in text:
                body = text.rsplit("\nCut to fit: ", 1)[0]
                cut = render(out, "-", links=links, standing=standing)
                if body == cut.rsplit("\nCut to fit: ", 1)[0]:
                    return True
    return False


def compact_json(out: dict[str, Any]) -> str:
    """The whole answer as JSON without spaces (the floor C1 asks for)."""
    return json.dumps(out, separators=(",", ":"), ensure_ascii=False)
