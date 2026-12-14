"""Rate-limit key for requests from the new site's server (rate_limit.site_bucket)."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from starlette.requests import Request  # noqa: E402

import rate_limit as rl  # noqa: E402


def make_request(path="/api/forecaster/624", headers=None, client=("10.0.0.1", 1234)):
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    scope = {"type": "http", "method": "GET", "path": path, "query_string": b"", "headers": raw, "client": client}
    return Request(scope)


KEY = "test-site-key-123"


class SiteKeyTests(unittest.TestCase):
    def test_off_when_no_key_configured(self):
        with mock.patch.dict(os.environ, {"SITE_SERVER_KEY": ""}):
            req = make_request(headers={"X-Eidolum-Site-Key": KEY, "X-Forwarded-For": "1.2.3.4"})
            self.assertEqual(rl.client_ip_key(req), "1.2.3.4")

    def test_wrong_key_is_an_ordinary_visitor(self):
        with mock.patch.dict(os.environ, {"SITE_SERVER_KEY": KEY}):
            req = make_request(
                headers={"X-Eidolum-Site-Key": "nope", "X-Eidolum-Visitor-Ip": "9.9.9.9", "X-Forwarded-For": "1.2.3.4"}
            )
            self.assertEqual(rl.client_ip_key(req), "1.2.3.4")

    def test_visitor_ip_header_ignored_without_key(self):
        with mock.patch.dict(os.environ, {"SITE_SERVER_KEY": KEY}):
            req = make_request(headers={"X-Eidolum-Visitor-Ip": "9.9.9.9", "X-Forwarded-For": "1.2.3.4"})
            self.assertEqual(rl.client_ip_key(req), "1.2.3.4")

    def test_valid_key_uses_visitor_ip(self):
        with mock.patch.dict(os.environ, {"SITE_SERVER_KEY": KEY}):
            req = make_request(
                headers={"X-Eidolum-Site-Key": KEY, "X-Eidolum-Visitor-Ip": "9.9.9.9", "X-Forwarded-For": "76.76.21.1"}
            )
            self.assertEqual(rl.client_ip_key(req), "9.9.9.9")

    def test_bad_visitor_ip_falls_back_to_render_bucket(self):
        with mock.patch.dict(os.environ, {"SITE_SERVER_KEY": KEY}):
            req = make_request(headers={"X-Eidolum-Site-Key": KEY, "X-Eidolum-Visitor-Ip": "not-an-ip"})
            self.assertTrue(rl.client_ip_key(req).startswith("site-render:"))

    def test_renders_without_visitor_spread_over_a_fixed_number_of_buckets(self):
        with mock.patch.dict(os.environ, {"SITE_SERVER_KEY": KEY, "SITE_RENDER_BUCKETS": "5"}):
            keys = {
                rl.client_ip_key(make_request(path=f"/api/forecaster/{i}", headers={"X-Eidolum-Site-Key": KEY}))
                for i in range(200)
            }
            self.assertLessEqual(len(keys), 5)
            self.assertGreater(len(keys), 1)
            same = {
                rl.client_ip_key(make_request(path="/api/forecaster/7", headers={"X-Eidolum-Site-Key": KEY}))
                for _ in range(3)
            }
            self.assertEqual(len(same), 1)

    def test_bucket_count_is_clamped(self):
        with mock.patch.dict(os.environ, {"SITE_RENDER_BUCKETS": "100000"}):
            self.assertEqual(rl._render_buckets(), 100)
        with mock.patch.dict(os.environ, {"SITE_RENDER_BUCKETS": "abc"}):
            self.assertEqual(rl._render_buckets(), 20)


if __name__ == "__main__":
    unittest.main()
