"""Proof in every answer: what a careful reader needs in order to believe it.

Every tool answer carries the time it was built (`as_of`) and, where the data
allows, the date each source is updated through (`data_through`). Every call
an answer lists carries its seal as one finished phrase (`seal`, e.g.
"sealed 2026-12-13, before its check day") from Eidolum's public sealed
record, and the answer says once what a seal is (`seal_note`) and where to
check it. One phrase rather than three fields keeps answers small and leaves
a reader nothing to assemble wrongly. eidolum_verify_call also carries the
structured fields (seal_status, sealed_on, sealed_before_check_day).

The seal shows that the stored call did not change after it was sealed. It
does not show that the call was right, or that its date is right. Sealing
began on Dec 9, 2026: a call made before then was sealed on that day or
later, not when it was made. Wording follows the brand rules: "sealed" and
"corrected", never "locked" or "tamper-proof".

Pure functions only; server.py does the requests.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any

from .shape import ACCURACY_NOTE, day, site_url

SEAL_START = date(2026, 12, 9)
SEAL_START_WORDS = "Dec 9, 2026"
# The labels route takes up to this many call ids per request.
LABELS_MAX_IDS = 200

SEAL_NOTE = (
    "Eidolum seals every call with a public timestamp so a later change would show. "
    "Sealing began on Dec 9, 2026: a call made before then was sealed on that day or "
    "later, not when it was made."
)
RECORD_URL = site_url("/record")

SEALED, CORRECTED, NOT_SEALED = "sealed", "corrected", "not sealed yet"
SEAL_WORDS = (SEALED, CORRECTED, NOT_SEALED)
# The API's label -> the word an answer uses.
_LABELS = {"locked": SEALED, "corrected": CORRECTED}

# The one shape a listed call's `seal` takes (quality/invariants.py checks it).
SEAL_PHRASE_RE = re.compile(
    r"^(?:sealed(?: (\d{4}-\d{2}-\d{2})(?:, (?:before|after) its check day)?)?"
    r"|corrected after sealing(?: on (\d{4}-\d{2}-\d{2}))?"
    r"|not sealed yet)$"
)

_CALL_URL_RE = re.compile(r"^https://www\.eidolum\.com/prediction/(\d{1,12})$")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def check_url(call_id: int) -> str:
    """The page on eidolum.com that checks one call's seal."""
    return site_url(f"/record/check/{int(call_id)}")


def words_date(iso: str | None) -> str | None:
    """'2026-12-13' -> 'Dec 13, 2026', the way the site and the card write a date."""
    if not isinstance(iso, str) or not re.match(r"^\d{4}-\d{2}-\d{2}", iso):
        return None
    y, m, d = int(iso[:4]), int(iso[5:7]), int(iso[8:10])
    if not 1 <= m <= 12:
        return None
    return f"{_MONTHS[m - 1]} {d}, {y}"


def as_of(now: datetime | None = None) -> str:
    """When the answer was built, in UTC, to the second."""
    t = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return t.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── seal status on every listed call ────────────────────────────────────────


