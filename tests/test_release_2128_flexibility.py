import unittest
from unittest.mock import patch
import pandas as pd
import tempfile
from pathlib import Path

from app import strategy
from app import store


class DomBot2128FlexibilityTests(unittest.TestCase):
    def setUp(self):
        self.frame = pd.DataFrame({
            "time": pd.date_range("2026-01-01", periods=80, freq="1h", tz="UTC"),
            "open": [109.0] * 80,
            "high": [120.0] * 80,
            "low": [100.0] * 80,
            "close": [110.0] * 80,
            "volume": [100.0] * 80,
        })
        self.fast = {
            "close": 110.0, "open": 109.0, "atr": 1.0,
            "ema9": 111.0, "ema21": 109.0, "sma20": 109.0, "sma50": 108.0,
            "rsi": 65.0, "macd": 2.0, "signal": 1.0, "vol_ratio": 1.5,
        }
        self.bullish = {"ema9": 111.0, "ema21": 109.0, "close": 110.0, "sma20": 109.0}
        self.bearish = {"ema9": 108.0, "ema21": 110.0, "close": 108.0, "sma20": 110.0}
        self.previous = dict(self.fast, rsi=64.0, macd=1.5)

    def evaluate_with(self, fast=None, slow=None, four=None, previous=None, context="EXECUTION"):
        fast = dict(fast or self.fast)
        slow = dict(slow or self.bullish)
        four = dict(four or self.bullish)
        previous = dict(previous or self.previous)
        with patch.object(strategy, "indicators", side_effect=[fast, slow, four, previous]), \
             patch.object(strategy, "_momentum_state", return_value={
                 "histogram": 1.0, "acceleration": 0.2, "accelerating": True
             }), \
             patch.object(strategy, "_bullish_rsi_divergence", return_value=False):
            return strategy.evaluate(
                "SOL", self.frame, self.frame, self.frame,
                mode="SWING", signal_context=context,
            )

    def test_minimum_score_is_70(self):
        self.assertEqual(strategy.MIN_SCORE, 70)

    def test_score_exactly_70_is_eligible_when_all_strategy_filters_pass(self):
        with patch.object(strategy, "_clamp", return_value=70):
            result = self.evaluate_with()
        self.assertEqual(result["score"], 70)
        self.assertTrue(result["eligible"])

    def test_rsi_76_penalizes_but_does_not_automatically_block(self):
        fast = dict(self.fast, rsi=76.0)
        previous = dict(self.previous, rsi=74.0)
        result = self.evaluate_with(fast=fast, previous=previous)
        self.assertEqual(result["rsi_penalty"], -5)
        self.assertFalse(result["rsi_exhaustion"])
        self.assertTrue(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertTrue(result["eligible"])
        self.assertFalse(any("RSI" in item for item in result["blockers"]))

    def test_extreme_rsi_with_fading_momentum_is_hard_block(self):
        fast = dict(self.fast, rsi=88.0, macd=2.0, signal=2.5)
        previous = dict(self.previous, rsi=90.0, macd=3.0)
        result = self.evaluate_with(fast=fast, previous=previous)
        self.assertTrue(result["rsi_exhaustion"])
        self.assertFalse(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertTrue(any("exaustão" in item for item in result["blockers"]))

    def test_extreme_rsi_with_improving_momentum_is_penalized_not_blocked(self):
        fast = dict(self.fast, rsi=88.0)
        previous = dict(self.previous, rsi=86.0, macd=1.5)
        result = self.evaluate_with(fast=fast, previous=previous)
        self.assertEqual(result["rsi_penalty"], -15)
        self.assertFalse(result["rsi_exhaustion"])
        self.assertTrue(result["strategy_eligibility"]["TENDÊNCIA"])

    def test_1m_monitor_volume_is_informational_and_has_no_score_weight(self):
        fast = dict(self.fast, vol_ratio=0.05)
        result = self.evaluate_with(fast=fast, context="MONITOR")
        self.assertEqual(result["score_parts"]["TENDÊNCIA"]["volume"], 0)
        self.assertTrue(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertFalse(any("volume" in item.lower() for item in result["blockers"]))
        self.assertIn("não bloqueia Swing isoladamente", result["reasons"][0])

    def test_bearish_daily_is_context_not_absolute_swing_veto(self):
        fast = dict(self.fast, rsi=65.0)
        previous = dict(self.previous, rsi=64.0)
        result = self.evaluate_with(fast=fast, slow=self.bearish, four=self.bullish, previous=previous)
        self.assertTrue(result["bearish_daily"])
        self.assertFalse(result["bearish_4h"])
        self.assertTrue(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertTrue(any("não veto isolado" in item for item in result["reasons"]))
        self.assertFalse(any("tendência diária contrária" in item for item in result["blockers"]))

    def test_bearish_4h_structure_remains_a_hard_filter(self):
        result = self.evaluate_with(four=self.bearish)
        self.assertTrue(result["bearish_4h"])
        self.assertFalse(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertTrue(any("estrutura decisória contrária" in item for item in result["blockers"]))

    def test_execution_uses_4h_volume_as_a_relevant_trend_filter(self):
        fast = dict(self.fast, vol_ratio=0.50)
        result = self.evaluate_with(fast=fast, context="EXECUTION")
        self.assertFalse(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertTrue(any("volume insuficiente no timeframe decisório" in item for item in result["blockers"]))

    def test_position_keeps_weekly_confirmation_filter(self):
        fast = dict(self.fast)
        weekly_bearish = dict(self.bearish)
        daily_bullish = dict(self.bullish)
        with patch.object(strategy, "indicators", side_effect=[fast, weekly_bearish, daily_bullish, self.previous]), \
             patch.object(strategy, "_momentum_state", return_value={
                 "histogram": 1.0, "acceleration": 0.2, "accelerating": True
             }), \
             patch.object(strategy, "_bullish_rsi_divergence", return_value=False):
            result = strategy.evaluate("BTC", self.frame, self.frame, self.frame, mode="POSITION")
        self.assertFalse(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertTrue(any("tendência semanal contrária" in item for item in result["blockers"]))

    def test_monitor_snapshot_is_not_recorded_as_execution_eligible(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(store, "DB", str(Path(tmp) / "paper.sqlite3")):
                store.init()
                result = {
                    "asset": "SOL", "score": 75, "strategy": "TENDÊNCIA", "regime": "ALTA",
                    "eligible": True, "pre_entry": False, "score_gap": 0,
                    "signal_context": "MONITOR", "fast": {}, "momentum": {},
                    "bullish_divergence": False, "trend_1h": False, "trend_4h": True,
                    "strategy_mode": "SWING",
                }
                store.record_score_snapshot(result, ts="2026-12-18T12:00:00+00:00")
                self.assertEqual(store.opportunity_status("SOL")["status"], "ALERTA_MONITOR")


if __name__ == "__main__":
    unittest.main()
