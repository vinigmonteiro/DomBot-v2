import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import store


class Hybrid280Tests(unittest.TestCase):
    def test_280_migration_backs_up_and_resets_paper_wallet_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "paper.sqlite3"
            con = sqlite3.connect(db_path)
            con.execute("CREATE TABLE state (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            con.execute("INSERT INTO state VALUES ('seeded','1')")
            con.execute("INSERT INTO state VALUES ('bal_USD','795.52')")
            con.execute("INSERT INTO state VALUES ('bal_SOL','5')")
            con.execute("INSERT INTO state VALUES ('bal_HYPE','5')")
            con.execute("INSERT INTO state VALUES ('bal_BTC','0.01')")
            con.commit(); con.close()
            with patch.object(store, "DB", str(db_path)):
                store.init()
                self.assertEqual(store.balances(), {"SOL": 5.0, "HYPE": 5.0, "BTC": 0.01, "USD": 600.0})
                self.assertEqual(store.get("portfolio_reset_280"), "1")
                self.assertTrue((Path(tmp) / "paper.pre280-backup.sqlite3").exists())
                # Re-running init must not reset subsequent trading balances.
                store.put("bal_USD", 123.45)
                store.init()
                self.assertEqual(store.balances()["USD"], 123.45)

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


if __name__ == "__main__":
    unittest.main()
