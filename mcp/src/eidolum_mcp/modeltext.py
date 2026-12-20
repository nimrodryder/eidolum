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

Sentences are never shortened or dropped here.
"""

from __future__ import annotations

import json
import re
from typing import Any

SITE = "https://www.eidolum.com"
_LINK = re.compile(r"^https://www\.eidolum\.com/([a-z][a-z-]*)/([A-Za-z0-9._-]+)$")
# What the id in a link is called in the text. The rest are "<kind>_id".
_ID_NAME = {"prediction": "call_id", "asset": "symbol"}
SEP = " | "
NOTE_MIN = 40  # a repeated cell this long becomes a numbered note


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
            notes.append(f"{c}: {SITE}/{kind}/{{{same}}}")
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
        notes.append(f"{c}: {SITE}/{kind}/{{{name}}}")
        out_cols.append(name)
    return out_cols, notes


def _table(name: str, rows: list[dict[str, Any]], indent: str) -> list[str]:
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
            lines.extend(_value(k, v, indent + "  "))
    return lines


def _period_table(v: dict[str, Any]) -> bool:
    """A dict of 2+ dicts of plain values with the same keys (career,
    last_12_months, last_2_years...): one row each."""
    subs = list(v.values())
    if len(subs) < 2 or not all(isinstance(x, dict) and x for x in subs):
        return False
    keys = set(subs[0])
    return all(
        set(x) == keys and not any(isinstance(y, (dict, list)) for y in x.values()) for x in subs
    )


def _value(key: str, v: Any, indent: str = "") -> list[str]:
    if isinstance(v, dict) and _period_table(v):
        rows = [{"of": k, **x} for k, x in v.items()]
        return _table(key, rows, indent)
    if isinstance(v, dict):
        # Same-shaped dicts inside (accuracy.career, accuracy.last_2_years...)
        # read as one table each.
        nested = {k: x for k, x in v.items() if isinstance(x, dict) and _period_table(x)}
        if nested:
            lines = []
            rest = {k: x for k, x in v.items() if k not in nested}
            if rest:
                lines.extend(_value(key, rest, indent))
            for k, x in nested.items():
                lines.extend(_value(f"{key}.{k}", x, indent))
            return lines
        flat, lists = _flatten(v)
        lines = []
        if flat:
            if len(flat) <= 12 and all(len(_scalar(x)) <= 80 for x in flat.values()):
                lines.append(f"{indent}{key}: " + ", ".join(f"{k}={_scalar(x)}" for k, x in flat.items()))
            else:
                lines.extend(f"{indent}{key}.{k}: {_scalar(x)}" for k, x in flat.items())
        for k, x in lists.items():
            lines.extend(_value(f"{key}.{k}", x, indent))
        return lines
    if _is_rows(v):
        return _table(key, v, indent)
    if isinstance(v, list):
        if not v:
            return []
        parts = [
            json.dumps(x, separators=(",", ":"), ensure_ascii=False)
            if isinstance(x, (dict, list)) else _scalar(x)
            for x in v
        ]
        return [f"{indent}{key}: " + "; ".join(parts)]
    if v is None:
        return []
    return [f"{indent}{key}: {_scalar(v)}"]


def render(out: dict[str, Any]) -> str:
    """The model-facing text of one answer."""
    lines: list[str] = []
    for k, v in out.items():
        lines.extend(_value(k, v))
    return "\n".join(lines)


def compact_json(out: dict[str, Any]) -> str:
    """The whole answer as JSON without spaces (the floor C1 asks for)."""
    return json.dumps(out, separators=(",", ":"), ensure_ascii=False)
