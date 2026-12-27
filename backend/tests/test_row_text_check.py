"""Row against its own text (services/row_text_check + jobs/replay_check
check 5, 2026-12-25).

The real cases come from the 2026-12-22 creator file (stored rows 613297,
613304, 613816, 613817, 613305-613315) and the 2026-12-23 Wall St check;
the quote text of 606824 (DLNG for Duolingo) is paraphrased, the rest is
copied from the hand-read file. The Postgres part runs when TEST_PG_URL is
set (a throwaway local cluster); otherwise it is skipped.
"""
import json
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import row_text_check as rtc

NAMES = [("MU", "Micron Technology Inc"), ("TSM", "Taiwan Semiconductor Manufacturing Co Ltd"),
         ("LLY", "Eli Lilly and Co"), ("PFE", "Pfizer Inc"), ("SOFI", "SoFi Technologies Inc"),
         ("DLNG", "Dynagas LNG Partners LP"), ("DUOL", "Duolingo Inc"), ("TGT", "Target Corp"),
         ("NVDA", "NVIDIA Corp"), ("AMD", "Advanced Micro Devices Inc"), ("SAND", "Sandstorm Gold Ltd"),
         ("SNDK", "Sandisk Corp"), ("GOOGL", "Alphabet Inc Class A"), ("GOOG", "Alphabet Inc Class C")]


def spoken(**kw):
    row = {"ticker": "MU", "direction": "bullish", "target": None, "entry": None, "quote": "",
           "label_text": None, "is_coin": False}
    row.update(kw)
    return rtc.check_spoken(row, rtc.NameIndex(NAMES))


class TestCreatorFileRows(unittest.TestCase):
    def test_target_not_in_passage_lly_613297(self):
        q = ("I have all three of them rated as a buy. But if I had to pick only one of them for 2026, "
             "I would start with Eli Lilly. Second place will be Novo Nordisk and then third place will be Pfizer.")
        self.assertEqual(spoken(ticker="LLY", target=1600, entry=1023.80, quote=q), ["target_missing"])

    def test_mu_613817_target_missing_and_below_price(self):
        q = ("If I had to pick only one of these semiconductor manufacturing companies for 2026, I would say "
             "the best one to buy in 2026 would be Micron.")
        self.assertEqual(spoken(ticker="MU", target=263, entry=327.02, quote=q),
                         ["target_missing", "target_other_side"])

    def test_tsm_613816_label_says_bullish_row_says_bearish(self):
        q = ("Taiwan Semiconductor Manufacturing Company I calculated a fair value at $257. The current market "
             "price is $34. After accounting for a margin of safety, I would say that TSMC is slightly overvalued")
        r = spoken(ticker="TSM", direction="bearish", target=257, entry=318.01, quote=q,
                   label_text="Parkev Tatevosian, CFA: Bullish on TSM")
        self.assertEqual(r, ["direction_vs_label"])

    def test_sofi_613804_words_say_bullish_row_says_bearish(self):
        q = ("I've been bullish on SoFi stock for a long time. I think the business plan, the business model "
             "fits with the US consumer and the direction they're going.")
        self.assertEqual(spoken(ticker="SOFI", direction="bearish", quote=q), ["direction_vs_words"])

    def test_dlng_for_duolingo(self):
        q = "Duolingo keeps adding paying users and I think this stock goes a lot higher from here."
        self.assertEqual(spoken(ticker="DLNG", quote=q), ["other_company"])
        self.assertEqual(spoken(ticker="DUOL", quote=q), [])

    def test_sand_for_sandisk_even_though_sand_is_a_coin_symbol(self):
        q = "I bought more Sandisk this week, memory prices are going up."
        self.assertEqual(spoken(ticker="SAND", quote=q), ["other_company"])

    def test_label_quote_is_counted(self):
        self.assertEqual(spoken(ticker="BTC", quote="Crypto Tips: Bullish on BTC", is_coin=True),
                         ["quote_is_label"])
        self.assertEqual(spoken(ticker="MSFT", direction="bullish", quote="TraderTV Live: Bearish on MSFT"),
                         ["quote_is_label", "direction_vs_label"])
        self.assertEqual(spoken(ticker="RCL", quote="Everything Money: Bullish on CCL"),
                         ["quote_is_label", "ticker_vs_label"])

    def test_label_with_converted_target_is_a_label(self):
        # 12-27 label write (services.index_level.relabel): the label carries
        # the fund target and the index level; it must still count as a label
        # and its direction still be read.
        lab = "Gareth Soloway: Bullish on SPY. target $753.23 (S&P 500 at 7,500 to 7,600)"
        self.assertTrue(rtc.is_label(lab))
        self.assertEqual(spoken(ticker="SPY", direction="bearish", quote=lab),
                         ["quote_is_label", "direction_vs_label"])

    def test_606878_label_at_head_of_context(self):
        # Stored bearish; context "The Patient Investor: Bullish on SPY. <quote>".
        ctx = "The Patient Investor: Bullish on SPY. I think the market can keep going from here."
        self.assertEqual(spoken(ticker="SPY", direction="bearish", quote="I think the market can keep going from here.",
                                context=ctx), ["direction_vs_label"])
        self.assertEqual(spoken(ticker="SPY", direction="bullish", quote="I think the market can keep going from here.",
                                context=ctx), [])

    def test_spoken_context_is_not_a_label(self):
        for ctx in ("bullish on NVDA because the data center business keeps growing",
                    "Bullish on NVDA because the data center business keeps growing",
                    "I said: bullish on NVDA because it keeps growing"):
            self.assertIsNone(rtc.label_head_direction(ctx), ctx)


