import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from app.backtest import _day_trade_close_due, _simulate_one


class BacktestLifecycleTests(unittest.TestCase):
    def _frames(self, n=75):
        times = pd.date_range("2026-12-16 01:00:00+00:00", periods=n, freq="15min")
        close = np.full(n, 100.0)
        frame = pd.DataFrame({
            "time": times, "open": close.copy(), "high": close + 0.5,
            "low": close - 0.5, "close": close.copy(), "volume": np.full(n, 1000.0),
        })
        return frame

    def _eligible(self, *args, **kwargs):
        return {"eligible": True, "score": 80, "fast": {"atr": 1.0}}

    def test_day_trade_cutoff_uses_brasilia_candle_close(self):
        # 02:30 UTC + 15m = 23:45 in Brasília.
        self.assertTrue(_day_trade_close_due(pd.Timestamp("2026-12-17 02:30:00+00:00")))
        self.assertFalse(_day_trade_close_due(pd.Timestamp("2026-12-17 02:15:00+00:00")))

    def test_day_trade_exits_at_2345_brasilia(self):
        frame = self._frames(120)
        slow = self._frames(75)
        confirm = self._frames(75)
        # Keep the market between stop and target until the 23:45 Brasília close.
        with patch("app.backtest.evaluate", side_effect=self._eligible):
            trades = _simulate_one(frame, slow, confirm, "DAY", slippage_bps=0)
        self.assertTrue(trades)
        self.assertEqual(trades[0]["reason"], "DAY_CLOSE_2345_BRT")

    def test_partial_break_even_and_trailing_are_simulated(self):
        frame = self._frames()
        slow = self._frames(75)
        confirm = self._frames(75)
        # Entry is bar 61. Bar 62 reaches +1R; bar 63 reaches +1.5R;
        # bar 64 touches the newly raised trailing stop.
        frame.loc[62, ["high", "close"]] = [103.3, 103.2]
        frame.loc[63, ["high", "low", "close"]] = [105.0, 100.5, 104.8]
        frame.loc[64, ["low", "close"]] = [102.9, 103.5]
        with patch("app.backtest.evaluate", side_effect=self._eligible):
            with patch("app.analysis.indicators", return_value={"atr": 1.0}):
                trades = _simulate_one(frame, slow, confirm, "SWING", slippage_bps=0)
        self.assertTrue(trades)
        self.assertTrue(trades[0]["partial_taken"])
        self.assertGreaterEqual(trades[0]["trailing_updates"], 1)
        self.assertEqual(trades[0]["reason"], "STOP")


if __name__ == "__main__":
    unittest.main()
