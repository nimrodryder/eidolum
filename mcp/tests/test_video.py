"""Paste a YouTube video: the calls Eidolum checked in it and the person's
whole record. Names and video ids below are made up."""

from __future__ import annotations

import json
from datetime import date

import pytest

from eidolum_mcp import shape
from eidolum_mcp.card import CARD_HTML
from tests.test_tools import FakeAPI, assert_no_leaks, call, data, fx

VID = "Ab3_dEf-9hI"


def _video_body(calls: list[dict] | None = None) -> dict:
    """What GET /api/simple/video-check returns for a tracked video."""
    return {
        "status": "found",
        "video_id": VID,
        "title": "VENDOR TEXT - the channel's own title, never passed on",
        "published_at": "2026-03-02T15:00:00",
        "expert": {"id": 1106, "name": "Chart Talk Daily", "slug": "chart-talk-daily",
                   "firm": None, "profile_image_url": "https://vendor.example/face.png"},
        "calls": calls if calls is not None else [
            {"id": 501, "ticker": "TSLA", "direction": "up", "target_price": 111.0,
             "date": "2026-03-02", "outcome": "hit"},
            {"id": 502, "ticker": "NVDA", "direction": "up", "target_price": 380.0,
             "date": "2026-03-02", "outcome": "near"},
            {"id": 503, "ticker": "pltr", "direction": "down", "target_price": None,
             "date": "2026-03-02", "outcome": "miss"},
            {"id": 504, "ticker": "AMD", "direction": "up", "target_price": None,
             "date": "2026-03-02", "outcome": "pending"},
        ],
    }


def _profile() -> dict:
    return dict(fx("forecaster"), name="Chart Talk Daily", platform="youtube")


def _api(body: dict | None = None, **extra) -> FakeAPI:
    routes = {
        "/api/simple/video-check": (200, body if body is not None else _video_body()),
        "/api/forecaster/1106": (200, _profile()),
    }
    routes.update(extra)
    return FakeAPI(routes)


@pytest.mark.parametrize(
    "link",
    [
        f"https://www.youtube.com/watch?v={VID}",
        f"https://youtube.com/watch?feature=share&v={VID}&t=95s",
        f"https://youtu.be/{VID}?si=xyz",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://m.youtube.com/live/{VID}",
        f"youtube.com/embed/{VID}",
        VID,
        f"  check this out https://youtu.be/{VID}  ",
    ],
)
def test_reads_every_youtube_link_shape(link):
    assert shape.youtube_video_id(link) == VID


@pytest.mark.parametrize(
    "link",
    ["https://vimeo.com/123456789", "https://www.youtube.com/@somechannel", "hello",
     f"https://www.youtube.com/watch?v={VID}X", "https://example.com/watch?v=Ab3_dEf-9hI1"],
)
def test_rejects_what_is_not_a_video_link(link):
    assert shape.youtube_video_id(link) is None


async def test_video_check_lists_the_calls_and_the_whole_record():
    api = _api()
    out = data(await call(api, "eidolum_video_check",
                          {"url": f"https://youtu.be/{VID}?si=share"}))
    assert_no_leaks(out)
    text = json.dumps(out)
    assert "face.png" not in text and "title" not in out["video"]  # the channel's, not ours

    assert out["found"] is True
    assert out["video"] == {"youtube_video_id": VID, "published_date": "2026-03-02"}
    assert out["forecaster"]["name"] == "Chart Talk Daily"
    assert out["forecaster"]["source"] == "YouTube"
    assert out["forecaster"]["eidolum_url"].endswith("/forecaster/1106")

    assert [(c["ticker"], c["direction"], c["result"]) for c in out["calls"]] == [
        ("TSLA", "up", "right"), ("NVDA", "up", "close"), ("PLTR", "down", "wrong"),
        ("AMD", "up", "open")]
    assert out["calls"][0]["eidolum_url"].endswith("/prediction/501")
    assert out["calls"][3]["is_open"] is True

    # Three checked calls: counts only, never a percentage, and flagged.
    iv = out["in_this_video"]
    assert iv["calls"] == 4 and iv["open"] == 1
    assert (iv["scored_calls"], iv["right"], iv["close"], iv["wrong"]) == (3, 1, 1, 1)
    assert "accuracy_pct" not in iv
    assert "not skill" in iv["sample_warning"]

    # The whole record, both measures, from the profile counts (40/3/8).
    assert out["overall"]["accuracy"]["scored_calls"] == 51
    assert "Chart Talk Daily made 4 stock calls" in out["summary"]
    assert "1 right, 1 close, 1 wrong; 1 still open" in out["summary"]
    assert "too few calls to judge skill" in out["summary"]
    assert "Overall: " in out["summary"] and "51 scored calls" in out["summary"]

    # The API gets only the video id, never the rest of what the user pasted.
    asked = [r for r in api.requests if r.url.path == "/api/simple/video-check"]
    assert len(asked) == 1 and asked[0].url.params["url"] == VID


