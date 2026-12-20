"""Proof in every answer (proof.py): seal status on every listed call, the
time each answer was built and the date each source is updated through, the
"was this call changed" tool, and the method with its measured error rate."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
import pytest
from mcp import Client

from eidolum_mcp import proof, shape
from eidolum_mcp import server as server_mod
from eidolum_mcp.client import EidolumClient
from eidolum_mcp.server import build_server
from quality.invariants import problems
from tests.test_tools import (
    CORRECTED_ID,
    TODAY,
    FakeAPI,
    assert_no_leaks,
    call,
    data,
    fx,
)

CALL_TOOLS = [
    ("eidolum_get_forecaster", {"forecaster": "1106"}),
    ("eidolum_ticker_calls", {"ticker": "AAPL"}),
    ("eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"}),
    ("eidolum_recently_scored", {}),
    ("eidolum_watchlist", {"forecasters": ["1106"]}),
]
EVERY_TOOL = CALL_TOOLS + [
    ("eidolum_portfolio_check", {"tickers": ["AAPL"]}),
    ("eidolum_search_forecasters", {"query": "miller"}),
    ("eidolum_leaderboard", {}),
    ("eidolum_overview", {}),
    ("eidolum_source_showdown", {}),
    ("eidolum_top_calls_now", {}),
    ("eidolum_decided_soon", {}),
    ("eidolum_compare", {"first": "1106", "second": "8188"}),
    ("eidolum_video_check", {"url": "https://youtu.be/dQw4w9WgXcQ"}),
    ("eidolum_verify_call", {"call_id": 781573}),
]


def _with_check(body: Any = None, status: int = 200) -> FakeAPI:
    return FakeAPI({"/api/record/check/781573": (status, fx("record_check") if body is None else body)})


# ── every answer: when it was built, and how fresh each source is ───────────


@pytest.mark.parametrize("tool,args", EVERY_TOOL)
async def test_every_answer_says_when_it_was_built_and_passes_the_rules(tool, args):
    api = _with_check()
    api.routes["/api/forecaster/1106/on-ticker/WAL"] = (200, fx("on_ticker"))
    out = data(await call(api, tool, args))
    # G4: the one-sentence answer comes first where there is one; as_of right after.
    keys = [k for k in out if k != "answer"]
    assert list(out)[0] in ("answer", "as_of") and keys[0] == "as_of"
    assert out["as_of"].endswith("Z") and "T" in out["as_of"]
    if tool == "eidolum_verify_call":
        # One call's seal rests on no source's dates: as_of and verified_at say when.
        assert "data_through" not in out and out["verified_at"]
    else:
        assert out["data_through"], tool  # the fixture summary has all three sources
        assert set(out["data_through"]) <= {"Wall St", "YouTube", "X"}
    assert problems(out, whole=True) == [], (tool, problems(out, whole=True))
    assert_no_leaks(out)


async def test_as_of_is_the_server_clock():
    from datetime import datetime, timezone

    fixed = datetime(2026, 12, 20, 6, 30, 5, 123456, tzinfo=timezone.utc)
    server = build_server(client_factory=FakeAPI().client, today=lambda: TODAY, now=lambda: fixed,
                          report_usage=False)
    async with Client(server) as c:
        out = (await c.call_tool("eidolum_leaderboard", {})).structured_content
    assert out["as_of"] == "2026-12-20T06:30:05Z"


async def test_data_through_reuses_the_answers_own_freshness():
    api = FakeAPI()
    out = data(await call(api, "eidolum_recently_scored", {}))
    assert out["data_through"] == proof.data_through(out["data_freshness"])
    # No second request for the same summary.
    assert [r.url.path for r in api.requests].count("/api/activity/scored-summary") == 1


# ── seal status on every listed call ────────────────────────────────────────


@pytest.mark.parametrize("tool,args", CALL_TOOLS)
async def test_every_listed_call_carries_its_seal(tool, args):
    out = data(await call(FakeAPI(), tool, args))
    rows = proof.call_rows(out)
    assert rows, tool
    for row, pid in rows:
        m = proof.SEAL_PHRASE_RE.match(row["seal"])
        assert m, row["seal"]
        if row["seal"] != proof.NOT_SEALED:
            assert (m.group(1) or m.group(2)) in ("2026-12-09", "2026-12-13")
            assert row["seal"].endswith("check day") or row["seal"].startswith("corrected")
        # One phrase, nothing to assemble: the structured fields stay out of lists.
        assert "sealed_on" not in row and "sealed_before_check_day" not in row
    assert out["seal_note"] == proof.SEAL_NOTE
    assert out["seal_check_url"] == "https://www.eidolum.com/record"


async def test_labels_are_read_once_per_answer_for_all_its_calls():
    api = FakeAPI()
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "AAPL"}))
    asked = [r for r in api.requests if r.url.path == "/api/record/labels"]
    assert len(asked) == 1
    sent = asked[0].url.params["ids"].split(",")
    assert sorted(int(i) for i in sent) == sorted(proof.call_ids(out))


def test_api_labels_map_to_one_seal_phrase():
    body = {
        "labels": {"1": "locked", "2": "corrected"},
        "seals": {"1": {"sealed_at": "2026-12-09T11:06:12+00:00", "before_check_day": False},
                  "2": {"sealed_at": "2026-12-13T05:00:02+00:00", "before_check_day": None}},
    }
    assert proof.seal_fields(1, body) == {"seal": "sealed 2026-12-09, after its check day"}
    assert proof.seal_fields(2, body) == {"seal": "corrected after sealing on 2026-12-13"}
    assert proof.seal_fields(3, body) == {"seal": "not sealed yet"}
    body["labels"]["4"] = "locked"
    body["seals"]["4"] = {"sealed_at": "2026-12-13T05:00:02+00:00", "before_check_day": True}
    assert proof.seal_fields(4, body) == {"seal": "sealed 2026-12-13, before its check day"}
    # A null "before" from the API is left out, never guessed.
    body["labels"]["5"] = "locked"
    body["seals"]["5"] = {"sealed_at": "2026-12-13T05:00:02+00:00", "before_check_day": None}
    assert proof.seal_fields(5, body) == {"seal": "sealed 2026-12-13"}
    for p in ("sealed 2026-12-09, after its check day", "sealed 2026-12-13, before its check day",
              "sealed 2026-12-13", "corrected after sealing on 2026-12-09", "not sealed yet"):
        assert proof.SEAL_PHRASE_RE.match(p), p
    for bad in ("sealed", "corrected", "locked 2026-12-09", "sealed 2026-12-09, before check day"):
        assert bad == "sealed" or not proof.SEAL_PHRASE_RE.match(bad), bad


async def test_a_corrected_and_a_not_yet_sealed_call_are_marked_so():
    api = FakeAPI()
    out = data(await call(api, "eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"}))
    by = {pid: row for row, pid in proof.call_rows(out)}
    assert by[CORRECTED_ID]["seal"].startswith("corrected after sealing on ")
    # Every call in this fixture is older than the last sealed group.
    assert all(r["seal"] != "not sealed yet" for r in by.values())
    fresh = {"/api/forecaster/1106/on-ticker/WAL": (200, {
        **fx("on_ticker"),
        "calls": [{"id": 790001, "direction": "bullish", "outcome": "pending",
                   "prediction_date": "2026-12-19T10:00:00", "evaluation_date": "2027-03-19T10:00:00",
                   "window_days": 90}],
    })}
    out = data(await call(FakeAPI(fresh), "eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"}))
    (row, _), = proof.call_rows(out)
    assert row["seal"] == "not sealed yet"
    assert row["seal_check_url"] == "https://www.eidolum.com/record/check/790001"


async def test_one_call_answers_link_each_calls_check_page():
    out = data(await call(FakeAPI(), "eidolum_check_call", {"forecaster": "1106", "ticker": "WAL"}))
    for row, pid in proof.call_rows(out):
        assert row["seal_check_url"] == f"https://www.eidolum.com/record/check/{pid}"
    # Lists of many calls link the record page once, not every call.
    out = data(await call(FakeAPI(), "eidolum_ticker_calls", {"ticker": "AAPL"}))
    assert all("seal_check_url" not in row for row, _ in proof.call_rows(out))


@pytest.mark.parametrize("status", [500, 404, 429])
async def test_a_failing_seal_service_never_breaks_or_falsifies_an_answer(status):
    api = FakeAPI({"/api/record/labels": (status, {"detail": "boom"})})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "AAPL"}))
    assert out["call_counts"]
    assert "seal_note" not in out
    assert all("seal" not in row for row, _ in proof.call_rows(out))
    # The answer goes out; the sweep still reports the missing proof.
    assert [p for p in problems(out, whole=True)] == [
        f"$: lists {len(proof.call_rows(out))} call(s) but has no seal_note"]


async def test_a_half_answer_from_the_seal_service_writes_nothing():
    ok = {"available": True, "labels": {"1": "locked"}, "seals": {}, "verified_at": "x"}
    assert proof.merge_labels([ok, None]) is None
    merged = proof.merge_labels([ok, {"available": True, "labels": {"201": "corrected"}, "seals": {}}])
    assert merged["labels"] == {"1": "locked", "201": "corrected"} and merged["verified_at"] == "x"


BLIND = {"labels": {}, "seals": {}, "verified_at": None}  # seal table unreadable, still 200


@pytest.mark.parametrize("body", [
    {**BLIND, "available": False},
    BLIND,                                                     # an API that sends no `available` yet
    {**BLIND, "available": False, "verified_at": "2026-12-19T07:01:08Z"},
])
def test_a_blind_labels_answer_is_unknown_not_unsealed(body):
    assert proof.merge_labels([body]) is None
    ok = {"available": True, "labels": {"1": "locked"}, "seals": {}, "verified_at": "x"}
    assert proof.merge_labels([ok, body]) is None              # one blind chunk of several


async def test_a_blind_seal_service_marks_no_call_not_sealed_yet():
    api = FakeAPI({"/api/record/labels": (200, {**BLIND, "available": False})})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "AAPL"}))
    assert out["call_counts"] and "seal_note" not in out
    assert all("seal" not in row for row, _ in proof.call_rows(out))


def test_more_than_200_calls_go_in_several_requests():
    ids = list(range(1, 451))
    assert [len(c) for c in proof.chunks(ids)] == [200, 200, 50]


async def test_a_slow_seal_service_is_cut_off(monkeypatch):
    monkeypatch.setattr(server_mod, "PROOF_BUDGET_SECONDS", 0.2)
    api = FakeAPI()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/record/labels":
            await asyncio.sleep(2)
        return api.handler(request)

    def factory() -> EidolumClient:
        return EidolumClient(base_url="https://api.test", transport=httpx.MockTransport(handler),
                             retry_pause=0)

    server = build_server(client_factory=factory, today=lambda: TODAY, report_usage=False)
    started = time.monotonic()
    async with Client(server) as c:
        r = await c.call_tool("eidolum_ticker_calls", {"ticker": "AAPL"})
    assert time.monotonic() - started < 1.5
    out = data(r)
    assert "seal_note" not in out and all("seal" not in row for row, _ in proof.call_rows(out))


async def test_answers_without_calls_carry_no_seal_note():
    for tool in ("eidolum_leaderboard", "eidolum_search_forecasters", "eidolum_overview"):
        args = {"query": "miller"} if tool == "eidolum_search_forecasters" else {}
        out = data(await call(FakeAPI(), tool, args))
        assert not proof.call_rows(out) and "seal_note" not in out, tool


# ── was this call changed? (eidolum_verify_call) ────────────────────────────


async def test_verify_a_sealed_call_by_number():
    api = _with_check()
    out = data(await call(api, "eidolum_verify_call", {"call_id": 781573}))
    assert_no_leaks(out)
    assert out["call_id"] == 781573
    assert out["who"] == {"id": 1106, "name": "Nathan Race",
                          "eidolum_url": "https://www.eidolum.com/forecaster/1106"}
    assert (out["stock"], out["direction"], out["call_date"], out["window_days"]) == ("NVDA", "up", "2026-12-12", 90)
    assert (out["check_date"], out["result"]) == ("2027-03-13", "open")
    assert out["seal"] == "sealed 2026-12-13, before its check day"
    assert (out["seal_status"], out["sealed_on"], out["sealed_before_check_day"]) == ("sealed", "2026-12-13", True)
    assert out["seal_group"] == 148 and out["fingerprint"].startswith("9f2c")
    assert out["verified_at"] == "2026-12-19T07:01:08Z"
    assert out["summary"] == "Sealed on Dec 13, 2026, before its check day; unchanged since."
    assert len(out["how_to_check_yourself"]) == 4
    assert "fingerprint must be in it" in out["how_to_check_yourself"][2]
    assert "does not show that the call was right" in out["what_a_seal_shows"]
    assert out["seal_check_url"] == "https://www.eidolum.com/record/check/781573"
    assert out["eidolum_url"] == "https://www.eidolum.com/prediction/781573"
    text = json.dumps(out)
    for leaked in ("380", "vendor.example", "timestamp_seconds", "timestamp_sec", "target"):
        assert leaked not in text, leaked


@pytest.mark.parametrize("ref", [
    "https://www.eidolum.com/prediction/781573",
    "eidolum.com/prediction/781573",
    "https://www.eidolum.com/record/check/781573?x=1",
    "781573",
])
async def test_verify_by_link(ref):
    out = data(await call(_with_check(), "eidolum_verify_call", {"call_url": ref}))
    assert out["call_id"] == 781573


@pytest.mark.parametrize("args,words", [
    ({}, "Pass the call's number"),
    ({"call_url": "https://example.com/prediction/781573"}, "not an Eidolum call link"),
    ({"call_url": "https://www.eidolum.com/forecaster/1106"}, "not an Eidolum call link"),
    ({"call_id": 781573, "call_url": "https://www.eidolum.com/prediction/1"}, "same call"),
])
async def test_verify_bad_input_says_what_to_pass(args, words):
    api = _with_check()
    res = await call(api, "eidolum_verify_call", args)
    assert res.is_error and words in res.content[0].text
    assert api.requests == []


async def test_verify_both_forms_of_the_same_call_is_fine():
    out = data(await call(_with_check(), "eidolum_verify_call",
                          {"call_id": 781573, "call_url": "https://www.eidolum.com/prediction/781573"}))
    assert out["call_id"] == 781573


async def test_verify_a_call_made_before_sealing_began():
    body = {**fx("record_check"), "locked_at": "2026-12-09T11:06:12+00:00", "batch_no": 120,
            "check_day": "2025-06-01T00:00:00", "sealed_before_check_day": False,
            "call": {**fx("record_check")["call"], "prediction_date": "2025-03-01T00:00:00", "outcome": "hit"}}
    out = data(await call(_with_check(body), "eidolum_verify_call", {"call_id": 781573}))
    assert out["summary"] == "Sealed on Dec 9, 2026, after it was made and after its check day; unchanged since."
    assert out["result"] == "right" and out["sealed_before_check_day"] is False
    assert problems(out, whole=True) == []


async def test_verify_a_corrected_call():
    body = {**fx("record_check"), "status": "changed"}
    out = data(await call(_with_check(body), "eidolum_verify_call", {"call_id": 781573}))
    assert out["seal"] == "corrected after sealing on 2026-12-13" and out["seal_status"] == "corrected"
    assert "removed" not in out
    assert out["summary"].startswith("Sealed on Dec 13, 2026 and corrected after that")
    assert "every" not in out["summary"].lower()  # never "every correction is listed"


async def test_verify_a_removed_call():
    body = {k: v for k, v in fx("record_check").items() if k not in ("call", "check_day", "sealed_before_check_day")}
    body["status"] = "deleted"
    out = data(await call(_with_check(body), "eidolum_verify_call", {"call_id": 781573}))
    assert out["seal_status"] == "corrected" and out["removed"] is True and "removed" in out["summary"]
    assert out["eidolum_url"] == "https://www.eidolum.com/record"


async def test_verify_a_call_not_sealed_yet():
    body = {"prediction_id": 781573, "status": "not_yet"}
    out = data(await call(_with_check(body), "eidolum_verify_call", {"call_id": 781573}))
    assert out["seal"] == "not sealed yet"
    for k in ("sealed_on", "seal_group", "fingerprint", "how_to_check_yourself", "sealed_before_check_day"):
        assert k not in out
    assert "a day old" in out["summary"]
    assert problems(out, whole=True) == []


@pytest.mark.parametrize("route", [(404, {"detail": "No such call"}), (200, {"prediction_id": 781573, "status": "unknown"})])
async def test_verify_a_number_no_call_has(route):
    res = await call(FakeAPI({"/api/record/check/781573": route}), "eidolum_verify_call", {"call_id": 781573})
    assert res.is_error and "no call number 781573" in res.content[0].text


@pytest.mark.parametrize("route", [(500, {"detail": "boom"}), (200, {"status": "unavailable"})])
async def test_verify_when_the_record_cannot_be_read_says_try_again(route):
    res = await call(FakeAPI({"/api/record/check/781573": route}), "eidolum_verify_call", {"call_id": 781573})
    assert res.is_error and "try again" in res.content[0].text.lower()


def test_the_guard_still_blocks_what_the_check_route_sends():
    raw = fx("record_check")
    with pytest.raises(shape.UnsafeOutput):
        shape.assert_safe(raw)
    with pytest.raises(shape.UnsafeOutput):
        shape.assert_safe({"call": {"source_url": "https://www.youtube.com/watch?v=x"}})
    shape.assert_safe(proof.verify_call(781573, raw, "2026-12-19T07:01:08Z"))


# ── the method, readable by a machine ───────────────────────────────────────


async def test_overview_carries_the_method_and_the_sealed_record():
    out = data(await call(FakeAPI(), "eidolum_overview", {}))
    m = out["method"]
    assert m["method_version"] == proof.METHOD_VERSION
    me = m["measured_error"]
    assert me["held_out_test"] == {"agreed_with_human_labels_pct": 87, "range_95_pct": "80-93",
                                   "rows": 121, "precision_pct": 83, "recall_pct": 75}
    assert me["held_out_test_without_disputed_labels"]["agreed_with_human_labels_pct"] == 91
    assert me["later_check_on_new_rows"]["agreed_with_human_labels_pct"] == 73
    assert "not measured" in me["not_measured"].lower()
    assert "://" not in me["source"]
    assert any("Dec 9, 2026" in lim["limit"] for lim in m["known_limits"])
    assert any("processed the video" in lim["limit"] for lim in m["known_limits"])
    assert m["corrections_url"] == "https://www.eidolum.com/record"
    assert out["sealed_record"] == {
        "groups_sealed": 149, "calls_sealed": 733055, "groups_with_public_timestamp": 149,
        "first_sealed_on": "2026-12-09", "last_sealed_on": "2026-12-19",
        "sealed_calls_corrected_since": 3018, "last_checked_at": "2026-12-19T07:01:08Z",
        "eidolum_url": "https://www.eidolum.com/record",
    }
    assert "%" not in json.dumps(out["sealed_record"])
    text = json.dumps(m).lower()
    for banned in ("locked", "tamper", "blockchain", "guarantee", "every correction"):
        assert banned not in text, banned


async def test_overview_without_the_sealed_record_still_answers():
    out = data(await call(FakeAPI({"/api/record/status": (500, {})}), "eidolum_overview", {}))
    assert "sealed_record" not in out and out["method"]


async def test_method_resource_is_the_same_method_as_markdown():
    server = build_server(client_factory=FakeAPI().client, today=lambda: TODAY, report_usage=False)
    async with Client(server) as c:
        res = await c.read_resource("eidolum://method")
    text = res.contents[0].text
    assert res.contents[0].mime_type == "text/markdown"
    assert text.startswith(f"# How Eidolum checks stock calls (method {proof.METHOD_VERSION})")
    for part in ("## The seal", "## Measured error", "## Known limits", "87%", "121 rows", "not measured",
                 proof.SEAL_NOTE, "not investment advice"):
        assert part in text, part


# ── the rules the sweeps apply ──────────────────────────────────────────────


def test_rules_catch_a_false_seal():
    call_url = "https://www.eidolum.com/prediction/5"
    base = {"as_of": "2026-12-20T06:00:00Z", "seal_note": proof.SEAL_NOTE}
    cases = {
        "before sealing began": {**base, "c": {"eidolum_url": call_url, "seal": "sealed 2026-11-30, after its check day"}},
        "not one of the seal phrases": {**base, "c": {"eidolum_url": call_url, "seal": "locked"}},
        "not one of the seal phrases ": {**base, "c": {"eidolum_url": call_url, "seal": "sealed 13 Dec 2026"}},
        "no seal_note": {"as_of": "x", "c": {"eidolum_url": call_url, "seal": "sealed 2026-12-13"}},
        "no seal": {**base, "c": [{"eidolum_url": call_url, "seal": "sealed 2026-12-13"},
                                  {"eidolum_url": "https://www.eidolum.com/prediction/6"}]},
        # A call found only by its shape (no link, no call_id) still needs a seal.
        "call_date + direction) with no seal": {**base, "c": {"eidolum_url": call_url, "seal": "sealed 2026-12-13"},
                                                "other": {"rows": [{"call_date": "2026-12-01", "direction": "up"}]}},
        "says 'locked'": {**base, "summary": "This call is locked."},
        "no as_of": {"rows": []},
    }
    for expected, answer in cases.items():
        found = problems(answer, whole=True)
        assert any(expected.strip() in p for p in found), (expected, found)
    ok = {**base, "c": {"eidolum_url": call_url, "seal": "sealed 2026-12-09, after its check day"},
          "name": "Lockheed Martin",
          # The two places the API sends no call id for yet are named exceptions.
          "top_ranked_forecasters_now": {"calls": [{"call_date": "2026-12-01", "direction": "up"}]},
          "stocks": [{"forecasters": [{"their_call": {"call_date": "2026-12-01", "direction": "up"}}]}]}
    assert problems(ok, whole=True) == []
    named = {**ok, "top_ranked_forecasters_now": {"calls": [{"call_id": 7, "call_date": "2026-12-01", "direction": "up"}]}}
    assert any("call 7: no seal" in p for p in problems(named, whole=True))


def test_words_date_and_ref_parsing():
    assert proof.words_date("2026-12-09T11:06:12+00:00") == "Dec 9, 2026"
    assert proof.words_date("nope") is None
    assert proof.parse_call_ref(None, " https://www.eidolum.com/prediction/12/ ") == 12
    assert proof.parse_call_ref(True, None) is None
    assert proof.parse_call_ref(None, "https://www.eidolum.com/prediction/12/../../api") is None


def test_card_shows_the_seal_in_brand_words_and_has_a_verify_card():
    from eidolum_mcp.card import CARD_HTML

    seal = CARD_HTML[CARD_HTML.index("function sealField"):CARD_HTML.index("function recCols")]
    assert '"Sealed"' in seal and "corrected since" in seal and "Not yet" in seal
    verify = CARD_HTML[CARD_HTML.index("function renderVerify"):CARD_HTML.index("// A portfolio: one row")]
    assert "innerHTML" not in verify and "innerHTML" not in seal
    assert "It does not show that the call was right" in verify
    # The seal field is on every card that lists single calls.
    for fn, nxt in (("function renderRecent", "function "), ("function renderSoon", "function renderVideo"),
                    ("function renderVideo", "function ")):
        start = CARD_HTML.index(fn)
        body = CARD_HTML[start:CARD_HTML.index(nxt, start + len(fn))] if nxt != "function " else CARD_HTML[start:start + 4000]
        assert "sealField(" in body, fn
    # The verify card is picked before any other card.
    assert CARD_HTML.index("renderVerify(d);") < CARD_HTML.index("renderSoon(d);")
    # Brand words: never "locked" or "fixed" for a seal, in any text the card shows.
    import re as _re
    shown = " ".join(_re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', seal + verify))
    assert not _re.search(r"\b(lock(ed|s)?|fixed|tamper|blockchain|guarantee)", shown, _re.I)


async def test_top_ranked_open_calls_carry_their_seal_once_the_api_sends_ids():
    st = fx("simple_ticker")
    st = {**st, "calls": [{**c, "id": 780100 + i} for i, c in enumerate(st["calls"])]}
    be = fx("best_experts_now")
    be = {**be, "stocks": [{**s, "calls": [{**c, "id": 780200 + i} for i, c in enumerate(s["calls"])]}
                           for s in be["stocks"]]}
    api = FakeAPI({"/api/simple/ticker/AAPL": (200, st), "/api/simple/best-experts-now": (200, be)})
    out = data(await call(api, "eidolum_ticker_calls", {"ticker": "AAPL"}))
    rows = out["top_ranked_forecasters_now"]["calls"]
    assert rows and all(proof.SEAL_PHRASE_RE.match(r["seal"]) for r in rows)
    assert problems(out, whole=True) == []
    out = data(await call(api, "eidolum_top_calls_now", {}))
    calls = [f["their_call"] for s in out["stocks"] for f in s["forecasters"]]
    assert calls and all(proof.SEAL_PHRASE_RE.match(c["seal"]) for c in calls)
    assert out["seal_note"] == proof.SEAL_NOTE and problems(out, whole=True) == []



async def test_an_answer_resting_on_no_calls_skips_the_source_dates_request():
    api = FakeAPI({"/api/analysts": (200, [])})
    out = data(await call(api, "eidolum_search_forecasters", {"query": "zzqx"}))
    assert out["matches"] == [] and "data_through" not in out and out["as_of"]
    assert "/api/activity/scored-summary" not in [r.url.path for r in api.requests]
    api = _with_check()
    await call(api, "eidolum_verify_call", {"call_id": 781573})
    assert "/api/activity/scored-summary" not in [r.url.path for r in api.requests]
