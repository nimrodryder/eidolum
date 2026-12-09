"""Weekly investor email (2026-12).

Pins the selection rule (services/investor_picks.py) and the safety gates
around it (jobs/investor_picks_job.py, jobs/investor_email.py):

  - analyst skill percentiles use the alpha-leaderboard shrinkage and floor
  - a stock's score counts each call only while it is live, signed by direction
    and weighted by the analyst's percentile
  - the portfolio = best stock per sector (70%) + 3 overall picks that do not
    share analysts (30%), and the weights always add up to 1
  - nothing is built, published or sent when the tables are missing, the data
    is stale, the portfolio is unpublished, or the mode is "off" (the default)
  - the email always carries the risk note and never names a data vendor
"""
import html as _html
import os
import re
import sys
import unittest
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import investor_picks as ip
from services.alpha_rank import ALPHA_MIN_CALLS, shrunk_alpha_score
from jobs import investor_email, investor_picks_job as pj

AS_OF = date(2026, 6, 5)


def _call(fid, ticker, direction="bullish", days_ago=10, window=365, target=True, pid=None):
    return {"forecaster_id": fid, "ticker": ticker, "direction": direction,
            "call_date": AS_OF - timedelta(days=days_ago), "window_days": window,
            "has_target": target, "target_price": 100.0 if target else None, "prediction_id": pid}


# ten rated analysts, id 1 the worst (pct 0.0) .. id 10 the best (pct 0.9)
SKILL_ROWS = [(i, 40, float(i)) for i in range(1, 11)]


class TestAnalystPercentiles(unittest.TestCase):
    def test_floor_and_order(self):
        rows = SKILL_ROWS + [(99, ALPHA_MIN_CALLS - 1, 500.0)]
        sk = ip.analyst_percentiles(rows)
        self.assertNotIn(99, sk)                      # too few calls: no reading at all
        self.assertEqual(sk[1]["pct"], 0.0)
        self.assertAlmostEqual(sk[10]["pct"], 0.9)
        self.assertAlmostEqual(sk[10]["score"], shrunk_alpha_score(10.0, 40))

    def test_small_lucky_sample_ranks_below_large_solid_one(self):
        sk = ip.analyst_percentiles([(1, 10, 30.0), (2, 80, 20.0)])
        self.assertLess(sk[1]["pct"], sk[2]["pct"])


class TestStockScores(unittest.TestCase):
    def setUp(self):
        self.sk = ip.analyst_percentiles(SKILL_ROWS)

    def test_sign_and_weight(self):
        calls = [_call(10, "AAA"), _call(1, "AAA"), _call(10, "BBB", "bearish"), _call(77, "AAA")]
        s = ip.stock_scores(calls, self.sk, AS_OF)
        # best analyst +0.4, worst analyst -0.5, unrated analyst ignored
        self.assertAlmostEqual(s["AAA"]["score"], 0.4 - 0.5)
        self.assertAlmostEqual(s["BBB"]["score"], -0.4)
        self.assertEqual(s["AAA"]["bulls"], 1)
        self.assertEqual(s["BBB"]["bears"], 1)

    def test_call_is_live_only_inside_its_own_window(self):
        calls = [
            _call(10, "T12", days_ago=300, window=365),              # target call, still live
            _call(10, "N3", days_ago=120, window=90, target=False),  # no target, expired
            _call(10, "OLD", days_ago=400, window=1825),             # capped at 12 months
            _call(10, "TODAY", days_ago=0),                          # same day: not known yet
        ]
        s = ip.stock_scores(calls, self.sk, AS_OF)
        self.assertEqual(set(s), {"T12"})

    def test_target_only_mode(self):
        p = ip.PickParams(call_mode="target_only")
        s = ip.stock_scores([_call(10, "A", target=False, window=90), _call(10, "B")], self.sk, AS_OF, p)
        self.assertEqual(set(s), {"B"})