class TestNoFalseFlags(unittest.TestCase):
    def test_target_said_in_many_forms(self):
        for target, entry, q in (
                (1500, 700, "meta's going to $1,000 to $2,000 long term"),    # middle of a range
                (120, 100, "I think it can go up 20% from here"),             # percent
                (1000, 100, "this is a 10x from here"),                       # multiple
                (200, 100, "I see this stock doubling, a double from here"),  # word multiple
                (100000, 60000, "bitcoin to 100k this cycle"),                # unit
                (52.57, 40, "my target is 52.57"),
                (250, 200, "Nvidia is going to $250 by the summer")):
            self.assertIsNone(rtc.target_verdict(target, q, entry), q)

    def test_decimal_lost_is_a_scale_flag(self):
        self.assertEqual(rtc.target_verdict(1.95, "XRP is going to 195 easily", 0.6), "target_scale")
        self.assertEqual(rtc.target_verdict(24000, "bitcoin to 240,000", 60000), "target_scale")

    def test_spoken_forms_found_by_the_27_dec_night_read(self):
        # Rows whose stored target was right (read twice, blind) but check 5
        # flagged them: 630692, 632164, 634111, 785314, 785479, plus "2 and
        # a quarter" and the range forms of the 19:56Z open-rows write.
        for target, entry, q in (
                (100000, 57077, "by the summer of 2025 will inevitably reach sixf figure Bitcoin"),
                (0.11, 0.17, "Next target 0.10-12$ ki range me aa sakta hai"),
                (76400, 79287.73, "sequence activated w target levels around 76.4  hour close below 79.1"),
                (100, 114.92, "I think we're going to go 95 to a dollar five zone within two days."),
                (30, 17.17, "I would say probably between like $27 and probably like 33"),
                (2.25, 1.8, "this one goes to 2 and a quarter"),
                (910, 700, "somewhere 820 to under 1,000"),
                (53500, 60000, "bitcoin 59k-48k next"),
                (65150, 64000, "range 64,800-65,500 then")):
            self.assertIsNone(rtc.target_verdict(target, q, entry), q)

    def test_new_forms_do_not_hide_real_faults(self):
        # thousands shorthand only when the entry is in the thousands too
        self.assertEqual(rtc.target_verdict(76400, "target 76.4", 80.0), "target_scale")
        # a range whose middle is not the stored target still fails
        self.assertEqual(rtc.target_verdict(40, "between like $27 and probably like 33", 20), "target_missing")
        self.assertEqual(rtc.target_verdict(0.5, "Next target 0.10-12$", 0.17), "target_missing")
        self.assertEqual(rtc.target_verdict(500000, "six figure Bitcoin", 60000), "target_missing")

    def test_converted_index_target_is_checked_as_the_level(self):
        from datetime import date
        from services.index_level import ratio
        when = date(2026, 12, 10)
        r, _ = ratio("SPY", when)
        fund_target = round(7550 * r, 2)
        q = "I think the S&P gets to 7,550 by March"
        self.assertIsNone(rtc.target_verdict(fund_target, q, 680, "SPY", when))
        # without the date the old flag stays (this is what the live check did)
        self.assertEqual(rtc.target_verdict(fund_target, q, 680, "SPY", None), "target_scale")
        # a level the quote never says still fails
        self.assertEqual(rtc.target_verdict(round(8200 * r, 2), q, 680, "SPY", when), "target_missing")
        # a range of levels: the middle converts
        self.assertIsNone(rtc.target_verdict(round(7550 * r, 2), "S&P 7,500 to 7,600 this year", 680, "SPY", when))
        # through check_spoken with the call date
        self.assertEqual(spoken(ticker="SPY", target=fund_target, entry=680, quote=q, when=when), [])

    def test_no_target_or_no_text_is_not_judged(self):
        self.assertIsNone(rtc.target_verdict(None, "anything", 10))
        self.assertIsNone(rtc.target_verdict(50, "", 10))

    def test_own_company_named(self):
        q = "Micron will beat Nvidia this year, I'm buying more"
        self.assertEqual(spoken(ticker="MU", quote=q), [])
        self.assertEqual(spoken(ticker="GOOG", quote="Alphabet is cheap here"), [])   # other share class

    def test_everyday_words_and_lower_case_are_not_companies(self):
        self.assertEqual(spoken(ticker="NVDA", quote="My target for it is 200. Target hit soon."), [])
        self.assertEqual(spoken(ticker="NVDA", quote="it goes higher and duolingo was a mistake"), [])

    def test_negated_or_mixed_stance_is_not_judged(self):
        self.assertEqual(spoken(ticker="SOFI", direction="bearish", quote="I'm not bullish on SoFi anymore"), [])
        self.assertEqual(spoken(ticker="SOFI", direction="bearish",
                                quote="I'm bullish long term on SoFi but I'm bearish this quarter"), [])

    def test_target_side(self):
        self.assertEqual(rtc.direction_verdict("bullish", target=98, entry=100), None)      # within 3%
        self.assertEqual(rtc.direction_verdict("bullish", target=95, entry=100), "target_other_side")
        self.assertEqual(rtc.direction_verdict("bearish", target=110, entry=100), "target_other_side")
        self.assertEqual(rtc.direction_verdict("neutral", target=50, entry=100), None)


