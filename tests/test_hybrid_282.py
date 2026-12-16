import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from app import store
from app.strategy import evaluate, select_strategy_candidate


class Hybrid282Tests(unittest.TestCase):
    def _frame(self, periods=260, freq="15min"):
        idx = pd.date_range("2026-01-01", periods=periods, freq=freq, tz="UTC")
        close = 100 + np.linspace(0, 15, periods) + np.sin(np.arange(periods) / 5)
        return pd.DataFrame({
            "time": idx,
            "open": close - 0.2,
            "high": close + 0.8,
            "low": close - 0.8,
            "close": close,
            "volume": np.full(periods, 1000.0) + (np.arange(periods) % 7) * 20,
        })

    def test_swing_evaluation_uses_4h_decision_and_daily_confirmation_labels(self):
        four_hour = self._frame(260, "4h")
        daily = self._frame(260, "1D")
        result = evaluate("SOL", four_hour, daily, four_hour, mode="SWING")
        self.assertEqual(result["strategy_mode"], "SWING")
        self.assertIsNone(result["trend_1h"])
        self.assertIsNotNone(result["trend_daily"])
        parts = result["score_parts"][result["strategy"]]
        self.assertIn("confirmação 1d", parts)
        self.assertNotIn("confirmação 4h", parts)
        self.assertIn("estrutura EMA", parts)

    def test_eligible_candidate_beats_higher_scoring_blocked_candidate(self):
        blocked = {"score": 94, "eligible": False}
        eligible = {"score": 78, "eligible": True}
        mode, result = select_strategy_candidate([("DAY", blocked), ("SWING", eligible)])
        self.assertEqual(mode, "SWING")
        self.assertIs(result, eligible)

    def test_same_asset_and_candle_can_store_day_and_swing_independently(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "paper.sqlite3"
            with patch.object(store, "DB", str(db_path)):
                store.init()
                base = {
                    "asset": "HYPE", "score": 76, "strategy": "TENDÊNCIA", "regime": "ALTA",
                    "eligible": True, "fast": {"vol_ratio": 1.0},
                    "momentum": {"acceleration": 0.1}, "blockers": [], "reasons": [],
                }
                stamp = "2026-12-16T12:00:00+00:00"
                store.record_score_snapshot({**base, "strategy_mode": "DAY"}, ts=stamp, update_lifecycle=True)
                store.record_score_snapshot({**base, "strategy_mode": "SWING"}, ts=stamp, update_lifecycle=False)
                stats = store.score_statistics()["HYPE"]
                self.assertEqual(stats["samples"], 2)
                self.assertEqual(stats["by_mode"]["DAY"]["samples"], 1)
                self.assertEqual(stats["by_mode"]["SWING"]["samples"], 1)
                self.assertEqual(len(store.opportunity_events("HYPE")), 1)


if __name__ == "__main__":
    unittest.main()