class TestBuildPicks(unittest.TestCase):
    def _select(self, calls, momentum, sectors, params=ip.DEFAULT_PARAMS):
        return ip.select(AS_OF, SKILL_ROWS, calls, momentum, sectors, params)

    def test_one_per_sector_and_weights_sum_to_one(self):
        calls = [_call(10, "TECH1"), _call(9, "TECH1"), _call(10, "TECH2"),
                 _call(9, "HLTH1"), _call(9, "ENER1"), _call(8, "ENER1"), _call(1, "JUNK")]
        mom = {"TECH1": 0.5, "TECH2": 0.1, "HLTH1": 0.2, "ENER1": 0.3, "JUNK": 0.9}
        sec = {"TECH1": "Technology", "TECH2": "Technology", "HLTH1": "Healthcare",
               "ENER1": "Energy", "JUNK": "Energy"}
        r = self._select(calls, mom, sec)
        self.assertEqual({p["ticker"] for p in r["core"]}, {"TECH1", "HLTH1", "ENER1"})
        self.assertNotIn("JUNK", {p["ticker"] for p in r["picks"]})   # negative score never picked
        self.assertAlmostEqual(sum(p["weight"] for p in r["picks"]), 1.0)
        self.assertAlmostEqual(sum(p["weight"] for p in r["picks"] if p["bucket"] == ip.CORE), 0.70)

    def test_stock_without_price_history_cannot_be_picked(self):
        r = self._select([_call(10, "NOPX"), _call(9, "OK")], {"OK": 0.1},
                         {"NOPX": "Technology", "OK": "Technology"})
        self.assertEqual([p["ticker"] for p in r["core"]], ["OK"])

    def test_satellite_skips_stocks_sharing_analysts(self):
        # A and B are covered by the same analysts; C by different ones.
        calls = [_call(10, "A"), _call(9, "A"), _call(10, "B"), _call(9, "B"),
                 _call(8, "C"), _call(7, "C"), _call(6, "D")]
        mom = {"A": 0.9, "B": 0.8, "C": 0.1, "D": 0.05}
        # this test is about shared coverage only, so the top-analyst gate is off
        r = self._select(calls, mom, {t: "Technology" for t in mom}, ip.PickParams(min_top_bulls=0))
        sat = [p["ticker"] for p in r["satellite"]]
        self.assertEqual(sat[0], "A")
        self.assertNotIn("B", sat)
        self.assertEqual(r["skipped"], {"B": "A"})
        self.assertIn("C", sat)

    def test_no_candidates_gives_empty_portfolio(self):
        r = self._select([], {}, {})
        self.assertEqual(r["picks"], [])


class TestFreshAndIgnore(unittest.TestCase):
    def test_sections(self):
        sk = ip.analyst_percentiles(SKILL_ROWS)
        calls = [_call(10, "BIG", days_ago=2), _call(10, "BIG2", days_ago=2), _call(10, "BIG3", days_ago=2),
                 _call(1, "X", days_ago=1), _call(5, "MID", days_ago=1),
                 _call(10, "OLDCALL", days_ago=30), _call(10, "BEAR", "bearish", days_ago=1)]
        cov = ip.coverage_sets(calls, AS_OF)
        r = ip.fresh_and_ignore(calls, sk, cov, AS_OF)
        fresh = [x["ticker"] for x in r["fresh"]]
        self.assertEqual(len(fresh), 2)                       # max 2 per analyst
        self.assertTrue(set(fresh) <= {"BIG", "BIG2", "BIG3"})
        self.assertEqual([x["ticker"] for x in r["ignore"]], ["X"])


def _db(tables=True):
    db = MagicMock()

    def _execute(stmt, params=None):
        res = MagicMock()
        sql = str(stmt)
        res.scalar.return_value = ("x" if tables else None) if "to_regclass" in sql else None
        res.first.return_value = None
        res.fetchall.return_value = []
        res.rowcount = 0
        return res

    db.execute.side_effect = _execute
    return db


