import tempfile
import unittest
from unittest.mock import patch

from app import store, market
from app.strategy import _volume_points
from app.engine import _day_trade_close_due
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from app import backtest, macro


class Release291Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(store, "DB", self.tmp.name + "/state.sqlite3")
        self.patch.start()
        store.init()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_atomic_open_position_enforces_aggregate_risk(self):
        # A $1000 equity portfolio has a $50 aggregate stop-risk ceiling.
        pid = store.open_position("SOL", 1.0, 100.0, 90.0, 122.0, "first",
                                  equity_value=1000, risk_per_unit=10.2)
        self.assertTrue(pid)
        rejected = store.open_position("HYPE", 40.0, 10.0, 9.0, 12.0, "second",
                                       equity_value=1000, risk_per_unit=1.01)
        self.assertFalse(rejected)
        self.assertEqual(len(store.open_positions()), 1)

    def test_atomic_open_position_enforces_max_positions(self):
        for symbol in ("SOL", "HYPE", "BTC"):
            self.assertTrue(store.open_position(symbol, 0.1, 10, 9, 12, "position"))
        # MAX_POS is 5; fill the remaining slots, then reject the sixth.
        self.assertTrue(store.open_position("SOL", 0.1, 10, 9, 12, "position"))
        self.assertTrue(store.open_position("HYPE", 0.1, 10, 9, 12, "position"))
        self.assertFalse(store.open_position("BTC", 0.1, 10, 9, 12, "position"))

    def test_volume_threshold_is_inclusive(self):
        self.assertEqual(_volume_points(0.75, [(0.75, 4)]), 4)
        self.assertEqual(_volume_points(0.7499, [(0.75, 4)]), 0)

    def test_book_level_parser_ignores_invalid_levels(self):
        self.assertEqual(market._book_levels([{"px": "100", "sz": "2"}, {"px": "0", "sz": "1"}, {}]), [(100.0, 2.0)])

    def test_walk_forward_enters_on_next_bar_and_stop_wins_same_bar(self):
        times = pd.date_range("2026-01-01", periods=65, freq="15min", tz="UTC")
        frame = pd.DataFrame({"time": times, "open": [100.0] * 65,
                              "high": [101.0] * 65, "low": [99.0] * 65,
                              "close": [100.0] * 65, "volume": [1000.0] * 65})
        # The next bar after the eligible signal touches both stop and target.
        frame.loc[61, "low"] = 90.0
        frame.loc[61, "high"] = 130.0
        slow = frame.copy()
        confirm = frame.copy()
        eligible = {"eligible": True, "score": 90, "fast": {"atr": 1.0}}
        with patch.object(backtest, "evaluate", return_value=eligible):
            trades = backtest._simulate_one(frame, slow, confirm, "DAY")
        self.assertTrue(trades)
        self.assertEqual(trades[0]["reason"], "STOP")
        self.assertEqual(trades[0]["entry_time"], str(times[61]))

    def test_bls_cache_avoids_repeated_api_fetch(self):
        payload = [{"title": "CPI", "source": "BLS API", "summary": "latest"}]
        with patch.object(macro, "_fetch_bls_latest", return_value=payload) as fetch:
            first = macro._bls_latest()
            second = macro._bls_latest()
        self.assertEqual(first, payload)
        self.assertEqual(second, payload)
        fetch.assert_called_once()

    def test_bls_stale_cache_is_marked_and_not_silently_current(self):
        with store.db() as conn:
            conn.execute("INSERT OR REPLACE INTO state(k,v) VALUES(?,?)",
                         (macro.BLS_CACHE_STATE_KEY, __import__("json").dumps({"cached_at": __import__("time").time() - 25000,
                          "items": [{"title": "CPI", "summary": "latest"}]})))
        with patch.object(macro, "_fetch_bls_latest", side_effect=RuntimeError("rate limit")):
            items = macro._bls_latest()
        self.assertTrue(items[0]["stale"])
        self.assertGreater(items[0]["cache_age_seconds"], 0)

    def test_day_trade_closes_before_brasilia_midnight(self):
        tz = ZoneInfo("America/Sao_Paulo")
        opened = datetime(2026, 12, 16, 10, 0, tzinfo=tz).isoformat()
        self.assertFalse(_day_trade_close_due(opened, datetime(2026, 12, 16, 23, 30, tzinfo=tz)))
        self.assertTrue(_day_trade_close_due(opened, datetime(2026, 12, 16, 23, 45, tzinfo=tz)))
        self.assertTrue(_day_trade_close_due(opened, datetime(2026, 12, 17, 0, 5, tzinfo=tz)))


if __name__ == "__main__":
    unittest.main()
