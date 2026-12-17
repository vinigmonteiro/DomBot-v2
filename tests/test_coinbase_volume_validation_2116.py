import unittest
from unittest.mock import patch
import pandas as pd
from app import market


class ThreeVenueVolumeValidation2121Tests(unittest.TestCase):
    def setUp(self):
        market._coinbase_volume_cache.clear()
        market._binance_volume_cache.clear()
        self.times = pd.date_range("2026-12-01", periods=40, freq="1min", tz="UTC")
        self.primary = pd.DataFrame({"time": self.times, "volume": [100.0] * 39 + [200.0]})

    def tearDown(self):
        market._coinbase_volume_cache.clear()
        market._binance_volume_cache.clear()

    def test_scaled_three_venue_volumes_compare_by_relative_ratio(self):
        coinbase = pd.DataFrame({"time": self.times, "volume": [1000.0] * 39 + [2000.0]})
        binance = pd.DataFrame({"time": self.times, "volume": [500.0] * 39 + [1000.0]})
        with patch.object(market, "_coinbase_candles", return_value=(coinbase, "SOL-USD")), \
             patch.object(market, "_binance_candles", return_value=(binance, "SOLUSDT")):
            result = market.volume_validation("SOL", "1m", self.primary)
        self.assertEqual(result["status"], "AGREEMENT")
        for venue in ("hyperliquid", "binance", "coinbase"):
            self.assertAlmostEqual(result[venue]["ratio"], 2.0)
        self.assertAlmostEqual(result["hyperliquid_vs_binance_delta_pct"], 0.0)
        self.assertEqual(result["interpretation"], "diagnostic_only_no_score_or_entry_change")

    def test_divergence_is_diagnostic_only(self):
        coinbase = pd.DataFrame({"time": self.times, "volume": [1000.0] * 40})
        binance = pd.DataFrame({"time": self.times, "volume": [100.0] * 39 + [200.0]})
        with patch.object(market, "_coinbase_candles", return_value=(coinbase, "SOL-USD")), \
             patch.object(market, "_binance_candles", return_value=(binance, "SOLUSDT")):
            result = market.volume_validation("SOL", "1m", self.primary)
        self.assertEqual(result["status"], "DIVERGENCE")
        self.assertGreater(result["hyperliquid_vs_coinbase_delta_pct"], 50)

    def test_one_venue_failure_keeps_other_venue_diagnostic(self):
        coinbase = pd.DataFrame({"time": self.times, "volume": [1000.0] * 39 + [2000.0]})
        with patch.object(market, "_coinbase_candles", return_value=(coinbase, "SOL-USD")), \
             patch.object(market, "_binance_candles", side_effect=RuntimeError("offline")):
            result = market.volume_validation("SOL", "1m", self.primary)
        self.assertEqual(result["status"], "PARTIAL_BINANCE_UNAVAILABLE")
        self.assertIn("binance", result["errors"])
        self.assertIn("coinbase", result)

    def test_both_venue_failures_report_partial_sources(self):
        with patch.object(market, "_coinbase_candles", side_effect=RuntimeError("offline")), \
             patch.object(market, "_binance_candles", side_effect=RuntimeError("offline")):
            result = market.volume_validation("SOL", "1m", self.primary)
        self.assertEqual(result["status"], "PARTIAL_SOURCES")
        self.assertIn("coinbase", result["errors"])
        self.assertIn("binance", result["errors"])


if __name__ == "__main__":
    unittest.main()
