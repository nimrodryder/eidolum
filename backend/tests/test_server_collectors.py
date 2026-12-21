"""PC-only collectors on the worker (jobs/server_collectors.py + scripts/claude_api_shim.py).

Pins: every collector is off unless its switch is set; the shim answers in the
exact JSON shape the three collectors parse; the daily USD cap stops calls; the
state files survive a run through the config table; the X state is seeded from
the database when the PC's copy is missing. No network, no real database.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

import claude_api_shim as shim  # noqa: E402
from jobs import server_collectors as sc  # noqa: E402

USAGE = {"input_tokens": 1000, "output_tokens": 200,
         "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}


def fake_api(text="[]"):
    calls = []

    def api(model, prompt, key, max_tokens):
        calls.append((model, prompt, key, max_tokens))
        return text, dict(USAGE)
    api.calls = calls
    return api


class ShimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.usage = os.path.join(self.tmp.name, "usage.jsonl")
        self.env = patch.dict(os.environ, {
            "EIDOLUM_SHIM_API_KEY": "k", "EIDOLUM_SHIM_USAGE_FILE": self.usage,
            "EIDOLUM_SHIM_DAILY_USD_CAP": "1.00", "EIDOLUM_SHIM_SPENT_BEFORE": "0"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_shim(self, argv, prompt="hello", api=None):
        out = io.StringIO()
        code = shim.main(argv, stdin=io.StringIO(prompt), stdout=out, api=api or fake_api('[{"id": 1}]'))
        return code, json.loads(out.getvalue())

    def test_envelope_matches_claude_cli(self):
        api = fake_api('[{"id": 1}]')
        code, env = self.run_shim(["-p", "--output-format", "json", "--model", "haiku",
                                   "--strict-mcp-config", "--no-session-persistence"], api=api)
        self.assertEqual(code, 0)
        self.assertFalse(env["is_error"])
        self.assertEqual(env["result"], '[{"id": 1}]')
        self.assertEqual(env["usage"]["input_tokens"], 1000)
        self.assertIn("claude-haiku-5-5", env["modelUsage"])
        self.assertEqual(api.calls[0][0], "claude-haiku-5-5")
        self.assertEqual(api.calls[0][1], "hello")
        # $0.10/M in + $0.50/M out
        self.assertAlmostEqual(env["total_cost_usd"], (1000 * 0.10 + 200 * 0.50) / 1e6)

    def test_sonnet_alias_and_spend_log(self):
        self.run_shim(["-p", "--model", "sonnet"])
        rec = json.loads(Path(self.usage).read_text().splitlines()[0])
        self.assertEqual(rec["model"], "claude-sonnet-5-5")
        self.assertAlmostEqual(rec["usd"], (1000 * 2.0 + 200 * 10.0) / 1e6)

    def test_cap_stops_calls_without_limit_words(self):
        os.environ["EIDOLUM_SHIM_SPENT_BEFORE"] = "1.00"
        api = fake_api()
        code, env = self.run_shim(["-p"], api=api)
        self.assertEqual(code, 1)
        self.assertTrue(env["is_error"])
        self.assertEqual(api.calls, [])
        # the collectors sleep-and-retry forever on these words; the cap must not trigger that
        for w in ("usage limit", "rate limit", "limit reached", "limit will reset"):
            self.assertNotIn(w, json.dumps(env).lower())

    def test_api_error_is_reported_not_raised(self):
        def boom(*a):
            raise RuntimeError("429 rate limit reached")
        code, env = self.run_shim(["-p"], api=boom)
        self.assertEqual(code, 1)
        self.assertTrue(env["is_error"])
        self.assertNotIn("limit", env["result"].lower())

    def test_not_configured(self):
        os.environ["EIDOLUM_SHIM_API_KEY"] = ""
        code, env = self.run_shim(["-p"])
        self.assertEqual(code, 1)
        self.assertTrue(env["is_error"])


class CollectorsParseShimOutput(unittest.TestCase):
    """The three collectors' own `claude -p` callers, pointed at the shim."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.usage = d / "usage.jsonl"
        runner = d / "fake_claude.py"
        runner.write_text(textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(BACKEND / 'scripts')!r})
            import claude_api_shim as s
            def api(model, prompt, key, max_tokens):
                return '[{{"id": "111", "is_prediction": false}}]', {{"input_tokens": 10, "output_tokens": 5}}
            sys.exit(s.main(api=api))
        """))
        launcher = d / "claude"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{runner}" "$@"\n')
        launcher.chmod(0o755)
        cls.env = patch.dict(os.environ, {
            "CLAUDE_BIN": str(launcher), "EIDOLUM_SHIM_API_KEY": "k",
            "EIDOLUM_SHIM_USAGE_FILE": str(cls.usage), "ANTHROPIC_API_KEY": "scrubbed-by-callers"})
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.tmp.cleanup()

    def test_free_sources_call(self):
        from scripts.free_sources import common
        text, stats = common.call_claude("prompt")
        self.assertIn('"is_prediction": false', text)
        self.assertEqual(stats["output_tokens"], 5)

    def test_prediction_judge_call(self):
        sys.path.insert(0, str(BACKEND / "scripts" / "prediction_judge"))
        import judge
        text, stats = judge.call_claude("prompt")
        self.assertTrue(text.startswith("["))
        self.assertEqual(stats["input_tokens"], 10)

    def test_x_classify_batch(self):
        with patch.dict(os.environ, {"HOME": self.tmp.name}):
            import x_yield_probe_run
            out, err = x_yield_probe_run.classify_batch([("111", "$NVDA to the moon")])
        self.assertIsNone(err)
        self.assertEqual(out["111"]["is_prediction"], False)


class FakeDb:
    def __init__(self, config=None, x_rows=()):
        self.config = dict(config or {})
        self.x_rows = list(x_rows)
        self.closed = False

    def execute(self, stmt, params=None):
        sql, params, res = str(stmt), params or {}, MagicMock()
        if "SELECT value FROM config" in sql:
            v = self.config.get(params["k"])
            res.first.return_value = (v,) if v is not None else None
        elif "INSERT INTO config" in sql:
            self.config[params["k"]] = params["v"]
        elif "FROM predictions p JOIN forecasters f" in sql:
            res.fetchall.return_value = self.x_rows
        else:
            raise AssertionError(f"unexpected SQL: {sql[:80]}")
        return res

    def commit(self):
        pass

    def close(self):
        self.closed = True


BASE_ENV = {"ANTHROPIC_API_KEY": "k", "DATABASE_URL": "postgres://u:p@h/db",
            "APIFY_API_TOKEN": "a", "SERVER_LLM_DAILY_USD": "1.00"}


class RunnerTests(unittest.TestCase):
    def run_job(self, job, env, db, runner):
        with patch.dict(os.environ, {**BASE_ENV, **env}, clear=False):
            for k in ("X_SCOUT_SERVER", "FREE_SOURCES_SERVER", "PREDICTION_JUDGE_SERVER"):
                if k not in env:
                    os.environ.pop(k, None)
            return sc.run_job(job, lambda: db, runner=runner,
                              now=datetime(2026, 12, 21, 6, 0, tzinfo=timezone.utc))  # a Monday

    def test_all_off_by_default(self):
        runner = MagicMock()
        for job in sc.JOBS:
            self.assertEqual(self.run_job(job, {}, FakeDb(), runner)["status"], "off")
        runner.assert_not_called()

    def test_unknown_mode_is_off(self):
        self.assertEqual(self.run_job("x_scout", {"X_SCOUT_SERVER": "yes"}, FakeDb(), MagicMock())["status"], "off")

    def test_needs_key_and_apify(self):
        with patch.dict(os.environ, {"SERVER_COLLECTORS_API_KEY": ""}):
            r = self.run_job("x_scout", {"X_SCOUT_SERVER": "dry", "ANTHROPIC_API_KEY": ""}, FakeDb(), MagicMock())
        self.assertEqual(r["status"], "no_api_key")
        r = self.run_job("x_scout", {"X_SCOUT_SERVER": "dry", "APIFY_API_TOKEN": ""}, FakeDb(), MagicMock())
        self.assertEqual(r["status"], "no_apify_token")

    def test_daily_cap_reached_skips(self):
        db = FakeDb({"server_llm_usd:2026-12-21": "1.2"})
        runner = MagicMock()
        r = self.run_job("prediction_judge", {"PREDICTION_JUDGE_SERVER": "shadow"}, db, runner)
        self.assertEqual(r["status"], "daily_cap_reached")
        runner.assert_not_called()

    def test_x_scout_seed_env_and_state_roundtrip(self):
        last = datetime(2026, 12, 17, 9, 0)
        db = FakeDb(x_rows=[(42927, "MattKohrs", "Matt Kohrs", last), (5, "@EchoAnalysis", "Echo", None)])
        seen = {}

        def runner(cmd, cwd, env, **kw):
            seen["cmd"], seen["env"] = cmd, env
            home = Path(env["HOME"])
            state = json.loads((home / "quantanalytics" / ".x_scout_state.json").read_text())
            seen["state"] = json.loads(json.dumps(state))
            # the scout updates its state; the shim logs a model call
            state["handles"]["mattkohrs"]["last_ingested"] = "2026-12-21"
            (home / "quantanalytics" / ".x_scout_state.json").write_text(json.dumps(state))
            Path(env["EIDOLUM_SHIM_USAGE_FILE"]).write_text(json.dumps({"usd": 0.02}) + "\n")
            # the launcher really runs the shim
            self.assertTrue(os.access(env["CLAUDE_BIN"], os.X_OK))
            return subprocess.CompletedProcess(cmd, 0, "===== SUMMARY =====\n", "")

        r = self.run_job("x_scout", {"X_SCOUT_SERVER": "live"}, db, runner)
        self.assertEqual(r["status"], "ran")
        self.assertEqual(r["seeded_accounts"], 2)
        self.assertEqual(r["model_calls"], 1)
        self.assertEqual(seen["cmd"][-1], "--live")
        env = seen["env"]
        self.assertEqual(env["DATABASE_PUBLIC_URL"], "postgresql://u:p@h/db")
        self.assertEqual(env["X_SCOUT_ACTOR"], "xquik~x-tweet-scraper")
        self.assertEqual(env["X_SCOUT_SEARCH"], "1")
        self.assertEqual(env["X_SCOUT_INGEST_ONLY"], "1")
        self.assertEqual(env["EIDOLUM_SHIM_API_KEY"], "k")
        h = seen["state"]["handles"]
        self.assertEqual(h["mattkohrs"]["forecaster_id"], 42927)
        self.assertEqual(h["mattkohrs"]["last_ingested"], "2026-12-17")
        self.assertIn("echoanalysis", h)
        # saved back, spend recorded
        saved = json.loads(db.config["server_files:x_scout:quantanalytics/.x_scout_state.json"])
        self.assertEqual(saved["handles"]["mattkohrs"]["last_ingested"], "2026-12-21")
        self.assertAlmostEqual(float(db.config["server_llm_usd:2026-12-21"]), 0.02)

        # second run: restored from the config table, not seeded again
        def runner2(cmd, cwd, env, **kw):
            st = json.loads((Path(env["HOME"]) / "quantanalytics" / ".x_scout_state.json").read_text())
            seen["state2"] = st
            return subprocess.CompletedProcess(cmd, 0, "", "")
        r = self.run_job("x_scout", {"X_SCOUT_SERVER": "dry"}, db, runner2)
        self.assertEqual(r["seeded_accounts"], 0)
        self.assertEqual(r["restored"], 1)
        self.assertEqual(seen["state2"]["handles"]["mattkohrs"]["last_ingested"], "2026-12-21")
        self.assertEqual(float(db.config["server_llm_usd:2026-12-21"]), 0.02)

    def test_dry_has_no_live_flag(self):
        cmds = []
        runner = lambda cmd, **kw: cmds.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
        self.run_job("x_scout", {"X_SCOUT_SERVER": "dry"}, FakeDb(), runner)
        self.assertNotIn("--live", cmds[0])

    def test_free_sources_commands(self):
        cmds = []
        runner = lambda cmd, **kw: cmds.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
        env = {"FREE_SOURCES_SERVER": "live", "NEWSLETTER_SCOUT_ENABLED": "1",
               "BLUESKY_SCOUT_ENABLED": "1", "FREE_SOURCES_CONTACT": ""}
        self.run_job("free_sources", env, FakeDb(), runner)
        self.assertEqual(len(cmds), 1)                       # Bluesky live refused without contact
        self.assertEqual(cmds[0][-2:], ["newsletters", "--live"])
        cmds.clear()
        self.run_job("free_sources", {**env, "FREE_SOURCES_CONTACT": "ops@example.com"}, FakeDb(), runner)
        self.assertEqual(cmds[1][-3:], ["bluesky", "--live", "--discover"])   # Monday
        cmds.clear()
        self.run_job("free_sources", {**env, "FREE_SOURCES_SERVER": "dry"}, FakeDb(), runner)
        self.assertTrue(all("--live" not in c for c in cmds))

    def test_judge_mode_and_start_id(self):
        seen = {}

        def runner(cmd, cwd, env, **kw):
            seen["cmd"], seen["mode"] = cmd, env["PREDICTION_JUDGE_MODE"]
            st = Path(env["PREDICTION_JUDGE_STATE"])
            st.mkdir(parents=True, exist_ok=True)
            (st / "state.json").write_text('{"last_id": 783400}')
            (st / "enforce_snapshot.jsonl").write_text('{"id": 1}\n')
            (st / "judge.log").write_text("not kept\n")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        db = FakeDb()
        self.run_job("prediction_judge", {"PREDICTION_JUDGE_SERVER": "enforce",
                                          "PREDICTION_JUDGE_START_ID": "783350"}, db, runner)
        self.assertEqual(seen["mode"], "enforce")
        self.assertEqual(seen["cmd"][-2:], ["--start-id", "783350"])
        self.assertIn("server_files:prediction_judge:eidolum-ops/prediction_judge/enforce_snapshot.jsonl", db.config)
        self.assertNotIn("server_files:prediction_judge:eidolum-ops/prediction_judge/judge.log", db.config)
        # with a saved cursor the start id is not applied again
        self.run_job("prediction_judge", {"PREDICTION_JUDGE_SERVER": "shadow",
                                          "PREDICTION_JUDGE_START_ID": "783350"}, db, runner)
        self.assertNotIn("--start-id", seen["cmd"])
        self.assertEqual(seen["mode"], "shadow")

    def test_trim_long_logs(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            p = home / "eidolum-ops" / "prediction_judge" / "verdicts.jsonl"
            p.parent.mkdir(parents=True)
            p.write_text("".join(f'{{"n": {i}}}\n' for i in range(sc.TRIM_LINES + 50)))
            db = FakeDb()
            sc.save_files(db, "prediction_judge", home)
            body = db.config["server_files:prediction_judge:eidolum-ops/prediction_judge/verdicts.jsonl"]
            self.assertEqual(len(body.splitlines()), sc.TRIM_LINES)
            self.assertTrue(body.splitlines()[-1].endswith(f"{sc.TRIM_LINES + 49}}}"))


if __name__ == "__main__":
    unittest.main()
