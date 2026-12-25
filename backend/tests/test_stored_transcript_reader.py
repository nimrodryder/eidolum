"""Stored-transcript reader: insert path (quote must be in the stored text,
no second, link to video) and the visibility rule. PG tests need TEST_PG_DSN."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jobs import youtube_classifier as yc  # noqa: E402
from services.prediction_visibility import yt_visible_filter  # noqa: E402


class PureLogic(unittest.TestCase):
    def test_quote_match_ignores_case_and_punctuation(self):
        text = "Okay so. I think NVIDIA is going to $300 by the end of the year, honestly."
        self.assertTrue(yc.quote_in_stored_text("i think nvidia is going to 300 by the end", text))
        self.assertFalse(yc.quote_in_stored_text("Nvidia will crash to 50 dollars soon", text))
        self.assertFalse(yc.quote_in_stored_text("nvidia is", text))  # too short

    def test_resolve_and_gate(self):
        td = {"text": "We like it. Tesla is heading to five hundred this year for sure.",
              "timing": yc.STORED_TEXT_TIMING}
        good = yc._resolve_source_timestamp(
            {"verbatim_quote": "Tesla is heading to five hundred this year"}, td, {})
        self.assertEqual(good["source_timestamp_method"], "stored_text")
        self.assertIsNone(good["source_timestamp_seconds"])
        self.assertFalse(yc._timestamp_hard_gate_fails(good, {}, video_id="x", channel_name="c"))
        bad = yc._resolve_source_timestamp(
            {"verbatim_quote": "Apple is heading to one thousand next week"}, td, {})
        self.assertEqual(bad["source_timestamp_method"], "unknown")
        self.assertTrue(yc._timestamp_hard_gate_fails(bad, {}, video_id="x", channel_name="c"))
        # Normal path unchanged: no second and no stored_text marker -> rejected.
        self.assertTrue(yc._timestamp_hard_gate_fails({}, {}, video_id="x", channel_name="c"))

    def test_insert_candidates_only_own_forecasts(self):
        from scripts import read_stored_transcripts as r
        items = [
            {"ticker": "A", "kind": "forecast", "direction": "bullish", "speaker": "host"},
            {"ticker": "B", "kind": "conditional", "direction": "bearish", "speaker": "unknown"},
            {"ticker": "C", "kind": "opinion", "direction": "bullish", "speaker": "host"},
            {"ticker": "D", "kind": "forecast", "direction": None, "speaker": "host"},
            {"ticker": "E", "kind": "forecast", "direction": "bullish", "speaker": "Ron Baron"},
            {"ticker": "F", "direction": "bullish"},  # older prompt: no kind -> kept
        ]
        self.assertEqual([p["ticker"] for p in r.insert_candidates(items)], ["A", "B", "F"])

    def test_labelled_prompt_rules_before_videos(self):
        from scripts import read_stored_transcripts as r
        p = r.build_prompt({"abcdefghijk": "some words"})
        self.assertLess(p.find("LABEL EVERY ITEM"), p.find("VIDEOS TO CLASSIFY"))
        self.assertTrue(p.rstrip().endswith("some words"))

    def test_visibility_rule_text(self):
        f = yt_visible_filter("p")
        self.assertIn("p.source_timestamp_seconds IS NULL", f)
        self.assertIn("'stored_text'", f)


@unittest.skipUnless(os.environ.get("TEST_PG_DSN"), "needs TEST_PG_DSN")
class EndToEndPostgres(unittest.TestCase):
    VID = "abcdefghijk"
    TEXT = ("Welcome back everyone. Lots to cover today. I think Nvidia is going to "
            "300 dollars by the end of the year. Thanks for watching.")

    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        from database import Base
        import models  # noqa: F401
        self.engine = create_engine(os.environ["TEST_PG_DSN"])
        Base.metadata.drop_all(self.engine)
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS youtube_videos, youtube_channels CASCADE"))
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        from jobs.youtube_channel_monitor import _ensure_tables
        _ensure_tables(self.db)
        self.db.execute(text("ALTER TABLE predictions ADD COLUMN IF NOT EXISTS generating_model TEXT"))
        self.db.execute(text("DROP TABLE IF EXISTS ticker_sectors"))
        self.db.execute(text(
            "CREATE TABLE ticker_sectors (ticker VARCHAR(10) PRIMARY KEY, sector VARCHAR(50), "
            "last_updated TIMESTAMP DEFAULT NOW(), company_name VARCHAR(255), "
            "industry VARCHAR(255), description VARCHAR(300), logo_url VARCHAR(500), "
            "logo_domain VARCHAR(100))"))
        self.db.execute(text("INSERT INTO ticker_sectors (ticker, sector, company_name) "
                             "VALUES ('NVDA', 'Technology', 'NVIDIA Corporation'), "
                             "('AAPL', 'Technology', 'Apple Inc.')"))
        self.db.execute(text("DROP TABLE IF EXISTS company_profiles"))
        self.db.execute(text("CREATE TABLE company_profiles (ticker VARCHAR(20) PRIMARY KEY, "
                             "company_name TEXT, sector VARCHAR(100), is_etf BOOLEAN DEFAULT FALSE)"))
        self.db.execute(text("DROP TABLE IF EXISTS company_name_aliases"))
        self.db.execute(text(open(os.path.join(
            os.path.dirname(__file__), "..", "migrations", "0014_company_name_aliases.sql")).read()))
        self.db.execute(text("INSERT INTO company_name_aliases (ticker, alias) VALUES "
                             "('NVDA', 'nvidia'), ('AAPL', 'apple')"))
        self.db.execute(text(
            "INSERT INTO youtube_videos (youtube_video_id, channel_name, title, description, "
            "publish_date, transcript_status) VALUES (:v, 'Top Channel', 'Nvidia update', 'd', "
            "'2026-03-04 15:00:00', 'classifier_error')"), {"v": self.VID})
        self.db.execute(text(
            "INSERT INTO video_transcripts (video_id, channel_name, transcript_text, sha256_hash) "
            "VALUES (:v, 'Top Channel', :t, 'x')"), {"v": self.VID, "t": self.TEXT})
        self.db.commit()
        fd, self.holding = tempfile.mkstemp(suffix=".jsonl")
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps({"video_id": self.VID, "model": "sonnet", "predictions": [
                {"ticker": "NVDA", "direction": "bullish", "price_target": 300,
                 "timeframe_days": 280, "timeframe_category": "macro_thesis",
                 "conviction_level": "moderate",
                 "verbatim_quote": "I think Nvidia is going to 300 dollars by the end of the year."},
                {"ticker": "AAPL", "direction": "bearish", "timeframe_days": 90,
                 "timeframe_category": "short_term", "conviction_level": "moderate",
                 "verbatim_quote": "Apple is going to crash hard after earnings next week."},
            ]}) + "\n")

    def tearDown(self):
        os.unlink(self.holding)
        self.db.close()
        self.engine.dispose()

    def _run(self, apply):
        from scripts import read_stored_transcripts as r
        with mock.patch.dict(os.environ, {"DATABASE_URL": os.environ["TEST_PG_DSN"]}):
            r.cmd_insert(SimpleNamespace(holding=self.holding, apply=apply, limit=0))

    def _rows(self):
        from sqlalchemy import text
        self.db.rollback()
        return self.db.execute(text(
            "SELECT ticker, source_timestamp_method, source_timestamp_seconds, "
            "prediction_date, generating_model FROM predictions p "
            "WHERE transcript_video_id = :v AND " + yt_visible_filter("p")),
            {"v": self.VID}).fetchall()

    def _status(self):
        from sqlalchemy import text
        self.db.rollback()
        return self.db.execute(text(
            "SELECT transcript_status FROM youtube_videos WHERE youtube_video_id=:v"),
            {"v": self.VID}).scalar()

    def test_dry_run_writes_nothing_then_apply_inserts(self):
        from sqlalchemy.orm import Session
        real = Session.commit
        self._run(apply=False)
        self.assertIs(Session.commit, real)
        self.assertEqual(self._rows(), [])
        self.assertEqual(self._status(), "classifier_error")
        self._run(apply=True)
        rows = self._rows()
        self.assertEqual(len(rows), 1, rows)  # AAPL quote is not in the transcript
        tk, method, secs, pdate, gm = rows[0]
        self.assertEqual((tk, method, secs), ("NVDA", "stored_text", None))
        self.assertEqual(pdate.date(), datetime(2026, 3, 4).date())
        self.assertEqual(gm, "stored_reader_v1:sonnet")
        self.assertEqual(self._status(), "ok_inserted")
        self._run(apply=True)  # second run: already read, nothing doubled
        self.assertEqual(len(self._rows()), 1)

    def test_plain_null_second_youtube_row_stays_hidden(self):
        from sqlalchemy import text
        n = self.db.execute(text(
            "SELECT count(*) FROM (SELECT 'youtube'::text AS source_type, "
            "NULL::int AS source_timestamp_seconds, NULL::text AS source_timestamp_method) p "
            "WHERE " + yt_visible_filter("p"))).scalar()
        self.assertEqual(n, 0)


if __name__ == "__main__":
    unittest.main()


def test_shards_split_without_overlap():
    import importlib
    rst = importlib.import_module("scripts.read_stored_transcripts")
    ids = [f"vid{i:05d}" for i in range(2000)]
    parts = [{v for v in ids if rst.in_shard(v, f"{k}/3")} for k in range(3)]
    assert sum(len(p) for p in parts) == len(ids)
    assert set().union(*parts) == set(ids)
    assert all(len(p) > 500 for p in parts)
    assert rst.in_shard("anything", None)


def test_judge_held_calls_dedupe_and_candidates(tmp_path):
    from scripts import judge_held_calls as h
    a = tmp_path / "holding_a.jsonl"
    b = tmp_path / "holding_b.jsonl"
    a.write_text(
        '{"video_id":"v1","predictions":[{"ticker":"NVDA","direction":"bullish",'
        '"kind":"forecast","speaker":"host","verbatim_quote":"nvidia goes to 300 by next year"},'
        '{"ticker":"AMD","direction":"bullish","kind":"opinion","speaker":"host",'
        '"verbatim_quote":"great company"}]}\n'
        '{"video_id":"v2","prompt_rev":2,"predictions":[{"ticker":"TSLA","direction":"bearish",'
        '"kind":"forecast","speaker":"Ron Baron","verbatim_quote":"a b c d"}]}\n')
    b.write_text(
        '{"video_id":"v2","predictions":[{"ticker":"OLD","direction":"bullish",'
        '"kind":"forecast","speaker":"host","verbatim_quote":"old row"}]}\n'
        '{"video_id":"v3","predi\n')
    rows = h.load_rows([str(tmp_path / "holding_*.jsonl")])
    by = {r["video_id"]: r for r in rows}
    assert set(by) == {"v1", "v2"}
    assert by["v2"]["predictions"][0]["ticker"] == "TSLA"  # rev 2 beats a later rev 1 row
    keys = [c["key"] for c in h.candidates(rows, None, set())]
    assert keys == ["v1#r1#0"]  # opinion and guest calls are not candidates
    assert h.candidates(rows, None, {"v1#r1#0"}) == []


def test_judge_held_calls_context():
    from scripts import judge_held_calls as h
    text = "Intro. So I think NVIDIA goes to $300 by next year! " + "more words " * 400
    ctx, found = h.context_for("I think Nvidia goes to 300 by next year", text)
    assert found and "nvidia goes to 300 by next year" in ctx
    assert len(ctx) <= h.CONTEXT_CHARS + 5
    assert h.context_for("not in the text at all", text) == ("not in the text at all", False)


def test_limit_words_in_a_successful_answer_are_not_a_limit(monkeypatch):
    import json as _json
    import subprocess
    from types import SimpleNamespace
    from scripts import read_stored_transcripts as rsr
    from scripts import cc_recover_classifier_errors as cc
    answer = '[{"video_id":"v1","predictions":[{"ticker":"NVDA","verbatim_quote":"if it hits your limit price, rate limit"}]}]'
    ok = _json.dumps({"is_error": False, "result": answer, "usage": {}, "stop_reason": "end_turn"})
    monkeypatch.setattr(cc, "_claude_bin", lambda: "claude")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=ok, stderr=""))
    entries, _ = rsr.run_claude("prompt")
    assert entries and entries[0]["video_id"] == "v1"
    bad = _json.dumps({"is_error": True, "api_error_status": 429, "result": "You've hit your usage limit"})
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout=bad, stderr=""))
    try:
        rsr.run_claude("prompt")
    except rsr.UsageLimit:
        pass
    else:
        raise AssertionError("a real limit answer must raise UsageLimit")


def test_judge_held_calls_key_carries_prompt_rev(tmp_path):
    import json as _json
    from scripts import judge_held_calls as h
    hold = tmp_path / "holding_x.jsonl"
    hold.write_text(_json.dumps({"video_id": "v1", "prompt_rev": 2, "predictions": [
        {"ticker": "NVDA", "direction": "bullish", "kind": "forecast", "speaker": "host",
         "verbatim_quote": "nvidia to 300 by next year"}]}) + "\n")
    out = tmp_path / "out"
    out.mkdir()
    # An old verdict for the same video and index, judged on the rev 1 row.
    (out / "verdicts.jsonl").write_text(_json.dumps({
        "key": "v1#0", "video_id": "v1", "idx": 0, "valid": True, "reason": "forecast",
        "judge_direction": "bullish", "direction": "bullish"}) + "\n")
    rows = h.load_rows([str(hold)])
    todo = h.candidates(rows, None, h.load_done(out))
    assert [c["key"] for c in todo] == ["v1#r2#0"]  # the rev 2 call is still judged
    assert h._current(h._verdicts(out), [str(hold)]) == []  # stale verdict not counted


def test_reread_queue_sql_flips_the_status_filter():
    from scripts import read_stored_transcripts as rsr
    assert "WHERE v.transcript_status = ANY(:statuses)" in rsr.QUEUE_SQL
    assert "NOT (v.transcript_status = ANY(:statuses))" in rsr.REREAD_SQL
    assert rsr.REREAD_SQL != rsr.QUEUE_SQL


def test_soft_wording_is_its_own_kind_and_not_inserted():
    from scripts import read_stored_transcripts as rsr
    assert '"soft"' in rsr._LABELLED_RULES
    assert "Soft wording still counts" not in rsr._LABELLED_RULES
    soft = {"ticker": "NVDA", "kind": "soft", "direction": "bullish", "speaker": "host"}
    real = {"ticker": "NVDA", "kind": "forecast", "direction": "bullish", "speaker": "host"}
    assert rsr.insert_candidates([soft, real]) == [real]


def test_rev4_fields_opt_in_and_video_keys_carried():
    from scripts import read_stored_transcripts as rsr
    assert "EXTRA FIELDS (rev 4)" not in rsr.labelled_rules(3)
    r4 = rsr.labelled_rules(4)
    assert "EXTRA FIELDS (rev 4)" in r4 and '"market_calls"' in r4
    # extra fields sit before the example item, rest unchanged
    assert r4.index("EXTRA FIELDS") < r4.index("Example item:")
    assert rsr.labelled_rules(3).replace("Example item:", "") in r4.replace("Example item:", "").replace(
        rsr._REV4_FIELDS.lstrip("\n"), "")
    entries = [
        {"video_id": "a", "predictions": [], "sponsors": [{"name": "X"}], "video_type": "interview",
         "guests": [{"name": "G", "firm": None}], "market_calls": [{"subject": "gold"}]},
        {"video_id": "a", "predictions": [], "market_calls": [{"subject": "S&P 500"}]},
        {"video_id": "b", "predictions": []},
    ]
    vf = rsr.video_fields(entries)
    assert vf["a"]["video_type"] == "interview"
    assert [m["subject"] for m in vf["a"]["market_calls"]] == ["gold", "S&P 500"]
    assert vf["a"]["sponsors"] == [{"name": "X"}]
    assert vf["b"] == {}


def test_rev5_changes_only_market_calls_paragraph():
    from scripts import read_stored_transcripts as rsr
    r4, r5 = rsr.labelled_rules(4), rsr.labelled_rules(5)
    assert '"subject_class"' in r5 and '"subject_class"' not in r4
    cut4, cut5 = r4.index('"market_calls":'), r5.index('"market_calls":')
    assert r4[:cut4].replace(rsr._REV4_OWNS, rsr._REV5_OWNS) == r5[:cut5]  # only owns differs before it
    assert r5[r5.index("Example item:"):] == r4[r4.index("Example item:"):]
    assert "Firm words with no number, level or time" in r5


def test_rev5_owns_line_needs_its_own_quote():
    from scripts import read_stored_transcripts as rsr
    r4, r5 = rsr.labelled_rules(4), rsr.labelled_rules(5)
    assert '"owns_quote"' in r5 and '"owns_quote"' not in r4
    assert '"options_income"' in r5
    assert rsr._REV4_OWNS in r4 and rsr._REV4_OWNS not in r5


def test_rev6_context_ticker_kept_but_never_inserted():
    from scripts import read_stored_transcripts as rsr
    r4, r6 = rsr.labelled_rules(4), rsr.labelled_rules(6)
    assert "ticker_named" in r6 and "ticker_named" not in r4
    assert r6.replace(rsr._REV6_DROP_LINE, rsr._DROP_LINE) == r4   # only that line differs
    ctx = {"ticker": "TSLA", "kind": "forecast", "direction": "bullish", "speaker": "host", "ticker_named": False}
    named = dict(ctx, ticker_named=True)
    old = {k: v for k, v in ctx.items() if k != "ticker_named"}
    assert rsr.insert_candidates([ctx, named, old]) == [named, old]


def test_rev7_time_words_only_adds_time_fields():
    from scripts import read_stored_transcripts as rsr
    r6, r7 = rsr.labelled_rules(4), rsr.labelled_rules(7)
    assert "time_words" in r7 and "time_kind" in r7 and "time_words" not in r6
    assert rsr._REV6_DROP_LINE not in r7 and rsr._TIME_LINE not in r7
    back = r7.replace(rsr._REV7_TIME_LINE, rsr._TIME_LINE).replace(
        '"time_words": "none said", "time_kind": "none", ', '')
    assert back == r6
