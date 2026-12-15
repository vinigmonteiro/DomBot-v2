import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app import market


class DualSourceTests(unittest.TestCase):
    def setUp(self):
        market._spot_market_cache = {}
        market._spot_meta_loaded_at = 0.0
        market._binance_market_cache = {}
        market._binance_info_loaded_at = 0.0
        market._last_source_status = {}

    def _frame(self, close=100.0, periods=5, interval="15m"):
        seconds = market.GRANULARITY[interval]
        now = int(datetime.now(timezone.utc).timestamp())
        last = (now // seconds) * seconds - seconds
        rows = []
        for i in range(periods):
            ts = last - (periods - i - 1) * seconds
            rows.append([ts, close, close * 1.01, close * .99, close, 1000])
        return market._to_frame(rows)

    def test_binance_symbol_metadata_requires_active_spot_pairs(self):
        payload = {"symbols": [
            {"symbol": "SOLUSDT", "status": "TRADING", "baseAsset": "SOL", "quoteAsset": "USDT", "permissions": ["SPOT"]},
            {"symbol": "HYPEUSDT", "status": "TRADING", "baseAsset": "HYPE", "quoteAsset": "USDT", "permissions": ["SPOT"]},
            {"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT", "permissions": ["SPOT"]},
        ]}
        response = type("Response", (), {"raise_for_status": lambda self: None, "json": lambda self: payload})()
        with patch.object(market.requests, "get", return_value=response):
            self.assertEqual(market.binance_market_map(force_refresh=True), {
                "SOL": "SOLUSDT", "HYPE": "HYPEUSDT", "BTC": "BTCUSDT"})

    def test_missing_or_inactive_binance_pair_fails_closed(self):
        payload = {"symbols": [
            {"symbol": "SOLUSDT", "status": "TRADING", "baseAsset": "SOL", "quoteAsset": "USDT", "permissions": ["SPOT"]},
            {"symbol": "HYPEUSDT", "status": "BREAK", "baseAsset": "HYPE", "quoteAsset": "USDT", "permissions": ["SPOT"]},
            {"symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC", "quoteAsset": "USDT", "permissions": ["SPOT"]},
        ]}
        response = type("Response", (), {"raise_for_status": lambda self: None, "json": lambda self: payload})()
        with patch.object(market.requests, "get", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "HYPEUSDT ausente ou não está em negociação"):
                market.binance_market_map(force_refresh=True)

    def test_cross_source_accepts_aligned_prices(self):
        a, b = self._frame(100), self._frame(100.2)
        result = market._validate_cross_source(a, b, "SOL", "15m")
        self.assertEqual(result["common_candles"], 5)
        self.assertLess(result["max_divergence_pct"], 1.0)

    def test_cross_source_rejects_material_divergence(self):
        a, b = self._frame(102), self._frame(100)
        with self.assertRaisesRegex(RuntimeError, "Divergência entre Hyperliquid e Binance"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_divergence_error_identifies_worst_and_latest_candles(self):
        a = self._frame(105)
        b = self._frame(100)
        with self.assertRaisesRegex(RuntimeError, "máxima .* último candle"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_any_source_failure_blocks_asset(self):
        with patch.object(market, "_hyperliquid_candles", side_effect=RuntimeError("HL indisponível")), \
             patch.object(market, "_binance_candles", return_value=(self._frame(), "SOLUSDT")):
            with self.assertRaisesRegex(RuntimeError, "HL indisponível"):
                market.candles("SOL", "15m", 5)
        self.assertEqual(market.source_health()["SOL_15m"]["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
