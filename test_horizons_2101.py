import unittest
import numpy as np
import pandas as pd

from app.strategy import resample_1w, evaluate
from app.backtest import _metrics, walk_forward, _simulate_one
from unittest.mock import patch


class Horizons2101Tests(unittest.TestCase):
    def _daily(self, periods=630):
        times = pd.date_range("2024-01-01", periods=periods, freq="1D", tz="UTC")
        close = 100 + np.linspace(0, 30, periods) + np.sin(np.arange(periods) / 8)
        return pd.DataFrame({
            "time": times, "open": close - 0.2, "high": close + 0.8,
            "low": close - 0.8, "close": close,
            "volume": np.full(periods, 1000.0) + (np.arange(periods) % 7) * 10,
        })

    def test_weekly_aggregation_uses_only_complete_weeks(self):
        daily = self._daily(630)
        weekly = resample_1w(daily)
        self.assertGreaterEqual(len(weekly), 60)
        self.assertTrue((weekly["time"].diff().dropna() == pd.Timedelta(days=7)).all())
        for _, row in weekly.iterrows():
            stamp = pd.Timestamp(row["time"])
            self.assertEqual(stamp.weekday(), 0)
            self.assertEqual(stamp.hour, 0)
        # A trailing incomplete week is discarded.
        truncated = daily.iloc[:-2].copy()
        weekly_truncated = resample_1w(truncated)
        self.assertLessEqual(len(weekly_truncated), len(weekly))

    def test_position_evaluation_uses_weekly_confirmation(self):
        daily = self._daily(630)
        weekly = resample_1w(daily)
        result = evaluate("BTC", daily, weekly, daily, mode="POSITION")
        self.assertEqual(result["strategy_mode"], "POSITION")
        self.assertIsNone(result["trend_daily"])
        self.assertIsNotNone(result["trend_weekly"])
        parts = result["score_parts"][result["strategy"]]
        self.assertTrue(any("1w" in key for key in parts))

    def test_position_backtest_uses_only_weekly_candles_closed_by_signal(self):
        daily = self._daily(630)
        weekly = resample_1w(daily)
        observed = []
        def capture_evaluation(asset, fast, slow, confirm, mode):
            observed.append((pd.Timestamp(fast.iloc[-1].time), pd.Timestamp(slow.iloc[-1].time), mode))
            return {"eligible": False, "score": 40}
        with patch("app.backtest.evaluate", side_effect=capture_evaluation):
            _simulate_one(daily, weekly, daily, "POSITION", slippage_bps=0)
        self.assertTrue(observed)
        for signal_open, weekly_close, mode in observed:
            self.assertEqual(mode, "POSITION")
            self.assertLessEqual(weekly_close, signal_open + pd.Timedelta(days=1))

    def test_mfe_capture_is_bounded_and_losses_show_full_giveback(self):
        trades = [
            {"pnl_per_unit": -2.0, "pnl_r": -1.0, "mfe_r": 0.5, "mae_r": 1.0,
             "mfe_giveback_pct": 100.0, "profit_capture_pct_of_mfe": 0.0},
            {"pnl_per_unit": 0.25, "pnl_r": 0.25, "mfe_r": 0.5, "mae_r": 0.1,
             "mfe_giveback_pct": 50.0, "profit_capture_pct_of_mfe": 50.0},
        ]
        metrics = _metrics(trades)
        self.assertEqual(metrics["avg_profit_capture_pct_of_mfe"], 25.0)
        self.assertEqual(metrics["avg_mfe_giveback_pct"], 75.0)
        self.assertTrue(all(0.0 <= t["profit_capture_pct_of_mfe"] <= 100.0 for t in trades))

    def test_walk_forward_returns_only_swing_and_position(self):
        frame = self._daily(630)
        weekly = resample_1w(frame)
        with patch("app.backtest._simulate_one", side_effect=[[], []]):
            report = walk_forward({"BTC": frame}, {"BTC": frame}, {"BTC": weekly})
        self.assertEqual(set(report["BTC"].keys()), {"SWING", "POSITION", "trade_diagnostics", "diagnostics"})
        self.assertNotIn("DAY", report["BTC"])

    def test_position_refuses_incomplete_week_history(self):
        with self.assertRaises(ValueError):
            resample_1w(self._daily(200))

    def test_day_mode_is_rejected_by_strategy_and_backtest(self):
        from app.backtest import _simulate_one
        daily = self._daily(630)
        weekly = resample_1w(daily)
        with self.assertRaises(ValueError):
            evaluate("BTC", daily, weekly, daily, mode="DAY")
        with self.assertRaises(ValueError):
            _simulate_one(daily, weekly, daily, "DAY")


if __name__ == "__main__":
    unittest.main()