async def test_video_check_not_tracked_is_a_plain_answer():
    api = _api({"status": "not_tracked", "video_id": VID})
    out = data(await call(api, "eidolum_video_check", {"url": VID}))
    assert_no_leaks(out)
    assert out["found"] is False
    assert "does not watch new videos on the spot" in out["summary"]
    assert "requested" not in out
    # The YouTube "updated through" date says how far the data reaches.
    assert [f["source"] for f in out["data_freshness"]] == ["YouTube"]
    assert not any(r.url.path.startswith("/api/forecaster/") for r in api.requests)


async def test_video_not_tracked_but_requested_says_it_was_added():
    api = _api({"status": "not_tracked", "video_id": VID, "requested": True})
    out = data(await call(api, "eidolum_video_check", {"url": f"https://youtu.be/{VID}"}))
    assert_no_leaks(out)
    assert out["found"] is False and out["requested"] is True
    assert "added to Eidolum's list of requested videos" in out["summary"]
    assert "not checked right away" in out["summary"]
    # Still a plain GET: the plug-in itself writes nothing.
    assert all(r.method == "GET" for r in api.requests)


async def test_video_with_no_checkable_call():
    out = data(await call(_api(_video_body(calls=[])), "eidolum_video_check", {"url": VID}))
    assert out["found"] is True and out["calls"] == []
    assert "no call in it clear enough to check" in out["summary"]
    assert "sample_warning" not in out["in_this_video"]


async def test_five_checked_calls_get_a_percentage():
    calls = [{"id": 600 + i, "ticker": t, "direction": "up", "date": "2026-01-05", "outcome": o}
             for i, (t, o) in enumerate([("A", "hit"), ("B", "hit"), ("C", "hit"), ("D", "miss"),
                                         ("E", "near")])]
    out = data(await call(_api(_video_body(calls)), "eidolum_video_check", {"url": VID}))
    assert out["in_this_video"]["accuracy_pct"] == 70.0


async def test_video_check_survives_a_missing_profile():
    api = _api(**{"/api/forecaster/1106": (500, {"detail": "boom"})})
    out = data(await call(api, "eidolum_video_check", {"url": VID}))
    assert out["forecaster"]["name"] == "Chart Talk Daily"  # from the video answer
    assert "overall" not in out
    assert len(out["calls"]) == 4


async def test_video_check_errors_are_actionable():
    bad = await call(_api(), "eidolum_video_check", {"url": "https://vimeo.com/123456789"})
    assert bad.is_error and "not a YouTube video link" in bad.content[0].text
    api = _api({"status": "error", "video_id": VID})
    r = await call(api, "eidolum_video_check", {"url": VID})
    assert r.is_error and "Try again" in r.content[0].text
    down = _api(**{"/api/simple/video-check": (503, {"detail": "down"})})
    r = await call(down, "eidolum_video_check", {"url": VID})
    assert r.is_error


def test_video_card_reads_the_video_answer():
    assert 'if (d.video && typeof d.found === "boolean") renderVideo(d);' in CARD_HTML
    body = CARD_HTML[CARD_HTML.index("function renderVideo"):CARD_HTML.index("function render(d)")]
    assert "not skill" in body and "Their whole record" in body
    assert "list of requested videos" in body and "d.requested" in body
    assert "innerHTML" not in body  # every value is written as text


def test_video_answer_never_reads_like_advice():
    out = shape.video_check(_video_body(), _profile(), None, date(2026, 12, 9))
    text = json.dumps(out).lower()
    for word in ("buy", "sell", "should", "recommend"):
        assert word not in text, word
