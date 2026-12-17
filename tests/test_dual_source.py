import unittest
import pandas as pd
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

    def test_one_candle_publication_lag_is_aligned_only_for_one_minute(self):
        a, b = self._frame(100, periods=25, interval="1m"), self._frame(100.2, periods=25, interval="1m")
        b = b.copy()
        b["time"] = b["time"] + pd.Timedelta(minutes=1)
        result = market._validate_cross_source(a, b, "SOL", "1m")
        self.assertEqual(result["common_candles"], 24)
        self.assertEqual(result["latest_source_lag_seconds"], 60.0)
        self.assertEqual(result["timestamp_integrity"], "complete_consecutive_common_window")

    def test_more_than_one_minute_publication_lag_fails_closed(self):
        a, b = self._frame(100, periods=25, interval="1m"), self._frame(100.2, periods=25, interval="1m")
        b = b.copy()
        b["time"] = b["time"] + pd.Timedelta(minutes=2)
        with self.assertRaisesRegex(RuntimeError, "último timestamp diferente"):
            market._validate_cross_source(a, b, "SOL", "1m")

    def test_cross_source_rejects_material_divergence(self):
        a, b = self._frame(102), self._frame(100)
        with self.assertRaisesRegex(RuntimeError, "Divergência entre Hyperliquid e Binance"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_divergence_error_identifies_worst_and_latest_candles(self):
        a = self._frame(105)
        b = self._frame(100)
        with self.assertRaisesRegex(RuntimeError, "máxima .* último candle"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_coinbase_fallback_is_used_when_binance_query_fails(self):
        hl = self._frame(100)
        cb = self._frame(100.2)
        with patch.object(market, "_hyperliquid_candles", return_value=(hl, "SOL/USDC")), \
             patch.object(market, "_binance_candles", side_effect=RuntimeError("Binance HTTP 500")), \
             patch.object(market, "_coinbase_candles", return_value=(cb, "SOL-USD")):
            result = market.candles("SOL", "15m", 5)
        self.assertEqual(len(result), 5)
        status = market.source_health()["SOL_15m"]
        self.assertEqual(status["status"], "OK_WITH_FALLBACK")
        self.assertEqual(status["analysis_source"], "Hyperliquid")
        self.assertEqual(status["validation_source"], "Coinbase")
        self.assertEqual(status["failed_source"], "Binance")

    def test_coinbase_fallback_is_used_when_hyperliquid_query_fails(self):
        bn = self._frame(100)
        cb = self._frame(100.2)
        with patch.object(market, "_hyperliquid_candles", side_effect=RuntimeError("HL indisponível")), \
             patch.object(market, "_binance_candles", return_value=(bn, "SOLUSDT")), \
             patch.object(market, "_coinbase_candles", return_value=(cb, "SOL-USD")):
            result = market.candles("SOL", "15m", 5)
        self.assertEqual(len(result), 5)
        status = market.source_health()["SOL_15m"]
        self.assertEqual(status["status"], "OK_WITH_FALLBACK")
        self.assertEqual(status["analysis_source"], "Binance")
        self.assertEqual(status["validation_source"], "Coinbase")
        self.assertEqual(status["failed_source"], "Hyperliquid")

    def test_two_primary_source_failures_do_not_allow_coinbase_alone(self):
        with patch.object(market, "_hyperliquid_candles", side_effect=RuntimeError("HL indisponível")), \
             patch.object(market, "_binance_candles", side_effect=RuntimeError("Binance HTTP 500")), \
             patch.object(market, "_coinbase_candles", return_value=(self._frame(), "SOL-USD")):
            with self.assertRaisesRegex(RuntimeError, "contingência Coinbase não pode validar uma fonte isolada"):
                market.candles("SOL", "15m", 5)
        self.assertEqual(market.source_health()["SOL_15m"]["status"], "FAIL")

    def test_single_internal_historical_outlier_is_quarantined(self):
        a, b = self._frame(100), self._frame(100)
        a["close"] = a["close"].astype(float)
        a.loc[2, ["open", "high", "low", "close"]] = [100.0, 105.111, 99.0, 105.111]
        result = market._validate_cross_source(a, b, "SOL", "15m")
        self.assertEqual(len(result["quarantined_candles"]), 1)
        self.assertAlmostEqual(result["quarantined_candles"][0]["divergence_pct"], 4.983643, places=5)
        self.assertLessEqual(result["max_divergence_pct"], 1.0)

    def test_multiple_or_adjacent_outliers_still_fail_closed(self):
        a, b = self._frame(100), self._frame(100)
        a.loc[2, ["open", "high", "low", "close"]] = [100.0, 105.0, 99.0, 105.0]
        a.loc[3, ["open", "high", "low", "close"]] = [100.0, 104.0, 99.0, 104.0]
        with self.assertRaisesRegex(RuntimeError, "Divergência entre Hyperliquid e Binance"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_boundary_outlier_is_not_quarantined(self):
        a, b = self._frame(100), self._frame(100)
        a.loc[0, ["open", "high", "low", "close"]] = [100.0, 105.0, 99.0, 105.0]
        with self.assertRaisesRegex(RuntimeError, "Divergência entre Hyperliquid e Binance"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_candles_removes_quarantined_outlier_from_primary_analysis_frame(self):
        primary, secondary = self._frame(100), self._frame(100)
        primary["close"] = primary["close"].astype(float)
        primary.loc[2, ["open", "high", "low", "close"]] = [100.0, 105.111, 99.0, 105.111]
        with patch.object(market, "_hyperliquid_candles", return_value=(primary, "SOL/USDC")), \
             patch.object(market, "_binance_candles", return_value=(secondary, "SOLUSDT")):
            result = market.candles("SOL", "15m", 5)
        self.assertEqual(len(result), len(primary) - 1)
        health = market.source_health()["SOL_15m"]
        self.assertEqual(health["status"], "OK")
        self.assertEqual(len(health["quarantined_candles"]), 1)

    def test_quarantine_that_leaves_too_few_common_candles_fails_closed(self):
        a, b = self._frame(100, periods=3), self._frame(100, periods=3)
        a["close"] = a["close"].astype(float)
        a.loc[1, ["open", "high", "low", "close"]] = [100.0, 105.0, 99.0, 105.0]
        with self.assertRaisesRegex(RuntimeError, "dados insuficientes após quarentena"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_multiple_separated_historical_outliers_are_quarantined_with_coverage(self):
        a, b = self._frame(100, periods=200), self._frame(100, periods=200)
        a["close"] = a["close"].astype(float)
        a.loc[40, ["open", "high", "low", "close"]] = [100.0, 108.721, 99.0, 108.721]
        a.loc[120, ["open", "high", "low", "close"]] = [100.0, 104.5, 99.0, 104.5]
        result = market._validate_cross_source(a, b, "SOL", "15m")
        self.assertEqual(result["quarantined_count"], 2)
        self.assertEqual(len(result["quarantined_candles"]), 2)
        self.assertLess(result["historical_coverage_pct"], 100.0)
        self.assertLessEqual(result["latest_divergence_pct"], 1.0)

    def test_latest_historical_divergence_is_never_quarantined(self):
        a, b = self._frame(100, periods=200), self._frame(100, periods=200)
        a["close"] = a["close"].astype(float)
        a.loc[len(a) - 1, ["open", "high", "low", "close"]] = [100.0, 108.721, 99.0, 108.721]
        with self.assertRaisesRegex(RuntimeError, "Histórico ambíguo"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_duplicate_timestamps_fail_closed(self):
        a, b = self._frame(100, periods=5), self._frame(100, periods=5)
        a = pd.concat([a, a.iloc[[-1]]], ignore_index=True)
        with self.assertRaisesRegex(RuntimeError, "timestamps duplicados"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_cross_source_rejects_missing_timestamp_even_when_inner_overlap_is_large(self):
        a, b = self._frame(100, periods=20), self._frame(100, periods=20)
        b = b.drop(index=10).reset_index(drop=True)
        with self.assertRaisesRegex(RuntimeError, "janela incompleta"):
            market._validate_cross_source(a, b, "SOL", "15m")

    def test_cross_source_rejects_high_low_divergence_when_close_matches(self):
        a, b = self._frame(100, periods=20), self._frame(100, periods=20)
        a["high"] = a["high"].astype(float)
        a.loc[10, "high"] = 105.0
        a.loc[11, "high"] = 105.0
        with self.assertRaisesRegex(RuntimeError, "Divergência entre.*OHLC"):
            market._validate_cross_source(a, b, "SOL", "15m")


    def test_backtest_consensus_repair_rejects_missing_timestamp_window(self):
        a, b = self._frame(100, periods=20), self._frame(100, periods=20)
        b = b.drop(index=10).reset_index(drop=True)
        with self.assertRaisesRegex(RuntimeError, "janela incompleta"):
            market._backtest_consensus_repair(a, b, "SOL", "15m", RuntimeError("original divergence"))

    def test_to_frame_rejects_duplicate_timestamps_instead_of_deduplicating(self):
        frame = self._frame(100, periods=5)
        rows = []
        for row in frame.itertuples(index=False):
            rows.append([int(row.time.timestamp()), row.open, row.high, row.low, row.close, row.volume])
        rows.append(rows[-1])
        with self.assertRaisesRegex(RuntimeError, "timestamps duplicados"):
            market._to_frame(rows)


if __name__ == "__main__":
    unittest.main()

class CoinbaseAuditTests(unittest.TestCase):
    def setUp(self):
        market._spot_market_cache = {}
        market._binance_market_cache = {}
        market._last_source_status = {}

    def _frame(self, values, interval="15m"):
        seconds = market.GRANULARITY[interval]
        base = int(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc).timestamp())
        rows = []
        for i, close in enumerate(values):
            rows.append([base + i * seconds, close, close * 1.001, close * .999, close, 1000])
        return market._to_frame(rows)

    def test_coinbase_candle_order_is_normalized_to_ohlcv(self):
        payload = [[1796817600, 99, 102, 100, 101, 123.4]]
        response = type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: payload})()
        with patch.object(market.requests, "get", return_value=response):
            frame, product = market._coinbase_candles_window(
                "SOL", "15m", pd.Timestamp("2026-12-09T12:00:00Z"),
                pd.Timestamp("2026-12-09T12:15:00Z"))
        self.assertEqual(product, "SOL-USD")
        self.assertEqual(float(frame.iloc[0].open), 100.0)
        self.assertEqual(float(frame.iloc[0].high), 102.0)
        self.assertEqual(float(frame.iloc[0].low), 99.0)
        self.assertEqual(float(frame.iloc[0].close), 101.0)

    def test_coinbase_pagination_does_not_repeat_inclusive_page_boundary(self):
        base = int(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc).timestamp())
        step = 900
        end = base + 300 * step
        calls = []

        def fake_get(url, *, params=None, headers=None, timeout=None):
            start_ts = int(pd.Timestamp(params["start"]).timestamp())
            end_ts = int(pd.Timestamp(params["end"]).timestamp())
            calls.append((start_ts, end_ts))
            payload = [
                [ts, 99, 101, 100, 100, 10]
                for ts in range(start_ts, end_ts + 1, step)
            ]
            return type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: payload})()

        with patch.object(market, "_coinbase_get", side_effect=fake_get):
            frame, product = market._coinbase_candles_window(
                "SOL", "15m", pd.to_datetime(base, unit="s", utc=True),
                pd.to_datetime(end, unit="s", utc=True))
        self.assertEqual(product, "SOL-USD")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][0], calls[0][1] + step)
        self.assertEqual(len(frame), 301)
        self.assertFalse(frame["time"].duplicated().any())

    def test_coinbase_real_duplicate_timestamps_are_not_silently_removed(self):
        base = int(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc).timestamp())
        payload = [
            [base, 99, 101, 100, 100, 10],
            [base, 99, 101, 100, 100, 10],
        ]
        response = type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: payload})()
        with patch.object(market, "_coinbase_get", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "timestamps duplicados"):
                market._coinbase_candles_window(
                    "SOL", "15m", pd.to_datetime(base, unit="s", utc=True),
                    pd.to_datetime(base + 900, unit="s", utc=True))

    def test_coinbase_four_hour_candles_are_built_from_four_complete_hourly_candles(self):
        base = int(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc).timestamp())
        payload = [
            [base + i * 3600, 99 + i, 102 + i, 100 + i, 101 + i, 10]
            for i in range(4)
        ]
        response = type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: payload})()
        with patch.object(market.requests, "get", return_value=response):
            frame, product = market._coinbase_candles_window(
                "SOL", "4h", pd.Timestamp("2026-12-09T12:00:00Z"),
                pd.Timestamp("2026-12-09T16:00:00Z"))
        self.assertEqual(product, "SOL-USD")
        self.assertEqual(len(frame), 1)
        self.assertEqual(float(frame.iloc[0].open), 100.0)
        self.assertEqual(float(frame.iloc[0].high), 105.0)
        self.assertEqual(float(frame.iloc[0].low), 99.0)
        self.assertEqual(float(frame.iloc[0].close), 104.0)
        self.assertEqual(float(frame.iloc[0].volume), 40.0)

    def test_coinbase_audit_identifies_binance_as_outlier_clue_without_unblocking(self):
        hl = self._frame([67.385])
        bn = self._frame([61.980])
        cb = self._frame([61.990])
        with patch.object(market, "_coinbase_candles_window", return_value=(cb, "SOL-USD")):
            note = market._coinbase_audit_text(hl, bn, "SOL", "15m", RuntimeError("divergence"))
        self.assertIn("Coinbase mais próxima de Binance", note)
        self.assertIn("nem libera backtest/entradas", note)

    def test_coinbase_audit_runs_when_only_high_or_low_diverges(self):
        hl = self._frame([100.0] * 5)
        bn = self._frame([100.0] * 5)
        cb = self._frame([100.0] * 5)
        # Keep close identical: the operational validator still flags the wick.
        hl.loc[2:3, "high"] = hl.loc[2:3, "high"] * 1.08
        cb.loc[2:3, "high"] = bn.loc[2:3, "high"] * 1.001
        with self.assertRaisesRegex(RuntimeError, "Divergência entre Hyperliquid e Binance"):
            market._validate_cross_source(hl, bn, "SOL", "15m")
        with patch.object(market, "_coinbase_candles_window", return_value=(cb, "SOL-USD")) as fetch:
            note = market._coinbase_audit_text(hl, bn, "SOL", "15m", RuntimeError("OHLC divergence"))
        fetch.assert_called_once()
        self.assertIn("AUDITORIA COINBASE", note)
        self.assertIn("campos divergentes HIGH", note)
        self.assertIn("Coinbase mais próxima de Binance", note)

    def test_coinbase_audit_reports_no_consensus_when_all_three_differ(self):
        hl = self._frame([67.385])
        bn = self._frame([61.980])
        cb = self._frame([64.000])
        with patch.object(market, "_coinbase_candles_window", return_value=(cb, "SOL-USD")):
            note = market._coinbase_audit_text(hl, bn, "SOL", "15m", RuntimeError("divergence"))
        self.assertIn("sem consenso", note)

    def test_coinbase_audit_failure_is_reported_without_masking_original_error(self):
        hl = self._frame([67.385])
        bn = self._frame([61.980])
        with patch.object(market, "_coinbase_candles_window", side_effect=RuntimeError("HTTP 429")):
            note = market._coinbase_audit_text(hl, bn, "SOL", "15m", RuntimeError("divergence"))
        self.assertIn("Auditoria Coinbase indisponível", note)
        self.assertIn("HTTP 429", note)
    def test_backtest_consensus_repairs_hl_anomalies_using_binance_confirmed_by_coinbase(self):
        hl = self._frame([100, 100, 108.7, 105.1, 100, 100])
        bn = self._frame([100, 100, 100, 100, 100, 100])
        cb = self._frame([100.02, 100.02, 100.03, 100.02, 100.02, 100.02])
        original = hl.copy(deep=True)
        with patch.object(market, "_coinbase_candles_window", return_value=(cb, "SOL-USD")), \
             patch.object(market, "spot_market_map", return_value={"SOL": "SOL/USDC"}):
            repaired, status = market._backtest_consensus_repair(
                hl, bn, "SOL", "15m", RuntimeError("divergência")
            )
        self.assertEqual(status["status"], "OK_WITH_THIRD_SOURCE_REPAIR")
        self.assertEqual(status["repaired_count"], 2)
        self.assertAlmostEqual(float(repaired.loc[2, "close"]), 100.0)
        self.assertAlmostEqual(float(repaired.loc[3, "close"]), 100.0)
        self.assertAlmostEqual(float(hl.loc[2, "close"]), 108.7)
        pd.testing.assert_frame_equal(hl, original)

    def test_backtest_consensus_refuses_binance_coinbase_ohlc_disagreement(self):
        hl = self._frame([100, 100, 108.7, 100, 100, 100])
        bn = self._frame([100, 100, 100, 100, 100, 100])
        cb = self._frame([100, 100, 103, 100, 100, 100])
        with patch.object(market, "_coinbase_candles_window", return_value=(cb, "SOL-USD")), \
             patch.object(market, "spot_market_map", return_value={"SOL": "SOL/USDC"}):
            with self.assertRaisesRegex(RuntimeError, "Consenso recusado.*Binance/Coinbase divergem"):
                market._backtest_consensus_repair(
                    hl, bn, "SOL", "15m", RuntimeError("divergência")
                )

    def test_backtest_consensus_refuses_missing_coinbase_timestamp(self):
        hl = self._frame([100, 100, 108.7, 100, 100, 100])
        bn = self._frame([100, 100, 100, 100, 100, 100])
        cb = self._frame([100, 100, 100, 100, 100, 100]).drop(index=2).reset_index(drop=True)
        with patch.object(market, "_coinbase_candles_window", return_value=(cb, "SOL-USD")), \
             patch.object(market, "spot_market_map", return_value={"SOL": "SOL/USDC"}):
            with self.assertRaisesRegex(RuntimeError, "candle ausente"):
                market._backtest_consensus_repair(
                    hl, bn, "SOL", "15m", RuntimeError("divergência")
                )


