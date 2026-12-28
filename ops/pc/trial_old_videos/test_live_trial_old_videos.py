"""Tests for ops/pc/live_trial_old_videos_2026_12_27.patch (the PC's reader).

A trial channel's video whose transcript fetch died on the SERVER's proxy is
taken by the PC reader only when it was published in the last N days
(RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS). Everything else in the queue is unchanged.

Run against a real Postgres, with the reader file to test named explicitly:

    READER_FILE=/path/to/cc_recover_classifier_errors.py \
    TEST_PG_URL=postgresql+psycopg2://user@/db?host=/tmp/sock&port=55432 \
    python -m pytest test_live_trial_old_videos.py -q

On the reader before the patch the limit tests fail; after it all pass.
"""
import importlib.util
import itertools
import os
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, text

READER_FILE = os.environ.get("READER_FILE")
PG_URL = os.environ.get("TEST_PG_URL")
pytestmark = pytest.mark.skipif(not (READER_FILE and PG_URL),
                                reason="READER_FILE and TEST_PG_URL not set")

PROXY = ("error: ProxyError: HTTPSConnectionPool(host='www.youtube.com', port=443): "
         "Max retries exceeded")
NOW = datetime.utcnow()
OLD = datetime(2023, 12, 10, 14, 0, 0)          # the shape found on 2026-12-27
SEEN = datetime(2026, 12, 25, 18, 12, 0)        # when the server recorded it
TRIAL, TRIAL2, BEST = "Trial One", "Name, With Comma", "Old Best Channel"

# id, channel, status, publish_date
ROWS = [
    ("trial_proxy_old",    TRIAL,  PROXY,              OLD),
    ("trial_proxy_nodate", TRIAL,  PROXY,              None),
    ("trial_proxy_new",    TRIAL,  PROXY,              NOW - timedelta(days=5)),
    ("trial_proxy_in",     TRIAL,  PROXY,              NOW - timedelta(days=30) + timedelta(hours=1)),
    ("trial_proxy_out",    TRIAL,  PROXY,              NOW - timedelta(days=30) - timedelta(hours=1)),
    ("trial_queued_old",   TRIAL,  "queued_pc",        OLD),
    ("trial_clserr_old",   TRIAL,  "classifier_error", OLD),
    ("trial2_proxy_old",   TRIAL2, PROXY,              OLD),
    ("best_proxy_old",     BEST,   PROXY,              OLD),
    ("best_proxy_nodate",  BEST,   PROXY,              None),
    ("best_done",          BEST,   "ok_inserted",      OLD),
]
ALL_QUEUED = {r[0] for r in ROWS} - {"best_done"}
_n = itertools.count()


def load_reader(monkeypatch, **env):
    """Import the reader file fresh with exactly these settings."""
    for k in ("RECOVERY_EXTRA_CHANNELS", "RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS",
              "RECOVERY_INCLUDE_PROXY_ERRORS"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr("sys.argv", ["reader"])
    spec = importlib.util.spec_from_file_location(f"reader_under_test_{next(_n)}", READER_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def db():
    eng = create_engine(PG_URL)
    with eng.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS youtube_videos"))
        # the table as jobs/youtube_channel_monitor.py creates it
        c.execute(text("""
            CREATE TABLE youtube_videos (
                id SERIAL PRIMARY KEY,
                youtube_video_id TEXT UNIQUE NOT NULL,
                channel_name TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                publish_date TIMESTAMP,
                predictions_extracted INTEGER DEFAULT 0,
                processed_at TIMESTAMP DEFAULT NOW(),
                pipeline_version TEXT,
                transcript_status TEXT,
                transcript_chars INTEGER
            )"""))
        for vid, ch, status, pub in ROWS:
            c.execute(text(
                "INSERT INTO youtube_videos (youtube_video_id, channel_name, title, "
                "publish_date, processed_at, transcript_status) "
                "VALUES (:v, :c, :t, :p, :s, :st)"),
                {"v": vid, "c": ch, "t": "a video", "p": pub, "s": SEEN, "st": status})
    yield eng
    with eng.begin() as c:
        c.execute(text("DROP TABLE youtube_videos"))


def queue(db, mod):
    """The queue exactly as the reader's main loop composes it."""
    q = ("SELECT youtube_video_id FROM youtube_videos "
         "WHERE " + mod._queue_where_sql())
    params = {"lim": 500, **mod._queue_params()}
    q += ("AND channel_name = ANY(:best) "
          "AND coalesce(title,'') NOT ILIKE :shortpat ")
    params["best"] = [BEST] + list(mod.EXTRA_CHANNELS)
    params["shortpat"] = "%#short%"
    q += ("ORDER BY (transcript_status = 'queued_pc') DESC, "
          "publish_date DESC NULLS LAST LIMIT :lim")
    with db.connect() as c:
        return [r[0] for r in c.execute(text(q), params)]


ON = {"RECOVERY_INCLUDE_PROXY_ERRORS": "1",
      "RECOVERY_EXTRA_CHANNELS": f"{TRIAL};{TRIAL2}"}


def test_without_the_setting_the_queue_is_as_before(db, monkeypatch):
    mod = load_reader(monkeypatch, **ON)
    assert set(queue(db, mod)) == ALL_QUEUED
    assert mod._queue_where_sql() == (
        "(transcript_status = 'classifier_error' OR "
        "transcript_status = 'queued_pc' OR "
        "(transcript_status LIKE :pxprefix AND processed_at >= :pxsince)) ")
    assert set(mod._queue_params()) == {"pxprefix", "pxsince"}


def test_zero_means_no_limit(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="0", **ON)
    assert set(queue(db, mod)) == ALL_QUEUED


def test_old_proxy_failed_videos_of_trial_channels_are_left_out(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="30", **ON)
    got = set(queue(db, mod))
    assert ALL_QUEUED - got == {"trial_proxy_old", "trial_proxy_nodate",
                                "trial_proxy_out", "trial2_proxy_old"}


def test_recent_and_self_queued_trial_videos_stay(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="30", **ON)
    got = set(queue(db, mod))
    assert {"trial_proxy_new", "trial_proxy_in",
            "trial_queued_old", "trial_clserr_old"} <= got


def test_best_channels_are_not_touched(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="30", **ON)
    got = set(queue(db, mod))
    assert {"best_proxy_old", "best_proxy_nodate"} <= got
    assert "best_done" not in got


def test_self_queued_videos_still_come_first(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="30", **ON)
    assert queue(db, mod)[0] == "trial_queued_old"


def test_a_longer_window_lets_more_in(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="31", **ON)
    got = set(queue(db, mod))
    assert "trial_proxy_out" in got and "trial_proxy_old" not in got


def test_no_trial_channels_means_no_change_and_no_empty_list(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_INCLUDE_PROXY_ERRORS="1",
                      RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="30")
    assert set(mod._queue_params()) == {"pxprefix", "pxsince"}
    assert "best_proxy_old" in set(queue(db, mod))


def test_proxy_errors_off_is_as_before(db, monkeypatch):
    mod = load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS="30",
                      RECOVERY_EXTRA_CHANNELS=f"{TRIAL};{TRIAL2}")
    assert mod._queue_params() == {}
    assert set(queue(db, mod)) == {"trial_queued_old", "trial_clserr_old"}


@pytest.mark.parametrize("bad", ["abc", "-3", "2026-12-11", "1.5"])
def test_an_unreadable_value_stops_the_worker_at_start(monkeypatch, bad):
    with pytest.raises(SystemExit) as e:
        load_reader(monkeypatch, RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS=bad, **ON)
    assert "RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS" in str(e.value)
    assert bad not in str(e.value)
