import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app import market


class HyperliquidSpotMarketTests(unittest.TestCase):
    def setUp(self):
        market._spot_market_cache = {}
        market._spot_meta_loaded_at = 0.0

    def test_resolves_spot_pairs_dynamically_from_metadata(self):
        metadata = {
            "tokens": [
                {"index": 0, "name": "USDC"},
                {"index": 150, "name": "HYPE"},
                {"index": 197, "name": "UBTC"},
                {"index": 343, "name": "USOL"},
            ],
            "universe": [
                {"name": "@107", "tokens": [150, 0]},
                {"name": "@142", "tokens": [197, 0]},
                {"name": "@156", "tokens": [343, 0]},
            ],
        }
        with patch.object(market, "_post_info", return_value=metadata) as request:
            result = market.spot_market_map(force_refresh=True)
        self.assertEqual(result, {"SOL": "@156", "HYPE": "@107", "BTC": "@142"})
        request.assert_called_once_with({"type": "spotMeta"})

    def test_missing_spot_pair_fails_closed(self):
        metadata = {
            "tokens": [{"index": 0, "name": "USDC"}, {"index": 150, "name": "HYPE"}],
            "universe": [{"name": "@107", "tokens": [150, 0]}],
        }
        with patch.object(market, "_post_info", return_value=metadata):
            with self.assertRaisesRegex(RuntimeError, "Par spot SOL/USDC não encontrado"):
                market.spot_market_map(force_refresh=True)

    def test_candles_uses_resolved_spot_pair_and_normalizes_ohlcv(self):
        now = int(datetime.now(timezone.utc).timestamp())
        start = (now // 900) * 900 - 900
        candle = {"t": start * 1000, "T": (start + 899) * 1000,
                  "o": "100", "h": "105", "l": "99", "c": "103",
                  "v": "250", "n": 12, "s": "@156", "i": "15m"}
        with patch.object(market, "_load_spot_markets", return_value={"SOL": "@156", "HYPE": "@107", "BTC": "@142"}), \
             patch.object(market, "_post_info", return_value=[candle]) as request:
            frame = market.candles("SOL", interval="15m", limit=1)
        payload = request.call_args.args[0]
        self.assertEqual(payload["req"]["coin"], "@156")
        self.assertEqual(payload["req"]["interval"], "15m")
        self.assertAlmostEqual(float(frame.iloc[-1].close), 103.0)
        self.assertAlmostEqual(float(frame.iloc[-1].volume), 250.0)

    def test_asset_whitelist_and_supported_timeframes(self):
        with self.assertRaisesRegex(ValueError, "Ativo não suportado"):
            market.candles("ETH")
        self.assertIn("15m", market.GRANULARITY)
        self.assertIn("1h", market.GRANULARITY)
        self.assertIn("4h", market.GRANULARITY)


if __name__ == "__main__":
    unittest.main()
