"""Follow an expert by email (2026-12).

Pins:
  - confirm / unsubscribe links are signed, purpose-bound, and confirm links expire
  - one email per address per run, only when something happened, capped per day
  - a second run within 20 hours sends nothing (claim in the config table)
  - FOLLOW_EMAILS=off sends nothing
  - copy reports what was said and how it turned out, never advice, and always
    carries an unsubscribe link + one-click header
"""
import os
import re
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from jobs import follow_digest as fd
from services import follow_tokens as ft

NOW = datetime(2026, 12, 15, 13, 15)


def _call(ticker="NVDA", direction="bullish", outcome=None, ret=None, spx=None, target=None):
    return {"forecaster_id": 7, "ticker": ticker, "direction": direction, "target_price": target,
            "prediction_date": date(2026, 12, 14), "outcome": outcome,
            "actual_return": ret, "sp500_return": spx}


class TestTokens(unittest.TestCase):
    def test_confirm_round_trip_and_expiry(self):
        t = ft.make_confirm_token("a@b.com", 7, now=1_000_000)
        self.assertEqual(ft.read_confirm_token(t, now=1_000_100), ("a@b.com", 7))
        self.assertIsNone(ft.read_confirm_token(t, now=1_000_000 + ft.CONFIRM_TTL_SECONDS + 1))

    def test_tampered_token_rejected(self):
        t = ft.make_confirm_token("a@b.com", 7)
        body, sig = t.split(".")
        forged = ft._b64(b'["follow-confirm","victim@x.com",7,9999999999]') + "." + sig
        self.assertIsNone(ft.read_confirm_token(forged))
        # Change the last signature character to a different hex digit (the old
        # "00" suffix matched a real signature ending in "00" 1 time in 256).
        flipped = t[:-1] + ("1" if t[-1] == "0" else "0")
        self.assertIsNone(ft.read_confirm_token(flipped))
        self.assertIsNone(ft.read_confirm_token("garbage"))

    def test_purpose_bound(self):
        u = ft.make_unsubscribe_token("a@b.com")
        c = ft.make_confirm_token("a@b.com", 7)
        self.assertEqual(ft.read_unsubscribe_token(u), "a@b.com")
        self.assertIsNone(ft.read_unsubscribe_token(c))
        self.assertIsNone(ft.read_confirm_token(u))

    def test_clean_email(self):
        self.assertEqual(ft.clean_email("  Bob@Example.COM "), "bob@example.com")
        for bad in ("", None, "nope", "a@b", "a b@c.com", "a|b@c.com"):
            self.assertIsNone(ft.clean_email(bad))


class TestPlan(unittest.TestCase):
    def test_only_people_with_news_get_an_email(self):
        followers = {"a@x.com": {7: "Jim", 8: "Ann"}, "b@x.com": {9: "Quiet"}}
        events = {7: {"new": [_call()], "checked": []}, 8: {"new": [], "checked": [_call(outcome="hit")]}}
        plan = fd.plan_emails(followers, events)
        self.assertEqual([e for e, _ in plan], ["a@x.com"])
        self.assertEqual([x["name"] for x in plan[0][1]], ["Ann", "Jim"])


