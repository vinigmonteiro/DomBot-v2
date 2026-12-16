import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import store


class Hybrid280Tests(unittest.TestCase):
    def test_legacy_wallet_without_280_marker_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "paper.sqlite3"
            con = sqlite3.connect(db_path)
            con.execute("CREATE TABLE state (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            con.execute("INSERT INTO state VALUES ('seeded','1')")
            con.execute("INSERT INTO state VALUES ('bal_USD','876.26')")
            con.execute("INSERT INTO state VALUES ('bal_SOL','0')")
            con.execute("INSERT INTO state VALUES ('bal_HYPE','5')")
            con.execute("INSERT INTO state VALUES ('bal_BTC','0.01')")
            con.commit(); con.close()
            with patch.object(store, "DB", str(db_path)):
                store.init()
                self.assertEqual(store.balances(), {"SOL": 0.0, "HYPE": 5.0, "BTC": 0.01, "USD": 876.26})
                self.assertEqual(store.get("portfolio_reset_280"), "")
                store.put("bal_USD", 123.45)
                store.init()
                self.assertEqual(store.balances()["USD"], 123.45)

    def test_fresh_database_is_seeded_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "paper.sqlite3"
            with patch.object(store, "DB", str(db_path)):
                store.init()
                self.assertEqual(store.balances(), {"SOL": 5.0, "HYPE": 5.0, "BTC": 0.01, "USD": 600.0})
                store.put("bal_USD", 876.26)
                store.init()
                self.assertEqual(store.balances()["USD"], 876.26)

    def test_wallet_sale_respects_inventory_reserved_for_open_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "paper.sqlite3"
            with patch.object(store, "DB", str(db_path)):
                store.init()
                with store.db() as con:
                    con.execute("UPDATE state SET v='5' WHERE k='bal_SOL'")
                    con.execute("INSERT INTO positions(symbol,qty,entry_price,stop,target,rationale,opened_at,status) VALUES('SOL',3,100,90,120,'test','now','OPEN')")
                self.assertFalse(store.sell_wallet_inventory("SOL", 3, 100, "test"))
                self.assertTrue(store.sell_wallet_inventory("SOL", 2, 100, "test"))
                self.assertAlmostEqual(store.balances()["SOL"], 3.0)
                self.assertAlmostEqual(store.balances()["USD"], 799.8)

    def test_initial_wallet_sale_is_excluded_from_trading_pnl(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "paper.sqlite3"
            with patch.object(store, "DB", str(db_path)):
                store.init()
                self.assertTrue(store.sell_wallet_inventory("SOL", 5.0, 55.3120, "zero basis test"))
                realized, unrealized = store.performance({"SOL": 55.3120, "HYPE": 63.866, "BTC": 43916.0})
                self.assertAlmostEqual(realized, 0.0, places=6)
                self.assertEqual(unrealized, 0.0)
                proceeds, fees = store.wallet_liquidation_summary()
                self.assertAlmostEqual(proceeds, 5.0 * 55.3120 * (1 - store.FEE), places=6)
                self.assertAlmostEqual(fees, 5.0 * 55.3120 * store.FEE, places=6)

    def test_score_statistics_separate_day_and_swing_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "paper.sqlite3"
            with patch.object(store, "DB", str(db_path)):
                store.init()
                base = {"asset": "HYPE", "score": 80, "strategy": "TREND", "regime": "ALTA",
                        "eligible": True, "fast": {"vol_ratio": 1.0}, "momentum": {"acceleration": 0.1}}
                store.record_score_snapshot({**base, "strategy_mode": "DAY"}, ts="2026-12-16T10:00:00+00:00")
                store.record_score_snapshot({**base, "strategy_mode": "SWING"}, ts="2026-12-16T10:15:00+00:00")
                stats = store.score_statistics()["HYPE"]
                self.assertEqual(stats["samples"], 2)
                self.assertEqual(stats["by_mode"]["DAY"]["samples"], 1)
                self.assertEqual(stats["by_mode"]["SWING"]["samples"], 1)


if __name__ == "__main__":
    unittest.main()