def call_rows(obj: Any) -> list[tuple[dict[str, Any], int]]:
    """Every call row in an answer, with its id: a dict whose eidolum_url is a
    call page (/prediction/{id}), or one that names its call in `call_id`
    (a row whose eidolum_url is the forecaster's). Forecaster, stock and board
    links are not calls and are skipped."""
    found: list[tuple[dict[str, Any], int]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            m = _CALL_URL_RE.match(node.get("eidolum_url") or "") if isinstance(node.get("eidolum_url"), str) else None
            cid = node.get("call_id")
            if m:
                found.append((node, int(m.group(1))))
            elif isinstance(cid, int) and not isinstance(cid, bool) and cid > 0:
                found.append((node, cid))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(obj)
    return found


def call_ids(obj: Any) -> list[int]:
    """The distinct call ids an answer lists, in the order they appear."""
    seen: dict[int, None] = {}
    for _, pid in call_rows(obj):
        seen.setdefault(pid, None)
    return list(seen)


def chunks(ids: list[int], size: int = LABELS_MAX_IDS) -> list[list[int]]:
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def labels_usable(b: Any) -> bool:
    """A /api/record/labels body we may read "not sealed yet" from. The route
    answers 200 with empty labels when its seal table cannot be read; then
    `available` is False (or, from an API that does not send `available`
    yet, `verified_at` is empty). Such a body means "unknown"."""
    if not isinstance(b, dict) or not isinstance(b.get("labels"), dict):
        return False
    if "available" in b:
        return b["available"] is True
    return isinstance(b.get("verified_at"), str) and bool(b["verified_at"])


def merge_labels(bodies: list[Any]) -> dict[str, Any] | None:
    """Several /api/record/labels answers as one. None when any is unusable,
    so a half or blind answer never marks a sealed call 'not sealed yet'."""
    labels: dict[str, Any] = {}
    seals: dict[str, Any] = {}
    verified = None
    for b in bodies:
        if not labels_usable(b):
            return None
        labels.update(b["labels"])
        if isinstance(b.get("seals"), dict):
            seals.update(b["seals"])
        verified = verified or b.get("verified_at")
    return {"labels": labels, "seals": seals, "verified_at": verified}


def seal_phrase(word: str, on: str | None, before: bool | None) -> str:
    """One call's seal as a finished phrase: "sealed 2026-12-13, before its
    check day", "sealed 2026-12-09, after its check day", "sealed 2026-12-13"
    (check day unknown), "corrected after sealing on 2026-12-09" or
    "not sealed yet"."""
    if word == SEALED:
        if not on:
            return SEALED
        when = ", before its check day" if before is True else ", after its check day" if before is False else ""
        return f"sealed {on}{when}"
    if word == CORRECTED:
        return f"corrected after sealing on {on}" if on else "corrected after sealing"
    return NOT_SEALED


def seal_fields(call_id: int, body: dict[str, Any]) -> dict[str, Any]:
    """The seal of one listed call: {"seal": <phrase>}."""
    key = str(call_id)
    word = _LABELS.get((body.get("labels") or {}).get(key))
    if word is None:
        return {"seal": NOT_SEALED}
    on, before = None, None
    s = (body.get("seals") or {}).get(key)
    if isinstance(s, dict):
        on = day(s.get("sealed_at"))
        if on and isinstance(s.get("before_check_day"), bool):
            before = s["before_check_day"]
    return {"seal": seal_phrase(word, on, before)}


def apply_seals(answer: dict[str, Any], body: dict[str, Any] | None, per_call_links: bool = False) -> bool:
    """Write the seal fields into every call row of an answer and the one
    seal_note at the top. Returns False (and writes nothing) when there are no
    calls or no usable labels: no field is better than a false one."""
    rows = call_rows(answer)
    if not rows or body is None:
        return False
    for row, pid in rows:
        row.update(seal_fields(pid, body))
        if per_call_links:
            row["seal_check_url"] = check_url(pid)
    answer["seal_note"] = SEAL_NOTE
    answer.setdefault("seal_check_url", RECORD_URL)
    return True


# ── dates ────────────────────────────────────────────────────────────────────


def data_through(freshness: Any) -> dict[str, str] | None:
    """{'Wall St': '2026-12-17', 'YouTube': ..., 'X': ...} from a
    data_freshness list: the newest call Eidolum has from each source."""
    if not isinstance(freshness, list):
        return None
    out = {
        f["source"]: f["updated_through"]
        for f in freshness
        if isinstance(f, dict) and isinstance(f.get("source"), str) and isinstance(f.get("updated_through"), str)
    }
    return out or None


# ── one call's seal (eidolum_verify_call) ───────────────────────────────────

_DIRECTIONS = {"bullish": "up", "bearish": "down", "neutral": "neutral"}
_RESULTS = {"hit": "right", "correct": "right", "near": "close", "miss": "wrong",
            "incorrect": "wrong", "pending": "open"}

HOW_TO_CHECK = [
    "Open this call's check page on eidolum.com.",
    "Download the sealed group's file and its timestamp proof from that page.",
    "Hash the list the way the file explains: the result must equal the seal, and this "
    "call's fingerprint must be in it.",
    "Update the timestamp with the free OpenTimestamps tool, then open it: it names a Bitcoin "
    "block, and that block on any block explorer must show the same value. That shows the seal "
    "existed by the block's time.",
]

NOT_YET_SUMMARY = (
    "Not sealed yet: this call is newer than the last sealed group. A group is sealed "
    "once all of its calls are at least a day old, which can take a few days."
)


def _seal_summary(status: str, sealed_on: str | None, before: bool | None,
                  call_date: str | None) -> str:
    on = words_date(sealed_on)
    if status == "not_yet" or on is None:
        return NOT_YET_SUMMARY
    if status == "changed":
        return (
            f"Sealed on {on} and corrected after that, so the stored call no longer matches "
            "its seal. Eidolum's record page says what changed once the correction is written up."
        )
    if status == "deleted":
        return f"Sealed on {on} and later removed from Eidolum's calls."
    made_before = isinstance(call_date, str) and call_date < SEAL_START.isoformat()
    if before is True:
        if made_before:
            return f"Sealed on {on}, after it was made and before its check day; unchanged since."
        return f"Sealed on {on}, before its check day; unchanged since."
    if before is False:
        if made_before:
            return f"Sealed on {on}, after it was made and after its check day; unchanged since."
        return f"Sealed on {on}, after its check day; unchanged since."
    if made_before:
        return f"Sealed on {on}, after it was made; unchanged since."
    return f"Sealed on {on}; unchanged since."


_STATUS_WORDS = {"locked": SEALED, "changed": CORRECTED, "deleted": CORRECTED, "not_yet": NOT_SEALED}


def verify_call(call_id: int, check: dict[str, Any], verified_at: Any = None) -> dict[str, Any]:
    """GET /api/record/check/{id} as a plain answer. Leaves out the call's
    target price, source link and timestamps (third-party data)."""
    status = check.get("status")
    call = check.get("call") if isinstance(check.get("call"), dict) else {}
    sealed_on = day(check.get("locked_at")) if status in ("locked", "changed", "deleted") else None
    before = check.get("sealed_before_check_day")
    before = before if isinstance(before, bool) and sealed_on else None
    call_date = day(call.get("prediction_date"))
    fid = call.get("forecaster_id")
    out: dict[str, Any] = {
        "call_id": int(call_id),
        "who": {k: v for k, v in {
            "id": fid,
            "name": call.get("forecaster_name"),
            "eidolum_url": site_url(f"/forecaster/{int(fid)}") if isinstance(fid, int) else None,
        }.items() if v is not None} or None,
        "stock": call.get("ticker"),
        "direction": _DIRECTIONS.get(str(call.get("direction") or "").lower()),
        "call_date": call_date,
        "window_days": call.get("window_days") if isinstance(call.get("window_days"), int) else None,
        "check_date": day(check.get("check_day")),
        "result": _RESULTS.get(str(call.get("outcome") or "").lower()),
        "seal": seal_phrase(_STATUS_WORDS.get(status, NOT_SEALED), sealed_on, before),
        "seal_status": _STATUS_WORDS.get(status, NOT_SEALED),
        "removed": True if status == "deleted" else None,
        "made_before_sealing_began": True if (isinstance(call_date, str) and call_date < SEAL_START.isoformat()) else None,
        "sealed_on": sealed_on,
        "sealed_before_check_day": before,
        "seal_group": check.get("batch_no") if isinstance(check.get("batch_no"), int) and sealed_on else None,
        "fingerprint": check.get("fingerprint") if isinstance(check.get("fingerprint"), str) and sealed_on else None,
        "verified_at": verified_at if isinstance(verified_at, str) else None,
        "summary": _seal_summary(status or "", sealed_on, before, call_date),
        "what_a_seal_shows": (
            "A seal shows the stored call has not changed since the seal. It does not show "
            "that the call was right, or that its date is right."
        ),
        "how_to_check_yourself": HOW_TO_CHECK if sealed_on else None,
        "seal_note": SEAL_NOTE,
        "eidolum_url": site_url(f"/prediction/{int(call_id)}"),
        "seal_check_url": check_url(call_id),
    }
    if status == "deleted":
        out["eidolum_url"] = RECORD_URL
    return {k: v for k, v in out.items() if v is not None}


def parse_call_ref(call_id: Any, call_url: Any) -> int | None:
    """The call id from a number or an Eidolum call link (/prediction/{id} or
    /record/check/{id}, with or without www). None when neither reads."""
    ids: set[int] = set()
    if isinstance(call_id, int) and not isinstance(call_id, bool):
        ids.add(call_id)
    if isinstance(call_url, str) and call_url.strip():
        u = call_url.strip()
        m = re.match(
            r"^(?:https?://)?(?:www\.)?eidolum\.com/(?:prediction|record/check)/(\d{1,12})/?(?:[?#].*)?$", u
        ) or re.match(r"^(\d{1,12})$", u)
        if not m:
            return None
        ids.add(int(m.group(1)))
    return ids.pop() if len(ids) == 1 else None


# ── the method, readable by a machine ───────────────────────────────────────

METHOD_VERSION = "2026-12"
# Where the numbers come from. Plain text, not a link: answers link only to
# eidolum.com (shape.assert_safe).
EVAL_SOURCE = (
    "Public repository nimrodryder/llm-classifier-eval on GitHub, REPORT.md at commit 8e20685 "
    "(Dec 10, 2026)."
)


def method(freshness: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """How Eidolum reads, checks and seals calls, with its limits and the one
    measured error rate it has. The same text is the eidolum://method resource."""
    through = data_through(freshness) or {}
    limits = [
        {"since": SEAL_START.isoformat(),
         "limit": "Sealing began on Dec 9, 2026: a call made before then was sealed on that day "
                  "or later, not when it was made."},
        {"since": None,
         "limit": "Each source is updated only through the date in data_through"
                  + (" (" + ", ".join(f"{k} {v}" for k, v in through.items()) + ")" if through else "")
                  + ". A month Eidolum did not collect is not a quiet month."},
        {"since": None,
         "limit": "Wall St calls come from outside data feeds and are shown only as checked "
                  "results, never as the original data."},
        {"since": "2026-12-18",
         "limit": "Some YouTube call dates are the day Eidolum processed the video rather than the "
                  "day it was published. A correction is in progress."},
        {"since": None,
         "limit": "A seal shows the stored call has not changed since the seal. It does not show "
                  "that the call was right, or that its date is right."},
        {"since": None,
         "limit": "Calls changed after sealing are marked corrected. The record page lists the "
                  "written-up corrections; some are not written up yet."},
    ]
    return {
        "method_version": METHOD_VERSION,
        "what_a_call_is": (
            "A public statement by a named forecaster that one stock or coin will go up or down, "
            "from a Wall St rating change, a YouTube video or an X post, with the date it was made."
        ),
        "direction_and_window": (
            "Direction is up or down as stated (a buy or upgrade is up, a sell or downgrade is down); "
            "a few calls are neutral (the stock will stay about flat). "
            "The time window is the one the forecaster gave; without one, Eidolum uses a standard "
            "length for that kind of call (for example 90 days for a rating change, 12 months for a "
            "price target). The call is checked against the stock's price when its window ends."
        ),
        "right_close_wrong": (
            "Right: the stock reached the stated target, or ended within a set distance of it "
            "(2% to 10%, wider for longer windows) after moving the stated way; with no target, it "
            "moved the stated way. Close: it moved the stated way by a set minimum but fell short of "
            "that. Wrong: anything else. A neutral call (the stock will stay about flat) is right when "
            "the stock ends within 5% of where it started and close within 10%. " + ACCURACY_NOTE
        ),
        "proven_record": (
            "One verdict per record, judged on the forecaster's whole history. 'Proven record': "
            "30+ checked calls, right at least half the time, and their calls to rise beat the "
            "S&P 500 on 30+ calls with a 3-month result. 'Not proven yet': fewer than 30 checked "
            "calls, or fewer than 30 calls to rise with a 3-month result. 'Weak record': enough "
            "calls, but under half right or behind the S&P 500. The verdict is about the record, "
            "never about a stock."
        ),
        "always_up_comparison": (
            "Each record is set against simply saying 'up' every time over the same calls, because "
            "stocks rise more often than they fall."
        ),
        "seal": (
            "Calls are sealed in groups: each call's fields are fingerprinted, the fingerprints are "
            "chained into one seal per group, and the seal is timestamped in public (OpenTimestamps). "
            "Anyone can download a group's file and its proof from eidolum.com and recompute it. "
            "Eidolum re-checks every sealed call at least once a day and marks any that changed as "
            "corrected."
        ),
        "corrections": (
            "Calls changed after sealing are marked corrected, and the record page lists the "
            "corrections that have been written up."
        ),
        "corrections_url": RECORD_URL,
        "measured_error": {
            "what_it_measures": (
                "Whether a YouTube or X quote is a checkable call at all. A language-model judge "
                "decides this for YouTube and X calls collected since Dec 10, 2026."
            ),
            "held_out_test": {"agreed_with_human_labels_pct": 87, "range_95_pct": "80-93",
                              "rows": 121, "precision_pct": 83, "recall_pct": 75},
            "held_out_test_without_disputed_labels": {"agreed_with_human_labels_pct": 91,
                                                      "range_95_pct": "85-95", "rows": 109},
            "later_check_on_new_rows": {
                "agreed_with_human_labels_pct": 73, "range_95_pct": "57-90", "rows": 30,
                "note": "It accepted no non-call here, but it turned away 8 quotes the labeller "
                        "had marked as calls.",
            },
            "limits": (
                "One person labelled every row; the rows were picked from calls an older filter had "
                "accepted, not at random, so these are not the share of good calls on the site. "
                "Calls collected before Dec 10, 2026 passed an older filter whose error rate on live "
                "data is not measured."
            ),
            "not_measured": (
                "Ticker and target reading: not measured. The result check itself is arithmetic on "
                "prices, not a model."
            ),
            "source": EVAL_SOURCE,
        },
        "known_limits": limits,
    }


def method_markdown(m: dict[str, Any] | None = None) -> str:
    """The method as Markdown for the eidolum://method resource."""
    m = m or method()
    me = m["measured_error"]
    t, td, f = me["held_out_test"], me["held_out_test_without_disputed_labels"], me["later_check_on_new_rows"]
    lines = [
        f"# How Eidolum checks stock calls (method {m['method_version']})",
        "",
        "## What a call is",
        m["what_a_call_is"],
        "",
        "## Direction and time window",
        m["direction_and_window"],
        "",
        "## Right, close, wrong",
        m["right_close_wrong"],
        "",
        "## Proven record",
        m["proven_record"],
        "",
        "## Always saying up",
        m["always_up_comparison"],
        "",
        "## The seal",
        m["seal"],
        "",
        SEAL_NOTE,
        "",
        "## Corrections",
        m["corrections"] + " " + m["corrections_url"],
        "",
        "## Measured error",
        me["what_it_measures"],
        "",
        f"- Held-out test: agreed with human labels on {t['agreed_with_human_labels_pct']}% of "
        f"{t['rows']} rows (95% range {t['range_95_pct']}%; precision {t['precision_pct']}%, "
        f"recall {t['recall_pct']}%).",
        f"- Same test without disputed labels: {td['agreed_with_human_labels_pct']}% of {td['rows']} "
        f"rows (95% range {td['range_95_pct']}%).",
        f"- Later check on new rows: {f['agreed_with_human_labels_pct']}% of {f['rows']} rows "
        f"(95% range {f['range_95_pct']}%). {f['note']}",
        f"- {me['limits']}",
        f"- {me['not_measured']}",
        f"- Source: {me['source']}",
        "",
        "## Known limits",
    ]
    for lim in m["known_limits"]:
        lines.append(f"- {lim['limit']}" + (f" (since {lim['since']})" if lim.get("since") else ""))
    lines += ["", "Eidolum reports what public forecasters said and how those calls turned out. "
              "Past accuracy does not predict future results. This is not investment advice.", ""]
    return "\n".join(lines)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def sealed_record(status: Any) -> dict[str, Any] | None:
    """GET /api/record/status as counts (no percentages): how much is sealed,
    when, and how many sealed calls were corrected after."""
    if not isinstance(status, dict) or not status.get("available"):
        return None

    def n(k: str) -> int | None:
        v = status.get(k)
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    changed, deleted = n("changed"), n("deleted")
    out = {
        "groups_sealed": n("batches"),
        "calls_sealed": n("calls_locked"),
        "groups_with_public_timestamp": n("batches_stamped"),
        "first_sealed_on": day(status.get("first_locked_at")),
        "last_sealed_on": day(status.get("last_locked_at")),
        "sealed_calls_corrected_since": (changed or 0) + (deleted or 0)
        if changed is not None or deleted is not None else None,
        "last_checked_at": status.get("verified_at") if isinstance(status.get("verified_at"), str) else None,
        "eidolum_url": RECORD_URL,
    }
    return {k: v for k, v in out.items() if v is not None}