class TestSafetyGates(unittest.TestCase):
    def test_everything_is_a_noop_until_migrations_run(self):
        db = _db(tables=False)
        self.assertEqual(pj.build_run(db, AS_OF)["reason"], "not_set_up")
        self.assertEqual(pj.publish_run(db, 1)["reason"], "not_set_up")
        self.assertEqual(pj.fill_entry_prices(db), 0)
        self.assertEqual(pj.scorecard(db, AS_OF), {"ready": False, "live": False, "periods": []})
        self.assertEqual(investor_email.build_issue(db, AS_OF)["reason"], "not_set_up")

    def test_default_mode_is_off_and_does_nothing(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("INVESTOR_EMAIL_MODE", None)
            self.assertEqual(investor_email.mode(), "off")
            db = _db()
            self.assertEqual(investor_email.run_investor_weekly(db, AS_OF), {"mode": "off"})
            db.execute.assert_not_called()
        with patch.dict(os.environ, {"INVESTOR_EMAIL_MODE": "nonsense"}):
            self.assertEqual(investor_email.mode(), "off")

    def test_stale_run_cannot_be_published_without_force(self):
        db = _db()
        db.execute.side_effect = None
        res = MagicMock(); res.scalar.return_value = "x"; res.first.return_value = ("draft", False)
        db.execute.return_value = res
        self.assertEqual(pj.publish_run(db, 1)["reason"], "stale_data")
        self.assertTrue(pj.publish_run(db, 1, force=True)["ok"])

    def _issue(self, **kw):
        base = {"ok": True, "subject": "s", "html": "h", "run_id": 1,
                "run_published": True, "data_fresh": True}
        base.update(kw)
        return base

    def test_send_refuses_unpublished_stale_or_already_sent(self):
        db = _db()
        with patch.object(investor_email, "_send_one") as send:
            with patch.object(investor_email, "build_issue", return_value=self._issue(run_published=False)):
                self.assertEqual(investor_email.send_issue(db, AS_OF)["reason"], "no_published_portfolio")
            with patch.object(investor_email, "build_issue", return_value=self._issue(data_fresh=False)):
                self.assertEqual(investor_email.send_issue(db, AS_OF)["reason"], "stale_data")
            # claim fails (rowcount 0) => someone already sent this week's issue
            with patch.object(investor_email, "build_issue", return_value=self._issue()), \
                 patch.object(investor_email, "store_issue", return_value=7):
                self.assertEqual(investor_email.send_issue(db, AS_OF)["reason"], "already_sent")
            send.assert_not_called()

    def test_draft_mode_never_publishes_or_sends(self):
        db = _db()
        with patch.dict(os.environ, {"INVESTOR_EMAIL_MODE": "draft"}), \
             patch.object(pj, "fill_entry_prices", return_value=0), \
             patch.object(pj, "due_for_rebuild", return_value=True), \
             patch.object(pj, "build_run", return_value={"ok": True, "run_id": 3, "data_fresh": True}), \
             patch.object(pj, "publish_run") as publish, \
             patch.object(investor_email, "build_issue", return_value=self._issue()), \
             patch.object(investor_email, "store_issue", return_value=1), \
             patch.object(investor_email, "send_issue") as send:
            investor_email.run_investor_weekly(db, AS_OF)
            publish.assert_not_called()
            send.assert_not_called()

    def test_auto_mode_does_not_publish_a_stale_build(self):
        db = _db()
        with patch.dict(os.environ, {"INVESTOR_EMAIL_MODE": "auto"}), \
             patch.object(pj, "fill_entry_prices", return_value=0), \
             patch.object(pj, "due_for_rebuild", return_value=True), \
             patch.object(pj, "build_run", return_value={"ok": True, "run_id": 3, "data_fresh": False}), \
             patch.object(pj, "publish_run") as publish, \
             patch.object(investor_email, "build_issue", return_value={"ok": False}):
            investor_email.run_investor_weekly(db, AS_OF)
            publish.assert_not_called()

    def test_job_never_writes_to_predictions(self):
        import inspect
        src = inspect.getsource(pj) + inspect.getsource(investor_email)
        for verb in ("UPDATE predictions", "DELETE FROM predictions", "INSERT INTO predictions"):
            self.assertNotIn(verb, src)


class TestListQuality(unittest.TestCase):
    def _scores(self, **rows):
        return {tk: {"score": sc, "bulls": bulls, "bears": 0, "backers": {}} for tk, (sc, bulls) in rows.items()}

    def test_stock_without_a_top_analyst_behind_it_is_not_listed(self):
        scores = self._scores(GOOD=(2.0, 3), FILL=(0.4, 0))
        r = ip.build_picks(scores, {"GOOD": 0.2, "FILL": 0.3},
                           {"GOOD": "Technology", "FILL": "Real Estate"}, {})
        self.assertEqual({p["ticker"] for p in r["picks"]}, {"GOOD"})
        loose = ip.build_picks(scores, {"GOOD": 0.2, "FILL": 0.3},
                               {"GOOD": "Technology", "FILL": "Real Estate"}, {},
                               ip.PickParams(min_top_bulls=0))
        self.assertIn("FILL", {p["ticker"] for p in loose["picks"]})

    def test_no_overlap_option_lists_each_stock_once(self):
        scores = self._scores(A=(5.0, 4), B=(3.0, 2))
        args = (scores, {"A": 0.3, "B": 0.1}, {"A": "Technology", "B": "Technology"}, {})
        both = ip.build_picks(*args, ip.PickParams(n_satellite=1))
        self.assertEqual([p["ticker"] for p in both["core"]], ["A"])
        self.assertEqual([p["ticker"] for p in both["satellite"]], ["A"])
        once = ip.build_picks(*args, ip.PickParams(n_satellite=1, allow_overlap=False))
        self.assertEqual([p["ticker"] for p in once["core"]], ["B"])
        tickers = [p["ticker"] for p in once["picks"]]
        self.assertEqual(len(tickers), len(set(tickers)))

    def test_email_shows_a_double_listed_stock_once_with_combined_weight(self):
        pick = lambda bucket, w: {"ticker": "PYPL", "bucket": bucket, "sector": "Financial Services",
                                  "weight": w, "backers": [{"name": "Jane", "platform": "youtube"}]}
        other = {"ticker": "VLO", "bucket": "core", "sector": "Energy", "weight": 0.35,
                 "backers": [{"name": "Ryan", "platform": "institutional"}]}
        run = {"id": 1, "as_of_date": "2026-12-09", "effective_date": "2026-12-09", "status": "draft",
               "picks": [pick("satellite", 0.30), pick("core", 0.35), other]}
        h = investor_email.render_html({"issue_date": AS_OF, "run": run, "scorecard": {}, "fresh": [],
                                        "ignore": [], "data_problems": []})
        self.assertEqual(h.count("/asset/PYPL"), 1)
        self.assertIn("65.0%", h)
        self.assertIn("Financial Services: PYPL", h)
        self.assertIn("Jane (YouTube)", h)
        self.assertIn("Ryan (Wall Street)", h)
        self.assertAlmostEqual(run["picks"][0]["weight"], 0.30)   # the stored run is not changed


class TestEmailFirst(unittest.TestCase):
    def test_public_scorecard_hides_names_of_the_open_portfolio_only(self):
        pick = {"ticker": "AAA", "bucket": "core", "weight": 1.0}
        sc = {"ready": True, "live": True, "portfolio_return_pct": 3.0, "periods": [
            {"run_id": 2, "closed": False, "portfolio_return_pct": 1.0, "picks": [pick]},
            {"run_id": 1, "closed": True, "portfolio_return_pct": 2.0, "picks": [pick]},
        ]}
        pub = pj.hide_open_picks(sc)
        self.assertEqual(pub["periods"][0]["picks"], [])
        self.assertTrue(pub["periods"][0]["picks_hidden"])
        self.assertEqual(pub["periods"][0]["portfolio_return_pct"], 1.0)
        self.assertEqual(pub["periods"][1]["picks"], [pick])
        self.assertNotIn("picks_hidden", pub["periods"][1])
        self.assertNotIn("AAA", str(pub["periods"][0]))
        # the full scorecard (used for the email) is left untouched
        self.assertEqual(sc["periods"][0]["picks"], [pick])
        self.assertEqual(pj.hide_open_picks({"ready": False, "live": False, "periods": []})["periods"], [])


class TestEmailHtml(unittest.TestCase):
    def _html(self, **kw):
        ctx = {"issue_date": AS_OF, "run": None, "scorecard": {}, "fresh": [], "ignore": [],
               "data_problems": []}
        ctx.update(kw)
        return investor_email.render_html(ctx)

    def test_risk_note_unsubscribe_and_no_vendor_names(self):
        run = {"id": 1, "as_of_date": "2026-05-08", "effective_date": "2026-05-08", "status": "published",
               "picks": [{"ticker": "AAA", "bucket": "satellite", "sector": "Technology", "weight": 0.1,
                          "backers": [{"name": "Jane <b>Doe</b>", "firm": "Firm"}]}]}
        sc = {"live": True, "inception_date": "2026-05-11", "portfolio_return_pct": -4.2,
              "benchmark_return_pct": 1.0,
              "periods": [{"run_id": 1, "picks": [{"ticker": "AAA", "bucket": "satellite", "return_pct": -4.2}]}]}
        h = self._html(run=run, scorecard=sc)
        self.assertIn(_html.escape(investor_email.NOT_ADVICE_SHORT), h)
        self.assertIn(_html.escape(investor_email.NOT_ADVICE_FULL), h)
        # the notice comes before any stock
        self.assertLess(h.index(investor_email.NOT_ADVICE_SHORT[:40]), h.index("AAA"))
        # report what analysts said; never tell the reader what to do
        text = re.sub(r"<[^>]+>", " ", h).lower()
        for phrase in ("our picks", "we would", "you should", "your money", "you put", "before you act",
                       "we recommend", "portfolio", "never invest", "best stock"):
            self.assertNotIn(phrase, text)
        self.assertIn(investor_email.UNSUB_PLACEHOLDER, h)
        self.assertIn("-4.2%", h)
        self.assertIn("Jane &lt;b&gt;Doe&lt;/b&gt;", h)          # names are escaped
        low = h.lower()
        for vendor in ("benzinga", "polygon", "tiingo", "fmp", "financial modeling", "resend"):
            self.assertNotIn(vendor, low)

    def test_empty_state_and_stale_banner(self):
        h = self._html(data_problems=["no new analyst calls since 2026-10-05 (64 days)"])
        self.assertIn("No list has been published yet", h)
        self.assertIn("data is stale", h)


if __name__ == "__main__":
    unittest.main()
