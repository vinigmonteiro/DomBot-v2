import json
import tempfile
import unittest
from unittest.mock import patch
import pandas as pd

from app import store, engine, market


class MinuteMonitor2113Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(store, "DB", self.tmp.name + "/minute.sqlite3")
        self.db_patch.start()
        store.init()

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def _frame(self, low=95.0, high=105.0, close=100.0):
        times = pd.date_range("2024-01-01 00:01:00", periods=3, freq="1min", tz="UTC")
        return pd.DataFrame({
            "time": times,
            "open": [100.0, 100.0, 100.0],
            "high": [105.0, 105.0, high],
            "low": [95.0, 95.0, low],
            "close": [100.0, 100.0, close],
            "volume": [10.0, 10.0, 10.0],
        })

    def test_minute_monitor_closes_position_on_stop_and_persists_quote(self):
        position_id = store.open_position("SOL", 1.0, 100.0, 90.0, 120.0, "test")
        with store.db() as conn:
            conn.execute("UPDATE positions SET opened_at=? WHERE id=?",
                         ("2023-12-31T23:59:00+00:00", position_id))
        frames = {asset: self._frame(low=89.0) for asset in market.ASSETS}
        source = {f"{asset}_1m": {"status": "OK", "analysis_source": "Hyperliquid",
                                   "validation_source": "Binance"} for asset in market.ASSETS}
        with patch.object(engine, "market_snapshot", return_value=(frames, {})), \
             patch.object(engine, "source_health", return_value=source):
            notes = engine.minute_monitor()
        self.assertEqual(len(store.open_positions()), 0)
        self.assertTrue(any("stop-loss tocado no candle de 1m" in note for note in notes))
        payload = json.loads(store.get("minute_market_SOL"))
        self.assertEqual(payload["status"], "OK")
        self.assertEqual(payload["analysis_source"], "Hyperliquid")
        self.assertAlmostEqual(payload["price"], 100.0)
        self.assertTrue(store.get("minute_monitor_last_at"))

    def test_minute_monitor_takes_partial_at_one_r_and_moves_stop_to_entry(self):
        position_id = store.open_position("SOL", 1.0, 100.0, 90.0, 120.0, "test")
        with store.db() as conn:
            conn.execute("UPDATE positions SET opened_at=? WHERE id=?",
                         ("2023-12-31T23:59:00+00:00", position_id))
        frames = {asset: self._frame(low=99.0, high=111.0) for asset in market.ASSETS}
        source = {f"{asset}_1m": {"status": "OK", "analysis_source": "Hyperliquid",
                                   "validation_source": "Binance"} for asset in market.ASSETS}
        with patch.object(engine, "market_snapshot", return_value=(frames, {})), \
             patch.object(engine, "source_health", return_value=source):
            notes = engine.minute_monitor()
        position = list(store.open_positions())[0]
        self.assertAlmostEqual(float(position["qty"]), 0.65)
        self.assertAlmostEqual(float(position["stop"]), 100.0)
        self.assertEqual(int(position["partial_taken"]), 1)
        self.assertTrue(any("35% em +1R" in note for note in notes))

    def test_stop_has_priority_when_stop_and_target_touch_same_minute(self):
        position_id = store.open_position("SOL", 1.0, 100.0, 90.0, 120.0, "test")
        with store.db() as conn:
            conn.execute("UPDATE positions SET opened_at=? WHERE id=?",
                         ("2023-12-31T23:59:00+00:00", position_id))
        frames = {asset: self._frame(low=89.0, high=121.0) for asset in market.ASSETS}
        source = {f"{asset}_1m": {"status": "OK", "analysis_source": "Hyperliquid",
                                   "validation_source": "Binance"} for asset in market.ASSETS}
        with patch.object(engine, "market_snapshot", return_value=(frames, {})), \
             patch.object(engine, "source_health", return_value=source):
            notes = engine.minute_monitor()
        self.assertEqual(len(store.open_positions()), 0)
        self.assertTrue(any("stop-loss tocado" in note for note in notes))
        self.assertFalse(any("alvo final tocado" in note for note in notes))

    def test_failed_asset_feed_does_not_use_old_quote_or_close_position(self):
        position_id = store.open_position("SOL", 1.0, 100.0, 90.0, 120.0, "test")
        with store.db() as conn:
            conn.execute("UPDATE positions SET opened_at=? WHERE id=?",
                         ("2023-12-31T23:59:00+00:00", position_id))
        frames = {"HYPE": self._frame(), "BTC": self._frame()}
        source = {f"{asset}_1m": {"status": "OK", "analysis_source": "Hyperliquid",
                                   "validation_source": "Binance"} for asset in frames}
        with patch.object(engine, "market_snapshot", return_value=(frames, {"SOL": "HTTP 500"})), \
             patch.object(engine, "source_health", return_value=source):
            notes = engine.minute_monitor()
        self.assertEqual(len(store.open_positions()), 1)
        sol_read = json.loads(store.get("minute_market_SOL"))
        self.assertEqual(sol_read["status"], "FAIL")
        self.assertIn("HTTP 500", sol_read["error"])
        self.assertTrue(any("SOL: leitura de 1m indisponível" in note for note in notes))


if __name__ == "__main__":
    unittest.main()
