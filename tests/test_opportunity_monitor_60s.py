import tempfile
import unittest
from unittest.mock import patch
import pandas as pd

from app import store, engine, market


class OpportunityMonitor60sTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(store, "DB", self.tmp.name + "/opportunities.sqlite3")
        self.db_patch.start()
        store.init()
        engine._OPPORTUNITY_SLOW_CACHE["updated_at"] = 0.0
        engine._OPPORTUNITY_SLOW_CACHE["frames_4h"] = {}
        engine._OPPORTUNITY_SLOW_CACHE["frames_1d"] = {}

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def _frame(self, periods, freq):
        times = pd.date_range("2024-01-01", periods=periods, freq=freq, tz="UTC")
        close = [100.0 + i * 0.01 for i in range(periods)]
        return pd.DataFrame({
            "time": times, "open": close, "high": [v + 1 for v in close],
            "low": [v - 1 for v in close], "close": close,
            "volume": [1000.0] * periods,
        })

    def _result(self, asset, mode):
        return {
            "asset": asset, "score": 50 if mode == "SWING" else 40,
            "strategy": "TENDÊNCIA", "regime": "TRANSIÇÃO", "score_gap": 25,
            "eligible": False, "pre_entry": False, "fast": {"vol_ratio": 1.1},
            "momentum": {"acceleration": 0.1}, "bullish_divergence": False,
            "trend_1h": False, "trend_4h": False, "blockers": ["score abaixo do mínimo"],
            "reasons": ["aguardando confirmação"], "strategy_mode": mode,
        }

    def test_scans_six_horizons_and_persists_every_minute_timestamp(self):
        frames_1m = {a: self._frame(100, "1min") for a in market.ASSETS}
        frames_4h = {a: self._frame(250, "4h") for a in market.ASSETS}
        frames_1d = {a: self._frame(600, "1D") for a in market.ASSETS}
        def fake_evaluate(asset, decision_interval, confirm_interval, structure_interval, mode):
            return self._result(asset, mode)
        with patch.object(engine, "market_snapshot", side_effect=[(frames_4h, {}), (frames_1d, {})]), \
             patch.object(engine, "volume_validation", return_value={"status": "AGREEMENT"}), \
             patch.object(engine, "evaluate_equal_consensus", side_effect=fake_evaluate) as evaluate_mock:
            result = engine.opportunity_monitor(frames_1m=frames_1m)

        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["assets"], 3)
        self.assertEqual(result["snapshots"], 6)
        self.assertEqual(evaluate_mock.call_count, 9)  # 6 monitor evaluations + 3 execution previews
        rows = store.score_history(limit=20)
        self.assertEqual(len(rows), 6)
        self.assertEqual({row["symbol"] for row in rows}, set(market.ASSETS))
        self.assertEqual({row["strategy_mode"] for row in rows}, {"SWING", "POSITION"})
        snapshot = store.latest_opportunity_scan()
        swing_snapshot = snapshot["results"]["SOL"]["SWING"]
        self.assertIn("execution_preview", swing_snapshot)
        self.assertEqual(swing_snapshot["execution_preview"]["strategy_mode"], "SWING_EXECUTION")
        self.assertIn("volume_validation", swing_snapshot)
        self.assertIn("momentum_1m", swing_snapshot["volume_validation"])
        self.assertTrue(store.get("opportunity_monitor_last_at"))
        self.assertEqual(store.get("opportunity_monitor_interval_seconds"), "60")
        self.assertEqual(store.get("opportunity_monitor_assets"), "3/3")
        self.assertEqual(len(store.open_positions()), 0, "scanner de oportunidades não pode abrir posições")

    def test_swing_uses_minute_fast_frame_and_closed_slow_confirmation_frames(self):
        frames_1m = {a: self._frame(100, "1min") for a in market.ASSETS}
        frames_4h = {a: self._frame(250, "4h") for a in market.ASSETS}
        frames_1d = {a: self._frame(600, "1D") for a in market.ASSETS}
        calls = []
        def fake_evaluate(asset, decision_interval, confirm_interval, structure_interval, mode):
            calls.append((asset, decision_interval, confirm_interval, structure_interval, mode))
            return self._result(asset, mode)
        with patch.object(engine, "market_snapshot", side_effect=[(frames_4h, {}), (frames_1d, {})]), \
             patch.object(engine, "volume_validation", return_value={"status": "AGREEMENT"}), \
             patch.object(engine, "evaluate_equal_consensus", side_effect=fake_evaluate):
            engine.opportunity_monitor(frames_1m=frames_1m)
        swing_calls = [call for call in calls if call[4] == "SWING"]
        position_calls = [call for call in calls if call[4] == "POSITION"]
        self.assertEqual(len(swing_calls), 6)
        self.assertEqual(sum(call[1:4] == ("1m", "1d", "4h") for call in swing_calls), 3)
        self.assertEqual(sum(call[1:4] == ("4h", "1d", "4h") for call in swing_calls), 3)
        self.assertEqual(len(position_calls), 3)
        self.assertTrue(all(call[1:4] == ("1d", "1w", "1d") for call in position_calls))

    def test_monitor_routes_each_horizon_through_equal_source_evaluator(self):
        frames_1m = {a: self._frame(100, "1min") for a in market.ASSETS}
        frames_4h = {a: self._frame(250, "4h") for a in market.ASSETS}
        frames_1d = {a: self._frame(600, "1D") for a in market.ASSETS}
        with patch.object(engine, "market_snapshot", side_effect=[(frames_4h, {}), (frames_1d, {})]), \
             patch.object(engine, "volume_validation", return_value={"status": "AGREEMENT"}), \
             patch.object(engine, "evaluate_equal_consensus", side_effect=lambda a, *_args, **_kwargs: self._result(a, _kwargs.get("mode", "SWING"))):
            result = engine.opportunity_monitor(frames_1m=frames_1m)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["snapshots"], 6)
        self.assertEqual(len(store.score_history(limit=20)), 6)
        self.assertEqual(len(store.open_positions()), 0)


if __name__ == "__main__":
    unittest.main()