class TestEmail(unittest.TestCase):
    def setUp(self):
        self.experts = [{"id": 7, "name": "Jim <Cramer>",
                         "new": [_call("NVDA", "bullish", target=150)],
                         "checked": [_call("AAPL", "bearish", "miss", -12.4, 3.1),  # gain frame: a wrong "down" call is negative
                                     _call("TSLA", "bullish", "hit", 20.0, None)]}]
        self.msg = fd.build_email("a@x.com", self.experts)

    def test_content(self):
        h = self.msg["html"]
        self.assertIn("Jim &lt;Cramer&gt;", h)          # escaped
        self.assertIn("On Dec 14, 2026, expected NVDA to go up (target $150).", h)
        self.assertIn("✗ Wrong", h)
        self.assertIn("It went +12% (S&amp;P 500 +3%)", h)
        self.assertIn("✓ Right", h)
        self.assertIn("/forecaster/7", h)
        self.assertEqual(self.msg["subject"], "Jim <Cramer>: 1 new call, 2 checked")

    def test_unsubscribe_everywhere(self):
        self.assertIn("Unsubscribe", self.msg["html"])
        tok = re.search(r"unsubscribe=([\w\-.]+)", self.msg["html"]).group(1)
        self.assertEqual(ft.read_unsubscribe_token(tok), "a@x.com")
        self.assertIn("/api/follow-email/unsubscribe?token=", self.msg["one_click_url"])
        self.assertIn("Unsubscribe:", self.msg["text"])

    def test_not_advice(self):
        both = (self.msg["html"] + self.msg["text"]).lower()
        self.assertIn("not investment advice", both)
        for banned in ("you should", "buy now", "sell now", "we recommend", "consider buying",
                       "strong buy", "don't miss"):
            self.assertNotIn(banned, both)

    def test_many_items_are_trimmed(self):
        e = [{"id": 1, "name": "X", "new": [_call(f"T{i}") for i in range(12)], "checked": []}]
        h = fd.build_email("a@x.com", e)["html"]
        self.assertIn("+4 more on the page", h)

    def test_subject_many_experts(self):
        e = [{"id": 1, "name": "A", "new": [_call()], "checked": []},
             {"id": 2, "name": "B", "new": [], "checked": [_call(outcome="near")]}]
        self.assertEqual(fd.subject_for(e), "Forecasters you follow: 1 new call, 1 checked")

    def test_down_call_says_what_the_stock_did(self):
        # actual_return is the call's gain: a right "down" call whose stock
        # fell 12% is stored as +12. The email must say the stock went -12%.
        c = {"ticker": "NVDA", "direction": "bearish", "prediction_date": date(2026, 12, 1),
             "outcome": "hit", "actual_return": 12.0, "sp500_return": 3.0}
        mark, s = fd.checked_line("X", c)
        self.assertEqual(mark, "✓ Right")
        self.assertEqual(s, "On Dec 1, 2026, expected NVDA to go down. It went -12% (S&P 500 +3%).")
        up = dict(c, direction="bullish")
        self.assertIn("It went +12%", fd.checked_line("X", up)[1])


def _db_with_state(value):
    db = MagicMock()
    db.execute.return_value.first.return_value = (value,) if value else None
    db.execute.return_value.rowcount = 1
    return db


class TestClaim(unittest.TestCase):
    def test_first_run_takes_last_24h(self):
        self.assertEqual(fd.claim_window(_db_with_state(None), NOW), (NOW - timedelta(hours=24), NOW))

    def test_second_run_same_day_skipped(self):
        last = (NOW - timedelta(hours=3)).isoformat()
        self.assertIsNone(fd.claim_window(_db_with_state(last), NOW))

    def test_window_starts_at_last_run_but_caps_at_48h(self):
        last = NOW - timedelta(hours=23, minutes=55)
        self.assertEqual(fd.claim_window(_db_with_state(last.isoformat()), NOW)[0], last)
        old = NOW - timedelta(days=6)
        self.assertEqual(fd.claim_window(_db_with_state(old.isoformat()), NOW)[0], NOW - timedelta(hours=48))

    def test_lost_race_sends_nothing(self):
        db = _db_with_state(None)
        db.execute.return_value.rowcount = 0
        self.assertIsNone(fd.claim_window(db, NOW))


class TestRun(unittest.TestCase):
    def _run(self, n_followers=3, cap="80", mode="on"):
        followers = {f"u{i}@x.com": {7: "Jim"} for i in range(n_followers)}
        events = {7: {"new": [_call()], "checked": []}}
        sent = []
        env = {"FOLLOW_EMAILS": mode, "FOLLOW_DIGEST_DAILY_CAP": cap}
        with patch.dict(os.environ, env), \
             patch.object(fd, "claim_window", return_value=(NOW - timedelta(hours=24), NOW)), \
             patch.object(fd, "load_followers", return_value=followers), \
             patch.object(fd, "load_events", return_value=events):
            out = fd.run_follow_digest(MagicMock(), now=NOW, sender=lambda to, m: sent.append(to))
        return out, sent

    def test_one_email_per_follower(self):
        out, sent = self._run()
        self.assertEqual(out["sent"], 3)
        self.assertEqual(len(set(sent)), 3)

    def test_daily_cap(self):
        out, sent = self._run(n_followers=5, cap="2")
        self.assertEqual(len(sent), 2)
        self.assertEqual(out["over_cap"], 3)

    def test_off_switch(self):
        out, sent = self._run(mode="off")
        self.assertEqual(out["status"], "off")
        self.assertEqual(sent, [])


class TestConfirmEmail(unittest.TestCase):
    def test_confirm_email_has_link_and_no_advice(self):
        from routers import follow_email as fe
        f = MagicMock(id=7)
        f.name = "Jim"
        msg = fe._confirm_email("a@x.com", f)
        tok = re.search(r"confirm=([\w\-.]+)", msg["html"]).group(1)
        self.assertEqual(ft.read_confirm_token(tok), ("a@x.com", 7))
        self.assertIn("Ignore this email", msg["html"])
        self.assertIn("not investment advice", msg["html"].lower())


if __name__ == "__main__":
    unittest.main()
