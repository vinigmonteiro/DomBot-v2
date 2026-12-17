import unittest
from unittest.mock import patch
import pandas as pd
import sys
import types

# The test exercises the pure opportunity snapshot, not Telegram transport.
telegram = types.ModuleType("telegram")
telegram.Update = object
telegram_ext = types.ModuleType("telegram.ext")
telegram_ext.Application = object
telegram_ext.CommandHandler = object
telegram_ext.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
sys.modules.setdefault("telegram", telegram)
sys.modules.setdefault("telegram.ext", telegram_ext)

from app import bot


class Opportunities2111Tests(unittest.TestCase):
    def _frame(self, periods, freq):
        times = pd.date_range("2024-01-01", periods=periods, freq=freq, tz="UTC")
        close = [100.0 + i * 0.01 for i in range(periods)]
        return pd.DataFrame({
            "time": times, "open": close, "high": [v + 1 for v in close],
            "low": [v - 1 for v in close], "close": close,
            "volume": [1000.0] * periods,
        })

    def test_adaptive_snapshot_imports_weekly_resampler_and_evaluates_all_assets(self):
        frame4h = self._frame(250, "4h")
        frame1d = self._frame(600, "1D")
        def fake_evaluate(asset, decision_interval, confirm_interval, structure_interval, mode):
            return {"asset": asset, "eligible": False, "score": 40, "strategy": "TEST"}
        frame1m = self._frame(100, "1min")
        with patch.object(bot, "market_snapshot", side_effect=[
            ({a: frame1m for a in ("SOL", "HYPE", "BTC")}, {}),
            ({a: frame4h for a in ("SOL", "HYPE", "BTC")}, {}),
            ({a: frame1d for a in ("SOL", "HYPE", "BTC")}, {}),
        ]), patch.object(bot, "evaluate_equal_consensus", side_effect=fake_evaluate) as evaluate_mock:
            result = bot._adaptive_snapshot()
        self.assertEqual(set(result), {"SOL", "HYPE", "BTC"})
        self.assertTrue(all("error" not in result[a] for a in result))
        self.assertEqual(evaluate_mock.call_count, 6)
        for asset in result:
            self.assertIn(result[asset]["strategy_mode"], {"SWING", "POSITION"})
            self.assertIn(result[asset]["timeframe"], {"1m/4h/1d", "1d/1w"})


if __name__ == "__main__":
    unittest.main()