class TestWallStRows(unittest.TestCase):
    def ctx(self, sentiment, desc, ticker, target=None):
        pt = f" Target: ${target:,.2f}" if target else ""
        return f"Some Bank: {sentiment} — {desc} on {ticker}.{pt}"

    def test_rating_word_against_direction(self):
        c = self.ctx("Neutral", "Upgraded to Accumulate", "NOV.MX", 20)
        self.assertEqual(rtc.check_wallst({"direction": "neutral", "ticker": "NOV.MX", "target": 20, "context": c}),
                         ["direction_vs_rating"])
        c = self.ctx("Bearish", "Downgraded to Sell", "S")
        self.assertEqual(rtc.check_wallst({"direction": "bullish", "ticker": "S", "target": None, "context": c}),
                         ["direction_vs_rating"])

    def test_longest_rating_phrase_wins(self):
        self.assertEqual(rtc.rating_direction("Maintains Market Perform rating"), "neutral")
        self.assertEqual(rtc.rating_direction("Upgraded to Sector Outperform"), "bullish")
        self.assertEqual(rtc.rating_direction("Downgraded to Strong Sell"), "bearish")
        self.assertIsNone(rtc.rating_direction("Price target change"))

    def test_clean_row_and_field_mismatches(self):
        c = self.ctx("Bullish", "Upgraded to Buy", "AAPL", 250)
        self.assertEqual(rtc.check_wallst({"direction": "bullish", "ticker": "AAPL", "target": 250.0, "context": c}),
                         [])
        self.assertEqual(rtc.check_wallst({"direction": "bullish", "ticker": "AAPL.MX", "target": 250, "context": c}),
                         ["ticker_vs_context"])
        self.assertEqual(rtc.check_wallst({"direction": "bullish", "ticker": "AAPL", "target": 25, "context": c}),
                         ["target_vs_context"])

    def test_unknown_context_shape_is_not_judged(self):
        self.assertEqual(rtc.check_wallst({"direction": "bullish", "ticker": "X", "target": 5,
                                           "context": "free text from somewhere"}), [])


