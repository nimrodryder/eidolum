"""Free-source collectors (newsletters / blogs over RSS, Bluesky).

No network and no model here: feeds, API answers and model replies are
canned, and the database is SQLite in memory.
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.free_sources import bluesky, collect, common, extract, feeds, store  # noqa: E402

NOW = datetime.now(timezone.utc)
PUB = (NOW - timedelta(days=2)).strftime("%a, %d %b %Y %H:%M:%S +0000")
FILLER = " ".join(["The business keeps compounding and management allocates capital well."] * 40)
CALL = "I think Acme (NASDAQ: ACME) is worth $150 a share, about 50% above today's price, by the end of 2027."

RSS = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel><title>Value Letter</title>
<item><title>Acme deep dive</title><link>https://letter.example/p/acme</link>
<guid>https://letter.example/p/acme</guid><dc:creator>Dana</dc:creator>
<pubDate>{PUB}</pubDate>
<content:encoded><![CDATA[<p>{FILLER}</p><script>alert(1)</script>
<blockquote><p>Analysts at BigBank see $90.</p></blockquote><p>{CALL}</p>]]></content:encoded></item>
<item><title>Paid post</title><link>https://letter.example/p/paid</link>
<guid>https://letter.example/p/paid</guid><pubDate>{PUB}</pubDate>
<description>Short teaser. Subscribe to read.</description></item>
</channel></rss>""".encode()

