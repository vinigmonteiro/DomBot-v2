import unittest
from unittest.mock import patch
from app import market


class FakeResponse:
    def __init__(self, status_code=200, headers=None):
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class CoinbaseRateLimit2117Tests(unittest.TestCase):
    def setUp(self):
        market._coinbase_rate_limit_until = 0.0
        market._coinbase_last_request_at = 0.0

    def tearDown(self):
        market._coinbase_rate_limit_until = 0.0
        market._coinbase_last_request_at = 0.0

    def test_429_opens_shared_cooldown_and_does_not_retry(self):
        with patch.object(market.requests, "get", return_value=FakeResponse(429, {"Retry-After": "120"})) as get:
            with self.assertRaises(market.CoinbaseRateLimited):
                market._coinbase_get("https://example.test")
            with self.assertRaisesRegex(market.CoinbaseRateLimited, "cooldown restante"):
                market._coinbase_get("https://example.test/second")
        self.assertEqual(get.call_count, 1)
        self.assertGreater(market._coinbase_rate_limit_until, 0)

    def test_retry_after_http_date_is_accepted(self):
        from email.utils import format_datetime
        from datetime import datetime, timezone, timedelta
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=90)
        response = FakeResponse(429, {"Retry-After": format_datetime(retry_at, usegmt=True)})
        with patch.object(market.requests, "get", return_value=response):
            with self.assertRaises(market.CoinbaseRateLimited):
                market._coinbase_get("https://example.test")
        self.assertGreater(market._coinbase_rate_limit_until, 0)

    def test_successful_request_uses_shared_wrapper(self):
        response = FakeResponse(200)
        with patch.object(market.requests, "get", return_value=response) as get:
            self.assertIs(market._coinbase_get("https://example.test"), response)
        get.assert_called_once()


if __name__ == "__main__":
    unittest.main()
