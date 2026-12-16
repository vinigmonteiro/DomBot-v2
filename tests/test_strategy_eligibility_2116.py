import unittest
from unittest.mock import patch
import pandas as pd
from app import strategy


class StrategyEligibility2116Tests(unittest.TestCase):
    def test_eligible_alternative_strategy_is_not_hidden_by_higher_blocked_score(self):
        frame = pd.DataFrame({
            "time": pd.date_range("2026-01-01", periods=80, freq="1min", tz="UTC"),
            "open": [100.0] * 80, "high": [101.0] * 80,
            "low": [99.0] * 80, "close": [100.0] * 80,
            "volume": [100.0] * 80,
        })
        fast = {"close":100.0,"open":99.0,"atr":1.0,"ema9":99.5,"ema21":99.0,
                "sma20":99.5,"sma50":99.6,"rsi":45.0,"macd":1.1,"signal":1.0,
                "vol_ratio":0.5}
        slow = {"ema9":101.0,"ema21":100.0,"close":101.0,"sma20":100.0}
        decision = {"ema9":101.0,"ema21":100.0,"close":101.0,"sma20":100.0}
        previous = dict(fast, rsi=44.0, macd=1.0)
        with patch.object(strategy, "indicators", side_effect=[fast, slow, decision, previous]), \
             patch.object(strategy, "_momentum_state", return_value={"histogram":1.0,"acceleration":0.2,"accelerating":True}), \
             patch.object(strategy, "_bullish_rsi_divergence", return_value=True):
            result = strategy.evaluate("SOL", frame, frame, frame, mode="SWING")
        self.assertGreater(result["scores"]["TENDÊNCIA"], result["scores"]["REVERSÃO"])
        self.assertFalse(result["strategy_eligibility"]["TENDÊNCIA"])
        self.assertTrue(result["strategy_eligibility"]["REVERSÃO"])
        self.assertEqual(result["strategy"], "REVERSÃO")
        self.assertTrue(result["eligible"])


if __name__ == "__main__":
    unittest.main()
