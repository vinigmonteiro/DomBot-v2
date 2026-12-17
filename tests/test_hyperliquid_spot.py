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
        frame = market._to_frame([[start, "100", "105", "99", "103", "250"]])
        frame = market._closed_and_fresh(frame, "15m")
        with patch.object(market, "MIN_COMMON_CANDLES", 1), \
             patch.object(market, "_hyperliquid_candles", return_value=(frame, "@156")), \
             patch.object(market, "_binance_candles", return_value=(frame.copy(), "SOLUSDT")), \
             patch.object(market, "_coinbase_candles", return_value=(frame.copy(), "SOL-USD")):
            result = market.candles("SOL", interval="15m", limit=1)
        self.assertAlmostEqual(float(result.iloc[-1].close), 103.0)
        self.assertAlmostEqual(float(result.iloc[-1].volume), 100.0)
        status = market.source_health()["SOL_15m"]
        self.assertEqual(status["status"], "OK")
        self.assertEqual(status["hyperliquid_pair"], "@156")
        self.assertEqual(status["binance_pair"], "SOLUSDT")
        self.assertEqual(status["coinbase_pair"], "SOL-USD")

    def test_asset_whitelist_and_supported_timeframes(self):
        with self.assertRaisesRegex(ValueError, "Ativo não suportado"):
            market.candles("ETH")
        self.assertIn("15m", market.GRANULARITY)
        self.assertIn("1h", market.GRANULARITY)
        self.assertIn("4h", market.GRANULARITY)


if __name__ == "__main__":
    unittest.main()