ATOM = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
<entry><title>Post</title><id>tag:blog,2026:1</id>
<link rel="alternate" href="https://blog.example/post"/>
<published>2026-12-01T10:00:00Z</published><author><name>Lee</name></author>
<content type="html">&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;</content></entry></feed>"""


def model(extracted, verdicts):
    """Fake `claude -p`: first answer is the extraction, then the judge."""
    calls = []

    def call(prompt):
        calls.append(prompt)
        out = extracted if "DOCUMENTS:" in prompt else verdicts
        return json.dumps(out), {"input_tokens": 10, "output_tokens": 5}
    call.calls = calls
    return call


class FakeFetcher:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def get(self, url, etag=None, modified=None, check_robots=True):
        self.asked.append((url, etag))
        body = self.pages.get(url)
        if body is None:
            return {"status": 404, "body": b"", "etag": None, "modified": None}
        if etag == "v1":
            return {"status": 304, "body": b"", "etag": "v1", "modified": None}
        return {"status": 200, "body": body, "etag": "v1", "modified": None}

    def get_json(self, url, check_robots=False):
        self.asked.append((url, None))
        for key, val in self.pages.items():
            if key in url:
                return val
        raise RuntimeError("HTTP 404")


class StateDir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = (common.STATE_DIR, common.FLAG_DIR)
        common.STATE_DIR = Path(self._tmp.name) / "state"
        common.FLAG_DIR = Path(self._tmp.name) / "flags"

    def tearDown(self):
        common.STATE_DIR, common.FLAG_DIR = self._old
        self._tmp.cleanup()


class TestFeeds(unittest.TestCase):
    def test_rss_item_text_marks_quoted_blocks_and_drops_scripts(self):
        f = feeds.parse_feed(RSS)
        self.assertEqual(f["title"], "Value Letter")
        it = f["items"][0]
        self.assertEqual((it["url"], it["author"]), ("https://letter.example/p/acme", "Dana"))
        self.assertIn("> Analysts at BigBank see $90.", it["text"])
        self.assertIn(CALL, it["text"])
        self.assertNotIn("alert(1)", it["text"])
        self.assertLess((NOW - it["published"]).days, 4)

    def test_atom_entry(self):
        it = feeds.parse_feed(ATOM)["items"][0]
        self.assertEqual(it["url"], "https://blog.example/post")
        self.assertEqual(it["author"], "Lee")
        self.assertEqual(it["text"], "Hello & welcome")
        self.assertEqual(it["published"], datetime(2026, 12, 1, 10, tzinfo=timezone.utc))

    def test_feed_with_entities_or_wrong_root_is_refused(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel/></rss>'
        with self.assertRaises(ValueError):
            feeds.parse_feed(bomb)
        with self.assertRaises(ValueError):
            feeds.parse_feed(b"<html><body>login</body></html>")

    def test_clip_long_keeps_start_and_end(self):
        text = "A" * 20_000 + "B" * 20_000
        out = feeds.clip_long(text)
        self.assertLess(len(out), 24_100)
        self.assertTrue(out.startswith("A") and out.endswith("B"))


class TestExtract(unittest.TestCase):
    DOC = {"id": 1, "source": "newsletter", "author": "Dana", "title": "Acme",
           "published": NOW, "text": FILLER + "\n\n" + CALL}

    def test_judge_prompt_is_the_evaluated_one(self):
        self.assertTrue(extract.judge_prompt_ok())
        self.assertIn("{candidates}", extract.JUDGE_PROMPT.read_text(encoding="utf-8"))
        self.assertIn("{documents}", extract.EXTRACT_PROMPT.read_text(encoding="utf-8"))

    def test_quote_must_come_from_the_text(self):
        text = "He said “buy” — the stock   will hit $50 by June. Then more words follow here."
        self.assertTrue(extract.quote_in_text('He said "buy" - the stock will hit $50 by June.', text))
        self.assertTrue(extract.quote_in_text(
            "the stock will hit $50 by June... Then more words follow here.", text))
        self.assertFalse(extract.quote_in_text("the stock will hit $500 by June", text))
        self.assertFalse(extract.quote_in_text("", text))

    def test_clean_candidate_checks(self):
        docs = {1: self.DOC}
        base = {"doc": 1, "ticker": "$acme", "direction": "Bullish", "target_price": "150",
                "horizon_days": 400, "quote": CALL}
        c, why = extract.clean_candidate(base, docs)
        self.assertEqual((c["ticker"], c["direction"], c["target_price"], c["horizon_days"], why),
                         ("ACME", "bullish", 150.0, 400, ""))
        self.assertLessEqual(len(c["quote"]), extract.MAX_QUOTE_CHARS)
        for change, reason in (({"ticker": "USD"}, "bad_ticker"),
                               ({"ticker": "Acme Corp"}, "bad_ticker"),
                               ({"direction": "neutral"}, "bad_direction"),
                               ({"quote": "Acme will triple, trust me."}, "quote_not_in_text"),
                               ({"doc": 9}, "unknown_doc")):
            self.assertEqual(extract.clean_candidate({**base, **change}, docs), (None, reason))
        c, _ = extract.clean_candidate({**base, "target_price": 5e6, "horizon_days": 99999}, docs)
        self.assertEqual((c["target_price"], c["horizon_days"]), (None, None))

    def test_only_judge_approved_calls_with_same_direction_survive(self):
        text = (FILLER + "\n\n" + CALL + "\n\nBeta ($BETA) is going to zero within 12 months."
                + "\n\nGamma ($GAMA) will reach $10 by March.")
        doc = {**self.DOC, "text": text}
        extracted = [
            {"doc": 1, "ticker": "ACME", "direction": "bullish", "target_price": 150,
             "horizon_days": 380, "quote": CALL},
            {"doc": 1, "ticker": "BETA", "direction": "bearish", "target_price": None,
             "horizon_days": 365, "quote": "Beta ($BETA) is going to zero within 12 months."},
            {"doc": 1, "ticker": "GAMA", "direction": "bullish", "target_price": 10,
             "horizon_days": 90, "quote": "Gamma ($GAMA) will reach $10 by March."},
            {"doc": 1, "ticker": "ACME", "direction": "bullish", "quote": CALL},      # same ticker twice
            {"doc": 1, "ticker": "FAKE", "direction": "bullish", "quote": "made up"},
        ]
        verdicts = [{"id": 1, "valid": True, "reason": "forecast", "direction": "bullish"},
                    {"id": 2, "valid": False, "reason": "hedged", "direction": None},
                    {"id": 3, "valid": True, "reason": "forecast", "direction": "bearish"}]
        call, stats = model(extracted, verdicts), {}
        with tempfile.TemporaryDirectory() as tmp:
            old, common.STATE_DIR = common.STATE_DIR, Path(tmp)
            try:
                kept = extract.find_predictions([doc], call=call, stats=stats)
            finally:
                common.STATE_DIR = old
        self.assertEqual([(k["ticker"], k["judge_reason"]) for k in kept], [("ACME", "forecast")])
        self.assertEqual(stats["judge_hedged"], 1)
        self.assertEqual(stats["judge_direction_mismatch"], 1)
        self.assertEqual(stats["drop_quote_not_in_text"], 1)
        self.assertEqual(stats["drop_duplicate"], 1)
        judge_prompt = call.calls[1]
        self.assertIn("### Candidate id=1\nTicker: ACME\nPlatform: Newsletter article\n"
                      f"Extracted quote: {CALL}\nSurrounding text: ", judge_prompt)

    def test_a_candidate_the_judge_skips_is_not_accepted(self):
        extracted = [{"doc": 1, "ticker": "ACME", "direction": "bullish", "quote": CALL}]
        with tempfile.TemporaryDirectory() as tmp:
            old, common.STATE_DIR = common.STATE_DIR, Path(tmp)
            try:
                kept = extract.find_predictions([self.DOC], call=model(extracted, []))
            finally:
                common.STATE_DIR = old
        self.assertEqual(kept, [])

    def test_documents_are_batched_by_size(self):
        docs = [{"id": i, "text": "x" * 15_000} for i in range(5)]
        self.assertEqual([len(b) for b in extract.batch_documents(docs)], [2, 2, 1])


class TestScreens(unittest.TestCase):
    def test_article_screen(self):
        self.assertTrue(collect.article_worth_reading(CALL))
        self.assertFalse(collect.article_worth_reading("A note on patience and reading more books in 2027."))
        self.assertFalse(collect.article_worth_reading("Acme (NASDAQ: ACME) reported earnings."))

    def test_post_screen(self):
        self.assertTrue(bluesky.call_shaped("$NVDA target 200 by year end, I'm long"))
        self.assertTrue(bluesky.call_shaped("Bitcoin will hit $90k next month"))
        self.assertTrue(bluesky.call_shaped("NVDA fair value price target: 55"))
        self.assertFalse(bluesky.call_shaped("$NVDA is a great company"))
        self.assertFalse(bluesky.call_shaped("my price target for a used bike is $50, going to buy"))

    def test_age_and_seen(self):
        self.assertTrue(collect.too_old(None, 30))
        self.assertTrue(collect.too_old(NOW - timedelta(days=31), 30, NOW))
        self.assertFalse(collect.too_old(NOW - timedelta(days=29), 30, NOW))
        self.assertEqual(collect.remember(["a", "b"], ["b", "c"]), ["a", "b", "c"])


class TestBluesky(unittest.TestCase):
    def view(self, rkey, text, **rec):
        return {"uri": f"at://did:plc:abc/app.bsky.feed.post/{rkey}",
                "author": {"did": "did:plc:abc", "handle": "ann.bsky.social", "displayName": "Ann"},
                "record": {"text": text, "createdAt": "2026-12-09T12:00:00.000Z", **rec}}

    def test_author_feed_skips_reposts_and_replies(self):
        feed = {"feed": [
            {"post": self.view("1", "own post")},
            {"post": self.view("2", "someone else"), "reason": {"$type": "repost"}},
            {"post": self.view("3", "a reply", reply={"parent": {}})}]}
        posts = bluesky.author_feed(FakeFetcher({"getAuthorFeed": feed}), "ann.bsky.social")
        self.assertEqual([p["rkey"] for p in posts], ["1"])
        self.assertEqual(posts[0]["url"], "https://bsky.app/profile/did:plc:abc/post/1")
        self.assertEqual(posts[0]["published"], datetime(2026, 12, 9, 12, tzinfo=timezone.utc))

    def test_programs_wires_and_signal_sellers_are_not_followed(self):
        person = {"handle": "ann.bsky.social", "display": "Ann", "description": "Investor.", "labels": []}
        self.assertEqual(bluesky.looks_automated(person, []), "")
        self.assertEqual(bluesky.looks_automated({**person, "description": "Automated market alerts"}, []),
                         "automated_profile")
        self.assertEqual(bluesky.looks_automated({**person, "labels": ["bot"]}, []), "labelled_bot")
        burst = [{"text": "x", "published": NOW - timedelta(minutes=i)} for i in range(30)]
        self.assertEqual(bluesky.looks_automated(person, burst), "posts_too_often")
        promo = [{"text": "Join my private group for signals", "published": NOW - timedelta(days=i)}
                 for i in range(5)]
        self.assertEqual(bluesky.looks_automated(person, promo), "promo_signal_seller")


class TestFetcher(unittest.TestCase):
    def fetcher(self, robots, seen):
        class Resp:
            status = 200

            def __init__(self, body):
                self.body, self.headers = body, {"ETag": "abc"}

            def read(self, n):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=None):
            seen.append((req.full_url, dict(req.header_items())))
            return Resp(robots if req.full_url.endswith("/robots.txt") else b"<rss/>")
        t = [0.0]
        waits = []

        def sleep(s):
            waits.append(s)
            t[0] += s
        return common.Fetcher(opener=opener, sleep=sleep, clock=lambda: t[0]), waits

    def test_robots_txt_is_respected(self):
        seen = []
        f, _ = self.fetcher(b"User-agent: *\nDisallow: /feed/private\n", seen)
        self.assertEqual(f.get("https://a.example/feed/private")["status"], -1)
        r = f.get("https://a.example/feed", etag="old")
        self.assertEqual((r["status"], r["etag"]), (200, "abc"))
        urls = [u for u, _ in seen]
        self.assertEqual(urls.count("https://a.example/robots.txt"), 1)
        self.assertNotIn("https://a.example/feed/private", urls)
        headers = seen[-1][1]
        self.assertEqual(headers["If-none-match"], "old")
        self.assertIn("EidolumFeedReader", headers["User-agent"])

    def test_requests_to_one_host_are_spaced(self):
        f, waits = self.fetcher(b"", [])
        f.get("https://a.example/1", check_robots=False)
        f.get("https://a.example/2", check_robots=False)
        self.assertEqual(len(waits), 1)
        self.assertAlmostEqual(waits[0], common.HOST_PAUSE_S)


class TestSwitch(StateDir):
    def test_live_is_refused_while_the_switch_is_off(self):
        self.assertFalse(common.flag_enabled("newsletter_scout"))
        ran = []
        old = collect.run_newsletters
        collect.run_newsletters = lambda args: ran.append(args)
        try:
            self.assertEqual(collect.main(["newsletters", "--live"]), 0)
            self.assertEqual(ran, [])
            common.FLAG_DIR.mkdir(parents=True)
            (common.FLAG_DIR / ".newsletter_scout_enabled").write_text("1\n")
            self.assertTrue(common.flag_enabled("newsletter_scout"))
            self.assertFalse(common.flag_enabled("bluesky_scout"))
            collect.main(["newsletters", "--live"])
            self.assertEqual(len(ran), 1)
        finally:
            collect.run_newsletters = old

    def test_bluesky_live_also_needs_a_contact_address(self):
        common.FLAG_DIR.mkdir(parents=True)
        (common.FLAG_DIR / ".bluesky_scout_enabled").write_text("1\n")
        ran = []
        old, old_env = collect.run_bluesky, os.environ.pop("FREE_SOURCES_CONTACT", None)
        collect.run_bluesky = lambda args: ran.append(args)
        try:
            collect.main(["bluesky", "--live"])
            self.assertEqual(ran, [])
            os.environ["FREE_SOURCES_CONTACT"] = "contact@example.com"
            collect.main(["bluesky", "--live"])
            self.assertEqual(len(ran), 1)
        finally:
            collect.run_bluesky = old
            os.environ.pop("FREE_SOURCES_CONTACT", None)
            if old_env is not None:
                os.environ["FREE_SOURCES_CONTACT"] = old_env


def sqlite_db():
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    import models
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    models.Base.metadata.create_all(engine, tables=[models.Forecaster.__table__,
                                                    models.Prediction.__table__])
    with engine.begin() as c:
        c.execute(text("CREATE TABLE ticker_sectors (ticker VARCHAR PRIMARY KEY)"))
        c.execute(text("INSERT INTO ticker_sectors VALUES ('ACME')"))
    return sessionmaker(bind=engine)()


class TestNewsletterRun(StateDir):
    FEED = "https://letter.example/feed"
    EXTRACTED = [{"doc": 1, "ticker": "ACME", "direction": "bullish", "target_price": 150,
                  "horizon_days": 380, "quote": CALL},
                 {"doc": 1, "ticker": "ZZZZ", "direction": "bearish", "target_price": None,
                  "horizon_days": 90, "quote": FILLER[:70]}]
    VERDICTS = [{"id": 1, "valid": True, "reason": "forecast", "direction": "bullish"},
                {"id": 2, "valid": True, "reason": "forecast", "direction": "bearish"}]

    def setUp(self):
        super().setUp()
        self._seeds = collect.load_newsletter_seeds
        seed = {"feed": self.FEED, "name": "Value Letter", "site": "https://letter.example",
                "host": "letter.example", "handle": "nl_letterexample", "channel_id": "nl:letter.example"}
        collect.load_newsletter_seeds = lambda path=None: [seed]
        self.db = sqlite_db()

    def tearDown(self):
        collect.load_newsletter_seeds = self._seeds
        self.db.close()
        super().tearDown()

    def run_once(self, **kw):
        args = SimpleNamespace(live=False, probe=False, only=None, max_items=8)
        args.__dict__.update(kw)
        fetcher = FakeFetcher({self.FEED: RSS})
        out = collect.run_newsletters(args, call=model(self.EXTRACTED, self.VERDICTS),
                                      fetcher=fetcher, db=self.db)
        return out, fetcher

    def rows(self):
        from sqlalchemy import text
        return self.db.execute(text(
            "SELECT ticker, direction, target_price, window_days, source_type, verified_by, "
            "source_url, exact_quote, context, outcome, source_platform_id, forecaster_id "
            "FROM predictions")).fetchall()

    def test_probe_touches_no_database_and_reports_yield(self):
        report, _ = self.run_once(probe=True)
        self.assertEqual(self.rows(), [])
        s = report["feeds"][self.FEED]
        self.assertEqual((s["to_model"], s["teasers"], s["valid"]), (1, 1, 2))
        self.assertEqual(report["predictions"][0]["url"], "https://letter.example/p/acme")
        self.assertTrue(list(common.STATE_DIR.glob("probe_newsletters_*.json")))
        self.assertFalse((common.STATE_DIR / "newsletters_state.json").exists())

    def test_dry_run_writes_nothing(self):
        out, _ = self.run_once()
        self.assertEqual((out["would_insert"], out["inserted"], out["unknown_ticker"]), (1, 0, 1))
        self.assertEqual(self.rows(), [])
        self.assertFalse((common.STATE_DIR / "newsletters_state.json").exists())

    def test_live_inserts_once_with_a_short_quote_and_link_only(self):
        out, _ = self.run_once(live=True)
        self.assertEqual((out["inserted"], out["new_forecasters"], out["unknown_ticker"]), (1, 1, 1))
        (r,) = self.rows()
        self.assertEqual(tuple(r[:7]), ("ACME", "bullish", 150.0, 380, "newsletter",
                                        "newsletter_scout", "https://letter.example/p/acme"))
        self.assertEqual((r[7], r[8], r[9]), (CALL, "Value Letter: Acme deep dive", "pending"))
        self.assertTrue(r[10].startswith("nl_") and r[10].endswith("_ACME"))
        import models
        f = self.db.get(models.Forecaster, r[11])
        self.assertEqual((f.name, f.platform, f.channel_id), ("Value Letter", "newsletter", "nl:letter.example"))
        # every stored text field is short: no article body in the database
        self.assertNotIn(FILLER[:60], " ".join(str(x) for x in r))

        state = json.loads((common.STATE_DIR / "newsletters_state.json").read_text())
        fs = state["feeds"][self.FEED]
        self.assertEqual((fs["etag"], len(fs["seen"])), ("v1", 2))

        # second run: the feed answers "unchanged"; nothing is read or inserted
        out2, fetcher2 = self.run_once(live=True)
        self.assertEqual(fetcher2.asked, [(self.FEED, "v1")])
        self.assertEqual((out2["docs_to_model"], out2["inserted"]), (0, 0))
        self.assertEqual(len(self.rows()), 1)

    def test_same_post_is_never_inserted_twice(self):
        self.run_once(live=True)
        (common.STATE_DIR / "newsletters_state.json").unlink()      # lose the local state
        out, _ = self.run_once(live=True)
        self.assertEqual((out["inserted"], out["duplicates"]), (0, 1))
        self.assertEqual(len(self.rows()), 1)

    def test_forget_blanks_and_hides_an_authors_rows(self):
        from sqlalchemy import text
        self.run_once(live=True)
        fid = self.rows()[0][11]
        self.assertEqual(store.forget(self.db, forecaster_id=fid, commit=False), 1)
        self.assertEqual(self.rows()[0][7], CALL)
        self.assertEqual(store.forget(self.db, forecaster_id=fid, commit=True), 1)
        r = self.db.execute(text("SELECT exact_quote, source_verbatim_quote, context, "
                                 "is_no_gradeable_claim, outcome FROM predictions")).fetchone()
        self.assertEqual((r[0], r[1], r[2], bool(r[3]), r[4]), (None, None, None, True, "unresolved"))


class TestExistingProfiles(unittest.TestCase):
    """A person already followed on YouTube must not get a second profile."""

    def setUp(self):
        import models
        self.db = sqlite_db()
        self.F = models.Forecaster
        self.db.add_all([
            self.F(id=1, name="Dana Levi", handle="danalevi", channel_id="UC1", platform="youtube"),
            self.F(id=2, name="Sam Twin", handle="samtwin", channel_id="UC2", platform="youtube"),
            self.F(id=3, name="Sam Twin", handle="samtwin_x", channel_id="x:1", platform="x"),
            self.F(id=4, name="Rita Bank", handle="ritabank", channel_id="a:1",
                   platform="institutional")])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def find(self, name, person=True, **kw):
        f = store.find_forecaster(self.db, channel_id="nl:x.example", handle="nl_xexample",
                                  person_name=name if person else None, **kw)
        return f.id if f else None

    def test_named_person_is_filed_under_the_one_existing_creator_profile(self):
        self.assertEqual(self.find("dana levi "), 1)
        self.assertIsNone(self.find("Dana Levi", person=False))      # a publication name
        self.assertIsNone(self.find("Sam Twin"))                     # two profiles: no guess
        self.assertIsNone(self.find("Rita Bank"))                    # an analyst, not a creator
        self.assertEqual(self.find("Sam Twin", link_id=3), 3)        # explicit link wins

    def test_seed_file_links_people(self):
        seeds = {s["name"]: s for s in collect.load_newsletter_seeds()}
        spec = collect.forecaster_spec_newsletter(seeds["Anthony Pompliano"])
        self.assertEqual((spec["link_id"], spec["person_name"]), (11456, "Anthony Pompliano"))
        self.assertIsNone(collect.forecaster_spec_newsletter(seeds["The Bear Cave"])["person_name"])


class TestBlueskyRun(StateDir):
    def test_probe_follows_only_accounts_that_clear_the_bar(self):
        def view(rkey, text, days):
            return {"post": {"uri": f"at://did:plc:ann/app.bsky.feed.post/{rkey}",
                             "author": {"did": "did:plc:ann", "handle": "ann.bsky.social",
                                        "displayName": "Ann"},
                             "record": {"text": text, "createdAt":
                                        (NOW - timedelta(days=days)).isoformat()}}}
        feed = {"feed": [view("a", "$ACME target 150 by June, I'm long", 1),
                         view("b", "$BETA short, target 5 by year end", 8),
                         view("c", "lunch was good", 20)]}
        prof = {"did": "did:plc:ann", "handle": "ann.bsky.social", "displayName": "Ann",
                "description": "Investor", "followersCount": 900, "postsCount": 50}
        fetcher = FakeFetcher({"getProfile": prof, "getAuthorFeed": feed})
        extracted = [{"doc": 1, "ticker": "ACME", "direction": "bullish", "target_price": 150,
                      "horizon_days": 180, "quote": "$ACME target 150 by June, I'm long"},
                     {"doc": 2, "ticker": "BETA", "direction": "bearish", "target_price": 5,
                      "horizon_days": 20, "quote": "$BETA short, target 5 by year end"}]
        verdicts = [{"id": 1, "valid": True, "reason": "forecast", "direction": "bullish"},
                    {"id": 2, "valid": True, "reason": "forecast", "direction": "bearish"}]
        m = collect.probe_account(fetcher, "ann.bsky.social", call=model(extracted, verdicts))
        self.assertEqual((m["call_shaped"], m["valid"], m["would_promote"]), (2, 2, True))

        bot = {**prof, "description": "Automated news alerts"}
        m = collect.probe_account(FakeFetcher({"getProfile": bot, "getAuthorFeed": feed}),
                                  "ann.bsky.social", call=model([], []))
        self.assertEqual((m["would_promote"], m["decision"]), (False, "automated_profile"))

        small = {**prof, "followersCount": 3}
        m = collect.probe_account(FakeFetcher({"getProfile": small, "getAuthorFeed": feed}),
                                  "ann.bsky.social", call=model([], []))
        self.assertFalse(m["would_promote"])

    def test_an_account_named_by_handle_and_by_did_is_read_once(self):
        prof = {"did": "did:plc:ann", "handle": "ann.bsky.social", "displayName": "Ann",
                "description": "Investor", "followersCount": 900, "postsCount": 50}
        fetcher = FakeFetcher({"getProfile": prof, "getAuthorFeed": {"feed": []}})
        old = (collect.load_bluesky_seeds, collect.discover)
        collect.load_bluesky_seeds = lambda: ["ann.bsky.social"]
        collect.discover = lambda f, state, known: ["did:plc:ann", "did:plc:ann"]
        try:
            report = collect.run_bluesky(
                SimpleNamespace(live=False, probe=True, discover=True),
                call=model([], []), fetcher=fetcher)
        finally:
            collect.load_bluesky_seeds, collect.discover = old
        self.assertEqual(report["summary"]["probed"], 1)
        self.assertEqual(sum("getAuthorFeed" in u for u, _ in fetcher.asked), 1)


class TestProbeFindings(unittest.TestCase):
    """Things the first real run on live feeds showed."""

    def test_double_encoded_feed_text_is_repaired(self):
        good = "bitcoin’s price — “up” to €5, café"
        bad = "".join(chr(b) if b in (0x81, 0x8D, 0x8F, 0x90, 0x9D)
                      else bytes([b]).decode("cp1252") for b in good.encode("utf-8"))
        self.assertNotEqual(bad, good)
        self.assertEqual(feeds.fix_mojibake(bad), good)
        self.assertEqual(feeds.fix_mojibake(good), good)
        self.assertEqual(feeds.fix_mojibake("Señor Ãngel pays £5"), "Señor Ãngel pays £5")
        self.assertEqual(feeds.html_to_text(f"<p>{bad}</p>"), good)

    def test_a_call_with_no_number_target_or_horizon_is_dropped(self):
        text = "I think bitcoin will grind up in price over the coming decade. " + CALL
        docs = {1: {"id": 1, "text": text}}
        vague = {"doc": 1, "ticker": "BTC", "direction": "bullish", "target_price": None,
                 "horizon_days": None,
                 "quote": "bitcoin will grind up in price over the coming decade"}
        self.assertEqual(extract.clean_candidate(vague, docs), (None, "no_anchor"))
        c, why = extract.clean_candidate({**vague, "horizon_days": 3650}, docs)
        self.assertEqual((why, c["horizon_days"]), ("", 3650))
        pct = {**vague, "ticker": "ACME", "quote": "about 50% above today's price"}
        self.assertEqual(extract.clean_candidate(pct, docs)[1], "")

    def test_article_screen_sees_tickers_in_brackets(self):
        tail = " We expect about 40% upside over the next year."
        self.assertTrue(collect.article_worth_reading("Alphabet (GOOGL) looks cheap." + tail))
        self.assertTrue(collect.article_worth_reading("Nvidia's stock looks cheap." + tail))
        self.assertFalse(collect.article_worth_reading("Rates may fall." + tail))

    def test_feeds_that_failed_in_the_real_run_are_off(self):
        hosts = {s["host"] for s in collect.load_newsletter_seeds()}
        self.assertEqual(len(hosts), 35)
        self.assertFalse(hosts & {"valuedegen.substack.com", "sprucepointcap.com",
                                  "citronresearch.com", "pracap.com", "kerrisdalecap.com"})


if __name__ == "__main__":
    unittest.main()
