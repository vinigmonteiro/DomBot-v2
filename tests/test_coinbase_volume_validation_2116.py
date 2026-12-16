import unittest
from unittest.mock import patch
import pandas as pd
from app import market


class CoinbaseVolumeValidation2116Tests(unittest.TestCase):
    def setUp(self):
        market._coinbase_volume_cache.clear()
        self.times = pd.date_range("2026-12-01", periods=40, freq="1min", tz="UTC")
        self.primary = pd.DataFrame({"time": self.times, "volume": [100.0] * 39 + [200.0]})

    def tearDown(self):
        market._coinbase_volume_cache.clear()

    def test_scaled_venue_volumes_compare_by_relative_ratio(self):
        coinbase = pd.DataFrame({"time": self.times, "volume": [1000.0] * 39 + [2000.0]})
        with patch.object(market, "_coinbase_candles", return_value=(coinbase, "SOL-USD")):
            result = market.volume_validation("SOL", "1m", self.primary)
        self.assertEqual(result["status"], "AGREEMENT")
        self.assertAlmostEqual(result["hyperliquid"]["ratio"], 2.0)
        self.assertAlmostEqual(result["coinbase"]["ratio"], 2.0)
        self.assertAlmostEqual(result["ratio_delta_pct"], 0.0)

    def test_relative_volume_divergence_is_diagnostic_not_entry_block(self):
        coinbase = pd.DataFrame({"time": self.times, "volume": [1000.0] * 40})
        with patch.object(market, "_coinbase_candles", return_value=(coinbase, "SOL-USD")):
            result = market.volume_validation("SOL", "1m", self.primary)
        self.assertEqual(result["status"], "DIVERGENCE")
        self.assertEqual(result["interpretation"], "diagnostic_only_no_score_or_entry_change")

    def test_coinbase_failure_returns_partial_diagnostic(self):
        with patch.object(market, "_coinbase_candles", side_effect=RuntimeError("offline")):
            result = market.volume_validation("SOL", "1m", self.primary)
        self.assertEqual(result["status"], "COINBASE_UNAVAILABLE")
        self.assertIn("offline", result["error"])


if __name__ == "__main__":
    unittest.main()
