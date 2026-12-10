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