class TestOneMomentManyStocks(unittest.TestCase):
    def test_eleven_calls_from_one_sentence(self):
        url = "https://www.youtube.com/watch?v=0vPKKlg-nCY&t=149"
        groups = {}
        tickers = ["META", "AMZN", "NFLX", "NVDA", "V", "PG", "LLY", "MSFT", "GOOGL", "UBER", "PEP"]
        for i, t in enumerate(tickers):
            k = rtc.moment_key("youtube", url, None, 149, "q", None)
            groups.setdefault(k, {}).setdefault(t, []).append(613305 + i)
        k3 = rtc.moment_key("youtube", "https://youtu.be/zK98RMz2Rsw", None, 617, "q", None)
        groups[k3] = {"PANW": [1], "CRWD": [2], "S": [3]}
        many = rtc.many_tickers(groups)
        self.assertEqual(list(many), [("yt", "0vPKKlg-nCY", 149)])

    def test_keys(self):
        self.assertEqual(rtc.moment_key("youtube", None, "yt_abcdefghijk_NVDA", None, "Going to $300!", None),
                         ("yt", "abcdefghijk", "going to 300"))
        self.assertEqual(rtc.moment_key("twitter", None, None, None, "x", 42), ("x", "42", ""))
        self.assertIsNone(rtc.moment_key("article", "https://a", None, None, "x", None))


class FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def fetchall(self):
        return self._rows

    def fetchmany(self, n):
        out, self._rows = self._rows[:n], self._rows[n:]
        return out

    def first(self):
        return self._rows[0] if self._rows else None


class TestNightlyJob(unittest.TestCase):
    def _db(self, rows, names=NAMES):
        db = MagicMock()

        def execute(stmt, *a, **k):
            sql = str(stmt)
            if "FROM ticker_sectors" in sql:
                return FakeResult(names)
            if "FROM predictions" in sql:
                return FakeResult(rows)
            return FakeResult([])
        db.execute.side_effect = execute
        return db

    @staticmethod
    def row(pid, ticker, d, tg, entry, st, vb, quote, exact=None, ctx=None, out="pending",
            url=None, sec=None, sector="", when=None):
        return (pid, ticker, d, tg, entry, st, vb, quote, exact, ctx, out, url, None, sec, None, sector, when)

    def test_counts_groups_and_csv_rows(self):
        from jobs import replay_check as rc
        url = "https://www.youtube.com/watch?v=0vPKKlg-nCY"
        rows = [
            self.row(1, "LLY", "bullish", 1600, 1023.8, "youtube", "", "I would start with Eli Lilly.", out="hit"),
            self.row(2, "SOFI", "bearish", None, 25.5, "youtube", "", "I've been bullish on SoFi stock."),
            self.row(3, "AAPL", "neutral", 20, 100, "article", "fmp_grades", "",
                     ctx="Argus: Neutral — Upgraded to Accumulate on AAPL. Target: $20.00"),
            self.row(4, "ZZZ", "bullish", None, None, "article", "some_blog", "anything"),   # skipped
        ] + [self.row(10 + i, t, "bullish", None, 100, "youtube", "", "the list", url=url, sec=149)
             for i, t in enumerate(["META", "AMZN", "NFLX", "NVDA"])]
        flagged = []
        res = rc.check_row_text(self._db(rows), collect=flagged)
        self.assertEqual(res["rows_checked"], {"spoken": 6, "wallst": 1})
        self.assertEqual(res["groups"]["text_target"], 1)
        self.assertEqual(res["groups"]["text_direction"], 2)
        self.assertEqual(res["groups"]["text_same_moment"], 1)
        self.assertEqual(res["same_moment_rows"], 4)
        self.assertEqual(res["by_reason_scored"], {"target_missing": 1})
        self.assertEqual(res["samples"]["direction_vs_rating"], [3])
        self.assertEqual(sorted(r["id"] for r in flagged), [1, 2, 3])

    def test_sql_reads_only_shown_rows_and_skips_headline_sources(self):
        from jobs import replay_check as rc
        db = self._db([])
        rc.check_row_text(db)
        sqls = [str(c[0][0]) for c in db.execute.call_args_list]
        main = next(s for s in sqls if "FROM predictions" in s)
        self.assertIn("is_ambiguous_symbol", main)       # the site's visibility rule
        self.assertIn("alphavantage", main)              # left to check_headlines
        self.assertTrue(any("statement_timeout" in s for s in sqls))
        self.assertFalse(any(w in s.upper() for s in sqls for w in ("UPDATE ", "INSERT ", "DELETE ")))

    def test_run_alerts_on_text_groups_above_baseline(self):
        from jobs import replay_check as rc
        db = MagicMock()
        db.execute.return_value.first.return_value = (json.dumps({"text_target": 5}),)
        groups = {"text_target": 5, "text_direction": 1, "text_ticker": 0, "text_label": 0,
                  "text_wallst_target": 0, "text_same_moment": 0}
        with patch.object(rc, "check_verdicts", return_value={"mismatches": 0}), \
             patch.object(rc, "check_copies", return_value={"copies_found": 0}), \
             patch.object(rc, "check_x_instrument", return_value={}), \
             patch.object(rc, "check_headlines", return_value={"other_stock": 0, "not_named": 0}), \
             patch.object(rc, "check_row_text", return_value={"groups": groups}):
            res = rc.run(db)
        self.assertEqual(len(res["alerts"]), 1)
        self.assertIn("direction against", res["alerts"][0])

    def test_run_keeps_going_when_check_5_fails(self):
        from jobs import replay_check as rc
        db = MagicMock()
        db.execute.return_value.first.return_value = None
        with patch.object(rc, "check_verdicts", return_value={"mismatches": 0}), \
             patch.object(rc, "check_copies", return_value={"copies_found": 0}), \
             patch.object(rc, "check_x_instrument", return_value={}), \
             patch.object(rc, "check_headlines", return_value={"other_stock": 0, "not_named": 0}), \
             patch.object(rc, "check_row_text", side_effect=RuntimeError("boom")):
            res = rc.run(db)
        self.assertIn("error", res["row_text"])
        self.assertEqual(res["alerts"], [])


