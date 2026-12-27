"""Older calls need a free account; site-wide brake on deep reads (all off by default)."""
import datetime as dt
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import account_depth as ad  # noqa: E402
from utils.list_depth import clip_to_depth  # noqa: E402

OFF = {k: "" for k in ("PUBLIC_ANON_PROFILE_ROWS", "ACCOUNT_DAILY_CALLS", "ACCOUNT_NEW_DAILY_CALLS",
                       "ACCOUNT_DEPTH_MODE", "GLOBAL_DEEP_PER_HOUR", "GLOBAL_DEEP_MODE",
                       "ACCOUNT_GRANDFATHER_BEFORE", "SITE_SERVER_KEY", "SIGNUP_PER_ADDRESS_DAY",
                       "PUBLIC_PROFILE_MAX_ROWS")}


class User:
    def __init__(self, uid=7, provider="google", banned=0, created=None):
        self.id, self.auth_provider, self.is_banned = uid, provider, banned
        self.created_at = created or dt.datetime(2026, 1, 1)


class Db:
    def __init__(self, user):
        self.user = user

    def query(self, _model):
        return self

    def filter(self, *_a):
        return self

    def first(self):
        return self.user


class Req:
    def __init__(self, headers=None):
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.url = type("U", (), {"path": "/api/forecaster/1"})()


def bearer(uid=7):
    from auth import create_token
    return {"Authorization": f"Bearer {create_token(uid, 'u')}"}


class Base(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, OFF)
        self.env.start()
        ad.brake = ad.DeepBrake()
        ad.accounts = ad.CallsMeter(0, 10**9)   # no database loader in tests
        ad.signups = ad.SignupCap()

    def tearDown(self):
        self.env.stop()


class TestOff(Base):
    def test_everything_off_is_the_old_cap(self):
        for offset, limit, cap in ((0, 25, 0), (100, 25, 0), (975, 25, 1000), (1000, 25, 1000), (990, 50, 1000)):
            for req in (Req(), Req(bearer())):
                d = ad.decide(req, Db(User()), offset, limit, cap)
                self.assertEqual((d.rows, d.blocked, d.refuse), (clip_to_depth(offset, limit, cap), False, False))

    def test_mark_depth_adds_nothing_when_off(self):
        from routers.forecasters import _mark_depth
        d = ad.decide(Req(), Db(None), 100, 25, 0)
        result = {"predictions": [1, 2], "total_predictions": 9}
        self.assertEqual(_mark_depth(dict(result), d, 5, 25), result)


class TestAnonDepth(Base):
    def setUp(self):
        super().setUp()
        os.environ["PUBLIC_ANON_PROFILE_ROWS"] = "100"

    def test_pages_one_to_four_full_page_five_needs_account(self):
        rows = [ad.decide(Req(), Db(None), (p - 1) * 25, 25, 1000) for p in range(1, 6)]
        self.assertEqual([r.rows for r in rows], [25, 25, 25, 25, 0])
        self.assertEqual([r.blocked for r in rows], [False] * 4 + [True])

    def test_page_five_marked_with_older_count(self):
        from routers.forecasters import _mark_depth
        os.environ["PUBLIC_PROFILE_MAX_ROWS"] = "1000"
        d = ad.decide(Req(), Db(None), 100, 25, 1000)
        out = _mark_depth({"predictions": [], "prediction_counts": {"all": 8054}}, d, 5, 25)
        self.assertEqual((out["more_requires_account"], out["older_calls"]), (True, 900))
        out = _mark_depth({"predictions": [], "prediction_counts": {"all": 340}}, d, 5, 25)
        self.assertEqual(out["older_calls"], 240)

    def test_google_account_reads_on(self):
        d = ad.decide(Req(bearer()), Db(User()), 100, 25, 1000)
        self.assertEqual((d.rows, d.blocked), (25, False))

    def test_password_account(self):
        new = User(provider="email", created=dt.datetime(2027, 1, 5))
        old = User(provider="email", created=dt.datetime(2026, 6, 1))
        self.assertEqual(ad.decide(Req(bearer()), Db(new), 100, 25, 1000).rows, 0)
        self.assertEqual(ad.decide(Req(bearer()), Db(old), 100, 25, 1000).rows, 25)  # existing users
        os.environ["ACCOUNT_GRANDFATHER_BEFORE"] = "off"
        self.assertEqual(ad.decide(Req(bearer()), Db(old), 100, 25, 1000).rows, 0)

    def test_bad_tokens_are_no_account(self):
        for req, user in ((Req({"Authorization": "Bearer forged.token.x"}), User()),
                          (Req(bearer()), User(banned=1)),
                          (Req(bearer()), None)):
            self.assertEqual(ad.decide(req, Db(user), 100, 25, 1000).rows, 0)
        import jwt
        from auth import JWT_ALGORITHM, JWT_SECRET
        expired = jwt.encode({"user_id": 7, "exp": dt.datetime(2020, 1, 1)}, JWT_SECRET, algorithm=JWT_ALGORITHM)
        self.assertEqual(ad.decide(Req({"Authorization": f"Bearer {expired}"}), Db(User()), 100, 25, 1000).rows, 0)

    def test_offset_form_is_clipped_at_100(self):
        d = ad.decide(Req(), Db(None), 90, 50, 0)
        self.assertEqual((d.rows, d.blocked), (10, True))

    def test_profile_cap_below_anon_keeps_old_answer(self):
        d = ad.decide(Req(), Db(None), 100, 25, 100)
        self.assertEqual((d.rows, d.blocked), (0, False))

    def test_plugin_key_is_not_clipped(self):
        os.environ["SITE_SERVER_KEY"] = "k-test"
        d = ad.decide(Req({"x-eidolum-site-key": "k-test"}), Db(None), 200, 100, 1000)
        self.assertEqual((d.rows, d.blocked), (100, False))


