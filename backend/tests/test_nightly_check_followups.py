"""Follow-ups from the first nightly replay-check read (12-26).

- The verdict check counts only calls the site shows.
- The health alert keeps its outcome for the admin page (sent, or why not).
- Keys in a traceback logged through a handler made before the scrubber
  was installed are scrubbed too.
"""
import io
import logging
import os
import sys
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_verdict_check_reads_only_shown_calls():
    from jobs import replay_check as rc
    from services.prediction_visibility import visible_where_sql
    db = mock.MagicMock()
    db.execute.return_value.fetchall.return_value = []
    db.execute.return_value.first.return_value = None
    res = rc.check_verdicts(db)
    sqls = [str(c.args[0]) for c in db.execute.call_args_list]
    main = [s for s in sqls if "actual_return IS NOT NULL" in s]
    assert main, sqls
    assert visible_where_sql("p") in main[0]
    assert res["scored_rows"] == 0


def test_health_alert_outcome_is_kept_for_the_admin_page():
    import json
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from jobs import health_alert as ha
    eng = create_engine("sqlite://")
    db = sessionmaker(bind=eng)()
    db.execute(text("CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT)"))
    db.commit()
    now = datetime(2026, 12, 26, 5, 32)
    ha._remember(db, {"sent": False, "reason": "no key/recipient", "red": 5}, now)
    ha._remember(db, {"sent": False, "reason": "no key/recipient", "red": 4}, now)
    rows = db.execute(text("SELECT value FROM config WHERE key = 'health_alert_last'")).fetchall()
    assert len(rows) == 1
    rec = json.loads(rows[0][0])
    assert rec["reason"] == "no key/recipient" and rec["red"] == 4
    assert rec["at"] == "2026-12-26T05:32:00Z"


def test_health_alert_outcome_failure_does_not_break_the_alert():
    from jobs import health_alert as ha
    db = mock.MagicMock()
    db.execute.side_effect = RuntimeError("no config table")
    res = {"sent": True, "red": 0}
    assert ha._remember(db, res, None) is res


def test_traceback_key_scrubbed_on_handler_made_before_install(monkeypatch):
    import log_filter
    raw = io.StringIO()
    monkeypatch.setattr(sys, "stderr", raw)
    lg = logging.getLogger("test_scrub_tb")
    lg.propagate = False
    h = logging.StreamHandler(raw)          # like basicConfig before install
    lg.addHandler(h)
    try:
        log_filter.install_key_scrubber()
        try:
            raise RuntimeError("Client error '429' for url 'https://fmp.example/x?apikey=SECRETFMP&a=1'")
        except RuntimeError:
            lg.exception("fetch failed")
        out = raw.getvalue()
        assert "fetch failed" in out
        assert "SECRETFMP" not in out, out
    finally:
        lg.removeHandler(h)



def test_verdict_check_accepts_calls_scored_under_the_old_target_rule():
    # Buy, target 26 under entry 30, price ended at 27 (-10%): scored "hit"
    # under the old band; the current rule says "miss". Not a mismatch until
    # the call is re-scored.
    from jobs import replay_check as rc
    from services.verdict_rule import replay_from_stored
    assert replay_from_stored("bullish", 30.0, -10.0, 26.0, 365) == "miss"
    assert rc._matches_old_target_rule("bullish", 30.0, -10.0, 26.0, 365, "hit")
    assert not rc._matches_old_target_rule("bullish", 30.0, -10.0, 26.0, 365, "near")