class TestHealthLines(unittest.TestCase):
    def _db(self, last, base=None):
        db = MagicMock()

        def execute(stmt, *a, **k):
            sql = str(stmt)
            if "replay_check_last" in sql:
                return FakeResult([(json.dumps(last),)] if last else [])
            if "replay_check_baseline" in sql:
                return FakeResult([(json.dumps(base),)] if base is not None else [])
            return FakeResult([])
        db.execute.side_effect = execute
        return db

    def test_off_and_never_ran_adds_nothing(self):
        from jobs import replay_check as rc
        with patch.dict(os.environ, {"REPLAY_CHECK_ENABLED": "off"}):
            self.assertEqual(rc.health_lines(self._db(None)), [])
        with patch.dict(os.environ, {"REPLAY_CHECK_ENABLED": "on"}):
            lines = rc.health_lines(self._db(None))
        self.assertEqual(len(lines), 1)
        self.assertFalse(lines[0][1])

    def test_lines_red_above_baseline_green_at_it(self):
        from jobs import replay_check as rc
        last = {"ran_at": "2026-12-26T04:41:00", "verdicts": {"mismatches": 0, "sample_ids": []},
                "copies": {"copies_found": 0}, "headlines": {"other_stock": 0, "not_named": 0},
                "row_text": {"groups": {"text_target": 7, "text_direction": 2, "text_same_moment": 1},
                             "samples": {"target_missing": [11, 12], "target_scale": [13],
                                         "direction_vs_words": [21, 22]},
                             "same_moment_sample": [{"ids": [613305, 613306]}]}}
        with patch.dict(os.environ, {"REPLAY_CHECK_ENABLED": "on"}):
            lines = rc.health_lines(self._db(last, {"text_target": 7}), now=datetime(2026, 12, 26, 5, 30))
        by = {n: (ok, d) for n, ok, d in lines}
        tgt = by["בדיקה לילית: יעד שלא נאמר בציטוט"]
        self.assertTrue(tgt[0])
        self.assertIn("11, 12, 13", tgt[1])
        self.assertFalse(by["בדיקה לילית: כיוון שסותר את הציטוט, התווית, הדירוג או היעד"][0])
        self.assertIn("613305", by["בדיקה לילית: רגע אחד בסרטון שנשמר על יותר מ-3 מניות (קבוצות)"][1])
        self.assertTrue(by["בדיקה לילית: ציון שלא יוצא מהמספרים השמורים בשורה"][0])

    def test_stale_result_is_red_when_on(self):
        from jobs import replay_check as rc
        last = {"ran_at": "2026-12-20T04:41:00"}
        with patch.dict(os.environ, {"REPLAY_CHECK_ENABLED": "on"}):
            lines = rc.health_lines(self._db(last), now=datetime(2026, 12, 26, 5, 30))
        self.assertEqual(lines[0][0], "בדיקה לילית של השורות")
        self.assertFalse(lines[0][1])

    def test_health_email_shows_the_lines(self):
        from jobs import health_alert as ha
        with patch("jobs.replay_check.health_lines", return_value=[("בדיקה לילית: x", False, "3")]), \
             patch.object(ha, "market_data_fresh", return_value=(True, None, 0)), \
             patch.object(ha, "_one", return_value=0):
            db = MagicMock()
            db.execute.return_value.fetchall.return_value = []
            rep = ha.build_report(db)
        self.assertIn("בדיקה לילית: x", [c["name"] for c in rep["red"]])


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "TEST_PG_URL not set")
class TestOnPostgres(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker
        self.text = text
        self.engine = create_engine(os.environ["TEST_PG_URL"])
        with self.engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS predictions, ticker_sectors, config"))
            c.execute(text("CREATE TABLE ticker_sectors (ticker text PRIMARY KEY, company_name text)"))
            c.execute(text("CREATE TABLE config (key text PRIMARY KEY, value text)"))
            c.execute(text(
                "CREATE TABLE predictions (id serial PRIMARY KEY, ticker text, direction text, target_price real, "
                "entry_price real, source_type text, verified_by text, source_verbatim_quote text, exact_quote text, "
                "context text, outcome text, source_url text, source_platform_id text, "
                "source_timestamp_seconds int, source_timestamp_method text, tweet_id bigint, sector text, "
                "prediction_category text, conviction_level text, is_reported_speech boolean, "
                "is_ambiguous_symbol boolean, is_weak_basket_call boolean, is_holding_disclosure boolean, "
                "is_no_claim boolean, is_no_gradeable_claim boolean, is_duplicate_copy boolean)"))
            for t, n in NAMES:
                c.execute(text("INSERT INTO ticker_sectors VALUES (:t, :n)"), {"t": t, "n": n})
        self.db = sessionmaker(bind=self.engine)()

    def tearDown(self):
        self.db.close()

    def add(self, **kw):
        cols = {"source_type": "youtube", "verified_by": "", "outcome": "pending",
                "source_url": "https://www.youtube.com/watch?v=abcdefghijk", "source_timestamp_seconds": 10}
        cols.update(kw)
        keys = ", ".join(cols)
        vals = ", ".join(f":{k}" for k in cols)
        with self.engine.begin() as c:
            c.execute(self.text(f"INSERT INTO predictions ({keys}) VALUES ({vals})"), cols)

    def test_shown_rows_only_and_nothing_written(self):
        from jobs import replay_check as rc
        self.add(ticker="LLY", direction="bullish", target_price=1600, entry_price=1000,
                 source_verbatim_quote="I would start with Eli Lilly.")
        self.add(ticker="LLY", direction="bullish", target_price=1600, entry_price=1000,
                 source_verbatim_quote="I would start with Eli Lilly.", is_reported_speech=True)  # hidden
        self.add(ticker="LLY", direction="bullish", target_price=1600, entry_price=1000,
                 source_verbatim_quote="I would start with Eli Lilly.", source_timestamp_seconds=None)  # hidden
        self.add(ticker="DLNG", direction="bullish", source_verbatim_quote="Duolingo is my top pick",
                 exact_quote="Someone: Bullish on DLNG")
        self.add(ticker="AAPL", direction="neutral", source_type="article", verified_by="fmp_grades",
                 context="Argus: Neutral — Upgraded to Accumulate on AAPL.")
        # A hidden Wall St copy: left out even when HIDE_DUPLICATE_COPIES is
        # not set (12-25: the first PC run counted 196k hidden copies).
        self.add(ticker="AAPL", direction="neutral", source_type="article", verified_by="fmp_grades",
                 context="Argus: Neutral — Upgraded to Accumulate on AAPL.", is_duplicate_copy=True)
        self.db.execute(self.text("SET TRANSACTION READ ONLY"))
        with patch.object(__import__("routers._prediction_filters", fromlist=["x"]),
                          "HIDE_DUPLICATE_COPIES", False):
            res = rc.check_row_text(self.db)
        self.db.rollback()
        self.assertEqual(res["rows_checked"], {"spoken": 2, "wallst": 1})
        self.assertTrue(res["copies_left_out"])
        self.assertEqual(res["by_reason"], {"target_missing": 1, "other_company": 1, "direction_vs_rating": 1})
        n = self.db.execute(self.text("SELECT COUNT(*) FROM config")).scalar()
        self.assertEqual(n, 0)


if __name__ == "__main__":
    unittest.main()