class TestAllowance(Base):
    def setUp(self):
        super().setUp()
        os.environ.update({"PUBLIC_ANON_PROFILE_ROWS": "100", "ACCOUNT_DAILY_CALLS": "60",
                           "ACCOUNT_NEW_DAILY_CALLS": "30"})

    def _read(self, user, page):
        d = ad.decide(Req(bearer(user.id)), Db(user), (page - 1) * 25, 25, 1000)
        if not d.refuse:
            ad.after_fetch(d, (page - 1) * 25, d.rows)
        return d

    def test_watch_counts_never_refuses(self):
        u = User()
        self.assertFalse(any(self._read(u, p).refuse for p in range(1, 10)))
        self.assertEqual(ad.accounts.today("u:7"), 125)  # pages 5-9 only

    def test_enforce_refuses_deep_pages_only(self):
        os.environ["ACCOUNT_DEPTH_MODE"] = "enforce"
        u = User()
        out = [self._read(u, p).refuse for p in range(5, 9)]
        self.assertEqual(out, [False, False, False, True])   # 75 >= 60 after three pages
        self.assertFalse(self._read(u, 1).refuse)

    def test_new_account_smaller_allowance(self):
        os.environ["ACCOUNT_DEPTH_MODE"] = "enforce"
        u = User(uid=8, created=dt.datetime.utcnow() - dt.timedelta(days=2))
        self.assertEqual([self._read(u, p).refuse for p in (5, 6, 7)], [False, False, True])

    def test_count_survives_restart(self):
        from middleware.calls_meter import CallsMeter, hash_key
        day = 86400 * 20
        clock = lambda: day + 3600  # noqa: E731
        ad.accounts = CallsMeter(0, 10**9, clock=clock,
                                 loader=lambda: [{"day": day, "proc": 1, "top": {hash_key("u:7"): 55}}])
        os.environ["ACCOUNT_DEPTH_MODE"] = "enforce"
        self.assertFalse(self._read(User(), 5).refuse)   # 55 < 60
        self.assertTrue(self._read(User(), 6).refuse)    # 80 >= 60


class TestBrake(Base):
    def setUp(self):
        super().setUp()
        os.environ["GLOBAL_DEEP_PER_HOUR"] = "3"

    def test_watch_never_refuses(self):
        rows = [ad.decide(Req(), Db(None), 25, 25, 0).rows for _ in range(6)]
        self.assertEqual(rows, [25] * 6)
        self.assertTrue(ad.status()["brake"]["bar_passed"])
        self.assertFalse(ad.status()["brake"]["brake_on"])

    def test_enforce_clips_anonymous_to_first_page(self):
        os.environ["GLOBAL_DEEP_MODE"] = "enforce"
        out = [ad.decide(Req(), Db(None), 25, 25, 0) for _ in range(5)]
        self.assertEqual([d.rows for d in out], [25, 25, 25, 0, 0])
        self.assertTrue(out[-1].blocked)
        self.assertEqual(ad.decide(Req(), Db(None), 0, 25, 0).rows, 25)          # first page still fine
        self.assertEqual(ad.decide(Req(bearer()), Db(User()), 25, 25, 0).rows, 25)  # accounts untouched

    def test_next_hour_back_to_normal(self):
        os.environ["GLOBAL_DEEP_MODE"] = "enforce"
        t = [7200.0]
        ad.brake = ad.DeepBrake(clock=lambda: t[0])
        for _ in range(5):
            ad.decide(Req(), Db(None), 25, 25, 0)
        self.assertEqual(ad.decide(Req(), Db(None), 25, 25, 0).rows, 0)
        t[0] += 3600
        self.assertEqual(ad.decide(Req(), Db(None), 25, 25, 0).rows, 25)


class TestSignupCap(Base):
    def test_off_by_default_then_three_a_day(self):
        r = Req({"x-forwarded-for": "203.0.113.9"})
        for _ in range(5):
            ad.signup_made(r)
        self.assertTrue(ad.signup_allowed(r))
        os.environ["SIGNUP_PER_ADDRESS_DAY"] = "3"
        for _ in range(3):
            self.assertTrue(ad.signup_allowed(r))
            ad.signup_made(r)
        self.assertFalse(ad.signup_allowed(r))
        self.assertTrue(ad.signup_allowed(Req({"x-forwarded-for": "203.0.113.10"})))


class TestEveryExpertListUsesTheHelper(unittest.TestCase):
    """Guard: the expert-list routes go through account_depth.decide."""

    def test_routes(self):
        base = os.path.join(os.path.dirname(__file__), "..", "routers")
        fc = open(os.path.join(base, "forecasters.py")).read()
        an = open(os.path.join(base, "analysts.py")).read()
        self.assertIn("account_depth.decide(", fc)
        self.assertEqual(fc.count("_get_preds(forecaster_id, page, limit, filter, sector, db, depth)"), 2)
        self.assertEqual(fc.count("return _mark_depth(result, depth, page, limit)"), 2)
        self.assertIn("account_depth.decide(request, db, offset, limit, cap)", an)


if __name__ == "__main__":
    unittest.main()
