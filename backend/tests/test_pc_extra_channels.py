"""Tests for the PC trial-channel feeder (scripts/pc_extra_channels.py)."""
import importlib.util
import os
from datetime import datetime, timezone

_P = os.path.join(os.path.dirname(__file__), "..", "scripts", "pc_extra_channels.py")
_spec = importlib.util.spec_from_file_location("pc_extra_channels", _P)
pec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pec)

SINCE = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _v(title="NVDA plan", dur="PT12M3S", pub="2026-12-05T14:00:00Z", live="none"):
    return {"snippet": {"title": title, "publishedAt": pub, "liveBroadcastContent": live},
            "contentDetails": {"duration": dur}}


def test_duration_parse():
    assert pec.parse_iso_duration("PT1H2M3S") == 3723
    assert pec.parse_iso_duration("PT59S") == 59
    assert pec.parse_iso_duration("P1DT1S") == 86401
    assert pec.parse_iso_duration("") == 0


def test_keep_normal_video():
    assert pec.keep_video(_v(), SINCE)


def test_drop_short_old_live():
    assert not pec.keep_video(_v(dur="PT58S"), SINCE)
    assert not pec.keep_video(_v(title="big move #shorts"), SINCE)
    assert not pec.keep_video(_v(pub="2026-11-20T00:00:00Z"), SINCE)
    assert not pec.keep_video(_v(live="live"), SINCE)
    assert not pec.keep_video(_v(live="upcoming"), SINCE)


def test_recover_publish_str_parses():
    """cc_recover must hand _process_one_video a publish string that
    _parse_publish_date accepts; naive isoformat() parsed to None and the
    prediction got dated at classification time (found 2026-12-24)."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "jobs",
                            "youtube_channel_monitor.py")).read()
    ns = {"datetime": datetime, "timezone": timezone}
    exec(src[src.index("def _parse_publish_date"):src.index("# ── Per-channel yield")], ns)
    pub = datetime(2026, 11, 24, 14, 0)
    # both forms must parse now (PR 151's parser reads the zone-less form too)
    assert ns["_parse_publish_date"](pub.isoformat()) == pub
    assert ns["_parse_publish_date"](pub.strftime("%Y-%m-%dT%H:%M:%SZ")) == pub
    rec = open(os.path.join(os.path.dirname(__file__), "..", "scripts",
                            "cc_recover_classifier_errors.py")).read()
    assert 'm["publish"].isoformat()' not in rec
