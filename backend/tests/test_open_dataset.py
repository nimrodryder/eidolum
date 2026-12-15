"""Open dataset export (scripts/open_dataset).

Pins what may be published and that the numbers match the live site:
  - only allowlisted columns, eidolum.com links, sources Wall St / YouTube / X
  - a forecaster needs 30 checked calls; a year or sector row needs 10
  - accuracy: Right 1, Close 1/2, Wrong 0
  - return vs S&P 500: up calls, 13-week windows closed in the last 2 years
  - always-up: same rule as the profile, including a 0% move
  - on Postgres: the export reads the same rows the profile does, and its
    session refuses writes
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.open_dataset import build as B
from scripts.open_dataset.build import Call, NotPublishable, assert_publishable, build_tables

AS_OF = dt.date(2026, 12, 15)


def call(fid=1, group="wallst", direction="bullish", outcome="hit",
         call_date=dt.date(2025, 3, 1), checked=dt.date(2025, 6, 1), sector="Technology",
         alpha=None, close13=None, ret=None):
    return Call(fid, group, direction, outcome, call_date, checked, sector, alpha, close13, ret)


def many(n, **kw):
    return [call(**kw) for _ in range(n)]


class TestInclusion(unittest.TestCase):
    def test_thirty_checked_calls_floor(self):
        rows = many(29) + many(5, outcome="pending")
        self.assertEqual(build_tables(rows, {1: "A"}, AS_OF)["forecasters"], [])
        rows = many(30)
        self.assertEqual(len(build_tables(rows, {1: "A"}, AS_OF)["forecasters"]), 1)

    def test_never_publish_groups_even_if_asked(self):
        for group in ("community", "stocktwits", "other"):
            rows = many(40, group=group)
            t = build_tables(rows, {1: "A"}, AS_OF, sources=(group, "wallst"))
            self.assertEqual(t["forecasters"], [], group)

    def test_source_switch(self):
        rows = many(40, fid=1, group="wallst") + many(40, fid=2, group="youtube")
        t = build_tables(rows, {1: "A", 2: "B"}, AS_OF, sources=("wallst",))
        self.assertEqual([r["forecaster_id"] for r in t["forecasters"]], [1])

    def test_majority_group_and_only_its_calls(self):
        rows = many(35, group="youtube") + many(10, group="x", outcome="miss")
        r = build_tables(rows, {1: "A"}, AS_OF)["forecasters"][0]
        self.assertEqual((r["source"], r["checked_calls"], r["wrong"]), ("YouTube", 35, 0))


class TestSummaryOnly(unittest.TestCase):
    def test_youtube_only_as_a_total_row(self):
        d = AS_OF - dt.timedelta(days=30)
        rows = many(40, fid=1, group="wallst") \
            + many(35, fid=2, group="youtube", outcome="miss") \
            + many(10, fid=2, group="youtube", outcome="pending", alpha=3.0, close13=d, ret=4.0) \
            + many(31, fid=3, group="youtube")
        t = build_tables(rows, {1: "A", 2: "Chan B", 3: "Chan C"}, AS_OF,
                         sources=("wallst", "x"), summary_only=("youtube",))
        self.assertEqual([r["forecaster_id"] for r in t["forecasters"]], [1])
        self.assertTrue(all(r["forecaster_id"] == 1 for r in t["forecaster_years"]))
        self.assertTrue(all(r["forecaster_id"] == 1 for r in t["forecaster_sectors"]))
        yt = next(r for r in t["summary_by_source"] if r["source"] == "YouTube")
        self.assertEqual((yt["forecasters"], yt["checked_calls"], yt["right"], yt["wrong"]),
                         (2, 66, 31, 35))
        self.assertEqual((yt["up_calls_13w_last_2y"], yt["avg_13w_vs_sp500_pts_last_2y"]), (10, 3.0))
        self.assertEqual(yt["per_forecaster_rows"], "no")
        ws = next(r for r in t["summary_by_source"] if r["source"] == "Wall St")
        self.assertEqual(ws["per_forecaster_rows"], "yes")
        flat = repr(t)
        self.assertNotIn("Chan B", flat)
        self.assertNotIn("Chan C", flat)

    def test_summary_only_never_overrides_never_publish(self):
        t = build_tables(many(40, group="community"), {1: "U"}, AS_OF,
                         sources=(), summary_only=("community",))
        self.assertEqual(t["summary_by_source"], [])


class TestScores(unittest.TestCase):
    def test_accuracy_counts_close_as_half(self):
        rows = many(20, outcome="hit") + many(10, outcome="near") + many(5, outcome="incorrect") \
            + many(5, outcome="correct")
        r = build_tables(rows, {1: "A"}, AS_OF)["forecasters"][0]
        self.assertEqual((r["right"], r["close"], r["wrong"], r["checked_calls"]), (25, 10, 5, 40))
        self.assertEqual(r["accuracy_pct"], round(100 * 30 / 40, 1))

    def test_return_vs_sp500_up_calls_last_two_years(self):
        recent = AS_OF - dt.timedelta(days=100)
        old = AS_OF - dt.timedelta(days=800)
        rows = many(30) \
            + many(10, outcome="pending", alpha=4.0, close13=recent, ret=5.0) \
            + many(10, outcome="pending", alpha=-6.0, close13=old, ret=-1.0) \
            + many(10, outcome="pending", direction="bearish", alpha=50.0, close13=recent, ret=-3.0) \
            + many(3, outcome="pending", alpha=99.0, close13=AS_OF + dt.timedelta(days=5), ret=1.0)
        r = build_tables(rows, {1: "A"}, AS_OF)["forecasters"][0]
        self.assertEqual((r["up_calls_13w_last_2y"], r["avg_13w_vs_sp500_pts_last_2y"]), (10, 4.0))
        self.assertEqual((r["up_calls_13w_all_time"], r["avg_13w_vs_sp500_pts_all_time"]), (20, -1.0))

    def test_return_needs_ten_up_calls(self):
        rows = many(30) + many(9, outcome="pending", alpha=4.0,
                               close13=AS_OF - dt.timedelta(days=10), ret=1.0)
        r = build_tables(rows, {1: "A"}, AS_OF)["forecasters"][0]
        self.assertEqual(r["up_calls_13w_last_2y"], 9)
        self.assertIsNone(r["avg_13w_vs_sp500_pts_last_2y"])

    def test_always_up_matches_profile_rule(self):
        d = AS_OF - dt.timedelta(days=30)
        rows = many(30) \
            + many(6, outcome="pending", alpha=1.0, close13=d, ret=2.0) \
            + many(2, outcome="pending", alpha=1.0, close13=d, ret=-2.0) \
            + many(1, outcome="pending", direction="bearish", alpha=1.0, close13=d, ret=-2.0) \
            + many(1, outcome="pending", direction="bearish", alpha=1.0, close13=d, ret=0.0)
        r = build_tables(rows, {1: "A"}, AS_OF)["forecasters"][0]
        # 10 calls: right = 6 up that rose + 1 down that fell = 7; rose = 6.
        # A 0% move is neither "rose" nor a right down call (profile: return < 0).
        self.assertEqual(r["direction_calls_last_2y"], 10)
        self.assertEqual(r["direction_right_pct_last_2y"], 70.0)
        self.assertEqual(r["always_up_pct_last_2y"], 60.0)
        self.assertEqual(r["edge_vs_always_up_pts_last_2y"], 10.0)

    def test_year_and_sector_rows_need_ten_calls(self):
        rows = many(25, checked=dt.date(2025, 5, 1)) \
            + many(9, checked=dt.date(2024, 5, 1), sector="Energy")
        t = build_tables(rows, {1: "A"}, AS_OF)
        self.assertEqual([y["year"] for y in t["forecaster_years"]], [2025])
        self.assertEqual([s["sector"] for s in t["forecaster_sectors"]], ["Technology"])

    def test_other_and_unknown_sectors_not_listed(self):
        rows = many(15, sector="Other") + many(15, sector="Unknown") + many(15)
        t = build_tables(rows, {1: "A"}, AS_OF)
        self.assertEqual([s["sector"] for s in t["forecaster_sectors"]], ["Technology"])

    def test_summary_adds_up(self):
        rows = many(30, fid=1) + many(40, fid=2, outcome="miss")
        t = build_tables(rows, {1: "A", 2: "B"}, AS_OF)
        s = t["summary_by_source"][0]
        self.assertEqual((s["source"], s["forecasters"], s["checked_calls"], s["right"], s["wrong"]),
                         ("Wall St", 2, 70, 30, 40))


class TestGuard(unittest.TestCase):
    def _ok(self):
        return build_tables(many(30), {1: "A"}, AS_OF)

    def test_finished_tables_pass(self):
        assert_publishable(self._ok())

    def test_extra_column_rejected(self):
        t = self._ok()
        t["forecasters"][0]["ticker"] = "NVDA"
        with self.assertRaises(NotPublishable):
            assert_publishable(t)

    def test_foreign_link_rejected(self):
        t = self._ok()
        t["forecasters"][0]["eidolum_url"] = "https://www.youtube.com/watch?v=x"
        with self.assertRaises(NotPublishable):
            assert_publishable(t)

    def test_unknown_table_rejected(self):
        with self.assertRaises(NotPublishable):
            assert_publishable({"calls": []})

    def test_allowlist_has_no_third_party_column_names(self):
        for cols in (B.FORECASTER_COLUMNS, B.YEAR_COLUMNS, B.SECTOR_COLUMNS,
                     B.SOURCE_SUMMARY_COLUMNS):
            for col in cols:
                self.assertFalse(any(w in col for w in B.FORBIDDEN_WORDS), col)


class TestCard(unittest.TestCase):
    def _card(self, sources):
        from scripts.open_dataset.export import render_card
        t = build_tables(many(30), {1: "A"}, AS_OF, sources)
        meta = {"version": "v1", "snapshot_date": "2026-12-15", "sources": list(sources),
                "summary_only_sources": ["youtube"] if "youtube" not in sources else []}
        return render_card(t, meta, "hello@example.com")

    def test_card_carries_disclaimer_limits_and_licence(self):
        card = self._card(("wallst", "x"))
        self.assertIn("It is not investment advice.", card)
        self.assertIn("license: cc-by-nc-4.0", card)
        self.assertIn("rows with names cover Wall St and X only. YouTube is one total row.", card)
        self.assertIn("no per-channel rows", card)
        self.assertLess(card.index("## Limits"), card.index("## How a call is checked"))
        self.assertNotIn("{", card.split("---", 2)[2].replace("```", ""))

    def test_card_avoids_banned_words(self):
        card = self._card(("wallst", "youtube", "x")).lower()
        for word in (" alpha", "expert", "guru", "most accurate", "tamper-proof",
                     "complete", "top picks", "!"):
            self.assertNotIn(word, card, word)


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestExportOnPostgres(unittest.TestCase):
    """The export's SQL against a real Postgres, checked against the
    profile's own always-up and track-record numbers."""

    def setUp(self):
        from sqlalchemy import create_engine, text
        self.text = text
        self.url = os.environ["TEST_PG_URL"]
        self.engine = create_engine(self.url)
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, forecasters, ticker_sectors, "
                           "prediction_alpha_13w"))
            c.execute(text("CREATE TABLE forecasters (id int PRIMARY KEY, name text)"))
            c.execute(text("INSERT INTO forecasters VALUES (7, 'Analyst Seven'), (8, 'Site User'), "
                           "(9, 'Channel Nine')"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, sector text)"))
            c.execute(text("INSERT INTO ticker_sectors VALUES ('XOM', 'Energy')"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, forecaster_id int, ticker text, "
                "direction text, outcome text, prediction_date timestamp, evaluation_date timestamp, "
                "sector text, source_type text, verified_by text, source_timestamp_seconds int, "
                "conviction_level text, is_reported_speech boolean, is_ambiguous_symbol boolean, "
                "is_weak_basket_call boolean, is_holding_disclosure boolean, is_no_claim boolean, "
                "is_no_gradeable_claim boolean)"))
            c.execute(text(
                "CREATE TABLE prediction_alpha_13w (prediction_id int PRIMARY KEY, forecaster_id int, "
                "window_close date, alpha_13w float, stock_return float, spy_return float)"))

    def tearDown(self):
        self.engine.dispose()

    def _add(self, fid, n, outcome="hit", direction="bullish", ticker="NVDA", sector="Technology",
             source_type="article", verified_by=None, alpha=None, ret=None, days_ago=200,
             conviction=None, ts_sec=None):
        today = dt.date.today()
        checked = dt.datetime.combine(today - dt.timedelta(days=days_ago), dt.time())
        with self.engine.begin() as c:
            for _ in range(n):
                pid = c.execute(self.text(
                    "INSERT INTO predictions (forecaster_id, ticker, direction, outcome, "
                    "prediction_date, evaluation_date, sector, source_type, verified_by, "
                    "conviction_level, source_timestamp_seconds) VALUES "
                    "(:f, :t, :d, :o, :pd, :ed, :s, :st, :vb, :cv, :ts) RETURNING id"),
                    {"f": fid, "t": ticker, "d": direction, "o": outcome,
                     "pd": checked - dt.timedelta(days=91), "ed": checked, "s": sector,
                     "st": source_type, "vb": verified_by, "cv": conviction, "ts": ts_sec}).scalar()
                if alpha is not None:
                    c.execute(self.text("INSERT INTO prediction_alpha_13w VALUES "
                                        "(:p, :f, :w, :a, :r, 1)"),
                              {"p": pid, "f": fid, "w": checked.date(), "a": alpha, "r": ret})

    def _export(self, sources=("wallst", "youtube", "x")):
        from scripts.open_dataset.export import read_calls
        calls, names = read_calls(self.url)
        return build_tables(calls, names, dt.date.today(), sources)

    def test_end_to_end_matches_profile(self):
        from sqlalchemy.orm import sessionmaker
        from routers.forecasters import _always_up_baseline

        self._add(7, 20, alpha=5.0, ret=8.0)
        self._add(7, 6, outcome="near", alpha=-1.0, ret=-0.5)
        self._add(7, 8, outcome="miss", direction="bearish", alpha=-3.0, ret=2.0)
        self._add(7, 12, outcome="hit", ticker="XOM", sector=None, alpha=2.0, ret=0.0,
                  days_ago=500)
        # Hidden by the site's own filters: hedged calls.
        self._add(7, 50, outcome="miss", conviction="hedged", alpha=-50.0, ret=-50.0)
        # A site user's calls never appear.
        self._add(8, 60, verified_by="user")
        # YouTube rows without a timestamp are hidden; with one they count.
        self._add(9, 40, source_type="youtube")
        self._add(9, 31, source_type="youtube", ts_sec=120)

        t = self._export()
        by_id = {r["forecaster_id"]: r for r in t["forecasters"]}
        self.assertEqual(set(by_id), {7, 9})
        r = by_id[7]
        self.assertEqual((r["right"], r["close"], r["wrong"], r["checked_calls"]), (32, 6, 8, 46))
        self.assertEqual(r["source"], "Wall St")
        self.assertEqual(by_id[9]["checked_calls"], 31)
        self.assertEqual(by_id[9]["source"], "YouTube")
        # Sector falls back to the ticker's reference sector.
        secs = {(s["forecaster_id"], s["sector"]) for s in t["forecaster_sectors"]}
        self.assertIn((7, "Energy"), secs)

        db = sessionmaker(bind=self.engine)()
        try:
            from routers.leaderboard import _leaderboard_filter_clauses
            where, params, _ = _leaderboard_filter_clauses(db, scored_only=False)
            site = _always_up_baseline(db, 7, where, params)
        finally:
            db.close()
        self.assertEqual(r["direction_calls_last_2y"], site["direction_calls"])
        self.assertEqual(r["direction_right_pct_last_2y"], site["direction_right_pct"])
        self.assertEqual(r["always_up_pct_last_2y"], site["always_up_pct"])
        # 13-week return: 20 up calls at +5 and 6 at -1, all in the last 2 years.
        self.assertEqual(r["up_calls_13w_last_2y"], 38)
        self.assertEqual(r["avg_13w_vs_sp500_pts_last_2y"],
                         round((20 * 5.0 + 6 * -1.0 + 12 * 2.0) / 38, 2))

    def test_session_is_read_only(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.exc import DBAPIError
        engine = create_engine(self.url)
        with engine.connect() as conn:
            conn.execute(text("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY"))
            conn.commit()
            with self.assertRaises(DBAPIError):
                conn.execute(text("INSERT INTO forecasters VALUES (99, 'x')"))
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
