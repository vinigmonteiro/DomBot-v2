import unittest
from unittest.mock import patch
import pandas as pd
from app import market


class ThreeVenueVolumeValidation2121Tests(unittest.TestCase):
    def setUp(self):
        market._coinbase_volume_cache.clear()
        market._binance_volume_cache.clear()
        market._last_source_status.clear()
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

class VolumeIntegrity2127Tests(unittest.TestCase):
    def setUp(self):
        market._coinbase_volume_cache.clear()
        market._binance_volume_cache.clear()
        market._last_source_status.clear()
        self.times = pd.date_range("2026-12-01", periods=40, freq="1min", tz="UTC")

    def tearDown(self):
        market._coinbase_volume_cache.clear()
        market._binance_volume_cache.clear()

    def _frame(self, times=None, volumes=None, close=10.0):
        times = self.times if times is None else times
        volumes = [100.0] * (len(times) - 1) + [200.0] if volumes is None else volumes
        return pd.DataFrame({"time": times, "volume": volumes, "close": [close] * len(times)})

    def test_symmetric_delta_is_order_independent(self):
        self.assertAlmostEqual(market._symmetric_delta_pct(2.0, 1.0), 66.6666667)
        self.assertAlmostEqual(market._symmetric_delta_pct(1.0, 2.0), 66.6666667)
        self.assertEqual(market._symmetric_delta_pct(0.0, 0.0), 0.0)

    def test_identical_contiguous_window_reports_base_and_quote_notional(self):
        primary = self._frame()
        bn = self._frame(volumes=[50.0] * 39 + [100.0], close=10.0)
        cb = self._frame(volumes=[500.0] * 39 + [1000.0], close=10.0)
        with patch.object(market, "_coinbase_candles", return_value=(cb, "SOL-USD")), \
             patch.object(market, "_binance_candles", return_value=(bn, "SOLUSDT")):
            result = market.volume_validation("SOL", "1m", primary)
        self.assertEqual(result["status"], "AGREEMENT")
        self.assertEqual(result["comparison_method"], "symmetric_percentage_difference")
        self.assertEqual(result["hyperliquid"]["volume_unit"], "base_asset_units")
        self.assertAlmostEqual(result["hyperliquid"]["current_quote_notional_estimate"], 2000.0)
        self.assertAlmostEqual(result["hyperliquid_vs_binance_delta_pct"], 0.0)

    def test_missing_candle_is_not_silently_bridged(self):
        primary = self._frame()
        bn_times = self.times.delete(25)
        bn = self._frame(times=bn_times, volumes=[100.0] * (len(bn_times) - 1) + [200.0])
        cb = self._frame()
        with patch.object(market, "_coinbase_candles", return_value=(cb, "SOL-USD")), \
             patch.object(market, "_binance_candles", return_value=(bn, "SOLUSDT")):
            result = market.volume_validation("SOL", "1m", primary)
        self.assertEqual(result["status"], "MISALIGNED")
        self.assertFalse(result["aligned"])
        self.assertIn("binance", result["errors"])

    def test_duplicate_timestamp_invalidates_that_venue(self):
        primary = self._frame()
        bn = pd.concat([self._frame(), self._frame().tail(1)], ignore_index=True)
        cb = self._frame()
        with patch.object(market, "_coinbase_candles", return_value=(cb, "SOL-USD")), \
             patch.object(market, "_binance_candles", return_value=(bn, "SOLUSDT")):
            result = market.volume_validation("SOL", "1m", primary)
        self.assertEqual(result["status"], "PARTIAL_BINANCE_UNAVAILABLE")
        self.assertIn("binance", result["errors"])


    def test_binance_fallback_is_not_mislabeled_as_hyperliquid(self):
        bn = self._frame()
        hl = self._frame(volumes=[80.0] * 39 + [160.0])
        cb = self._frame(volumes=[120.0] * 39 + [240.0])
        market._set_status("SOL", "1m", {"status": "OK_WITH_FALLBACK", "analysis_source": "Binance", "validation_source": "Coinbase"})
        with patch.object(market, "_binance_candles", return_value=(bn, "SOLUSDT")), \
             patch.object(market, "_hyperliquid_candles", return_value=(hl, "SOL/USDC")), \
             patch.object(market, "_coinbase_candles", return_value=(cb, "SOL-USD")):
            result = market.volume_validation("SOL", "1m", bn)
        self.assertIn("binance", result)
        self.assertIn("hyperliquid", result)
        self.assertIn("coinbase", result)
        self.assertAlmostEqual(result["binance"]["ratio"], 2.0)
        self.assertAlmostEqual(result["hyperliquid"]["ratio"], 2.0)
        self.assertAlmostEqual(result["coinbase"]["ratio"], 2.0)

    def test_negative_volume_is_rejected(self):
        primary = self._frame()
        bn_volumes = [100.0] * 39 + [-1.0]
        bn = self._frame(volumes=bn_volumes)
        cb = self._frame()
        with patch.object(market, "_coinbase_candles", return_value=(cb, "SOL-USD")), \
             patch.object(market, "_binance_candles", return_value=(bn, "SOLUSDT")):
            result = market.volume_validation("SOL", "1m", primary)
        self.assertEqual(result["status"], "PARTIAL_BINANCE_UNAVAILABLE")
        self.assertIn("binance", result["errors"])


if __name__ == "__main__":
    unittest.main()