class ThreeSourceConsensusTests(unittest.TestCase):
    def setUp(self):
        market._last_source_status = {}

    def _frame(self, close=100.0, periods=30, interval="4h"):
        seconds = market.GRANULARITY[interval]
        base = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
        rows = []
        for i in range(periods):
            price = close
            rows.append([base + i * seconds, price, price * 1.01, price * .99, price, 1000])
        return market._to_frame(rows)

    def test_two_of_three_consensus_replaces_only_discrepant_ohlc(self):
        hl, bn, cb = self._frame(), self._frame(100.2), self._frame(100.3)
        hl.loc[10, ["open", "high", "low", "close"]] = [100, 106, 99, 106]
        repaired, status = market._three_source_consensus_repair(hl, bn, cb, "SOL", "4h")
        self.assertEqual(status["consensus_repaired_count"], 1)
        self.assertEqual(status["consensus_repairs"][0]["outlier_source"], "Hyperliquid")
        self.assertAlmostEqual(float(repaired.loc[10, "close"]), 100.2)
        self.assertEqual(float(repaired.loc[10, "volume"]), float(hl.loc[10, "volume"]))
        self.assertEqual(float(repaired.loc[9, "close"]), float(hl.loc[9, "close"]))

    def test_no_two_source_consensus_fails_closed(self):
        hl, bn, cb = self._frame(100), self._frame(104), self._frame(108)
        with self.assertRaisesRegex(RuntimeError, "sem maioria"):
            market._three_source_consensus_repair(hl, bn, cb, "SOL", "4h")

    def test_three_source_internal_timestamp_gap_fails_closed(self):
        hl, bn, cb = self._frame(), self._frame(), self._frame()
        cb = cb.drop(index=5).reset_index(drop=True)
        with self.assertRaisesRegex(RuntimeError, "lacuna interna"):
            market._three_source_consensus_repair(hl, bn, cb, "SOL", "4h")

    def test_three_source_different_window_edges_aligns_exact_common_timestamps(self):
        hl, bn, cb = self._frame(), self._frame(100.2), self._frame(100.3)
        bn = bn.iloc[1:].reset_index(drop=True)
        cb = cb.iloc[2:-1].reset_index(drop=True)
        repaired, status = market._three_source_consensus_repair(hl, bn, cb, "SOL", "4h")
        self.assertEqual(len(repaired), 27)
        self.assertEqual(status["common_candles"], 27)
        self.assertEqual(status["alignment_method"], "exact_timestamp_intersection_contiguous")
        self.assertEqual(status["source_window_candles"], {"Hyperliquid": 30, "Binance": 29, "Coinbase": 27})
        self.assertEqual(repaired.time.iloc[0], hl.time.iloc[2])
        self.assertEqual(repaired.time.iloc[-1], hl.time.iloc[-2])

    def test_candles_uses_coinbase_consensus_to_resolve_primary_outlier(self):
        hl, bn, cb = self._frame(), self._frame(100.2), self._frame(100.3)
        hl.loc[10, ["open", "high", "low", "close"]] = [100, 106, 99, 106]
        hl.loc[15, ["open", "high", "low", "close"]] = [100, 106, 99, 106]
        with patch.object(market, "_hyperliquid_candles", return_value=(hl, "SOL/USDC")), \
             patch.object(market, "_binance_candles", return_value=(bn, "SOLUSDT")), \
             patch.object(market, "_coinbase_candles_window", return_value=(cb, "SOL-USD")):
            result = market.candles("SOL", "4h", 30)
        status = market.source_health()["SOL_4h"]
        self.assertEqual(status["status"], "OK_WITH_THREE_SOURCE_CONSENSUS")
        self.assertEqual(status["consensus_repaired_count"], 2)
        self.assertAlmostEqual(float(result.loc[10, "close"]), 100.2)
