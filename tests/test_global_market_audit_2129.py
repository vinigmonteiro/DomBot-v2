import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app import global_market


class GlobalMarketAudit2129Tests(unittest.TestCase):
    def test_coingecko_parser_maps_expected_assets(self):
        payload = [
            {"id": "solana", "current_price": 100, "total_volume": 2000, "market_cap": 3000,
             "price_change_percentage_24h": 1.2, "price_change_percentage_7d_in_currency": 3.4,
             "last_updated": "2026-12-18T12:00:00Z"},
            {"id": "hyperliquid", "current_price": 60, "total_volume": 1000, "market_cap": 5000,
             "price_change_percentage_24h": -1.0, "last_updated": "2026-12-18T12:00:00Z"},
            {"id": "bitcoin", "current_price": 45000, "total_volume": 100000, "market_cap": 900000,
             "price_change_percentage_24h": 0.5, "last_updated": "2026-12-18T12:00:00Z"},
        ]
        parsed = global_market._parse_cg(payload)
        self.assertEqual(set(parsed), {"SOL", "HYPE", "BTC"})
        self.assertEqual(parsed["HYPE"]["price"], 60)
        self.assertEqual(parsed["BTC"]["volume_24h_usd"], 100000)

    def test_cmc_parser_accepts_v3_list_response(self):
        payload = {"data": [
            {"id": 5426, "symbol": "SOL", "quote": [{"symbol": "USD", "price": 100,
             "volume_24h": 2000, "market_cap": 3000, "percent_change_24h": 1.2,
             "percent_change_7d": 3.4, "last_updated": "2026-12-18T12:00:00Z"}]},
            {"id": 32196, "symbol": "HYPE", "quote": [{"symbol": "USD", "price": 60,
             "volume_24h": 1000, "volume_24h_reported": 1100, "cex_volume_24h": 700,
             "dex_volume_24h": 300, "market_cap": 5000, "last_updated": "2026-12-18T12:00:00Z"}]},
            {"id": 1, "symbol": "BTC", "quote": [{"symbol": "USD", "price": 45000,
             "volume_24h": 100000, "market_cap": 900000, "last_updated": "2026-12-18T12:00:00Z"}]},
        ], "status": {"error_code": 0}}
        parsed = global_market._parse_cmc(payload)
        self.assertEqual(set(parsed), {"SOL", "HYPE", "BTC"})
        self.assertEqual(parsed["HYPE"]["volume_24h_reported_usd"], 1100)
        self.assertEqual(parsed["BTC"]["price"], 45000)

    def test_cmc_parser_accepts_legacy_dict_response(self):
        payload = {"data": {"1": {"id": 1, "quote": {"USD": {
            "price": 45000, "volume_24h": 100000, "market_cap": 900000,
            "last_updated": "2026-12-18T12:00:00Z"}}}}}
        parsed = global_market._parse_cmc(payload)
        self.assertEqual(parsed["BTC"]["price"], 45000)

    def test_symmetric_divergence(self):
        self.assertAlmostEqual(global_market._divergence_pct(100, 110), global_market._divergence_pct(110, 100))

    def test_snapshot_keeps_volume_difference_informational(self):
        fresh = datetime.now(timezone.utc).isoformat()
        cg = {asset: {"price": 100, "volume_24h_usd": 1000, "market_cap_usd": 5000,
                      "change_24h_pct": 1, "change_7d_pct": 2, "last_updated": fresh}
              for asset in global_market.ASSETS}
        cmc = {asset: {"price": 100.2, "volume_24h_usd": 5000, "market_cap_usd": 5100,
                       "change_24h_pct": 1, "change_7d_pct": 2, "last_updated": fresh}
               for asset in global_market.ASSETS}
        with patch.object(global_market, "_fetch_coingecko", return_value=cg), \
             patch.object(global_market, "_fetch_cmc", return_value=cmc), \
             patch.object(global_market, "_local_reference_prices", return_value={}):
            snapshot = global_market._build_snapshot()
        self.assertEqual(snapshot["status"], "OK")
        self.assertEqual(snapshot["assets"]["SOL"]["price_status"], "AGREEMENT")
        self.assertEqual(snapshot["assets"]["SOL"]["volume_status"], "INFORMATIONAL_ONLY")
        self.assertGreater(snapshot["assets"]["SOL"]["volume_divergence_pct"], 100)

    def test_fetch_cmc_uses_documented_keyless_public_endpoint_without_secret(self):
        class Response:
            def raise_for_status(self):
                return None
            def json(self):
                return {"data": []}
        with patch.dict("os.environ", {"CMC_API_KEY": ""}, clear=False), \
             patch.object(global_market.requests, "get", return_value=Response()) as request:
            global_market._fetch_cmc()
        self.assertEqual(request.call_args.args[0], global_market.CMC_PUBLIC_URL)


if __name__ == "__main__":
    unittest.main()
