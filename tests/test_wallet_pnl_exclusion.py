import tempfile
import unittest
from unittest.mock import patch

from app import store


class WalletPnlExclusionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(store, "DB", self.tmp.name + "/state.sqlite3")
        self.patch.start()
        store.init()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_initial_wallet_sale_changes_cash_but_not_trading_pnl(self):
        store.put("bal_BTC", 0.01)
        self.assertTrue(store.sell_wallet_inventory(
            "BTC", 0.01, 44023.0, "initial wallet liquidation"
        ))
        realized, unrealized = store.performance(
            {"SOL": 55.0, "HYPE": 63.0, "BTC": 44000.0}
        )
        self.assertAlmostEqual(realized, 0.0)
        self.assertAlmostEqual(unrealized, 0.0)

        proceeds, fees = store.wallet_liquidation_summary()
        gross = 0.01 * 44023.0
        self.assertAlmostEqual(proceeds, gross * (1 - store.FEE))
        self.assertAlmostEqual(fees, gross * store.FEE)

        by_strategy = store.strategy_performance(
            {"SOL": 55.0, "HYPE": 63.0, "BTC": 44000.0}
        )
        self.assertAlmostEqual(by_strategy["WALLET"]["realized"], 0.0)

    def test_initial_hype_inventory_uses_average_cost_basis(self):
        self.assertAlmostEqual(store.balances()["HYPE"], 19.08)
        self.assertTrue(store.sell_wallet_inventory("HYPE", 2.0, 50.0, "HYPE wallet sale"))
        pnl, basis = store.wallet_realized_pnl_summary()
        expected_basis = 2.0 * 37.89
        expected_pnl = 2.0 * 50.0 - (2.0 * 50.0 * store.FEE) - expected_basis
        self.assertAlmostEqual(basis, expected_basis, places=6)
        self.assertAlmostEqual(pnl, expected_pnl, places=6)
        self.assertAlmostEqual(float(store.get("wallet_cost_qty_HYPE")), 17.08, places=6)

    def test_bot_position_realized_pnl_is_still_counted(self):
        position_id = store.open_position(
            "SOL", 1.0, 100.0, 90.0, 120.0, "bot entry"
        )
        self.assertTrue(position_id)
        self.assertTrue(store.close_position(position_id, 1.0, 110.0, "bot exit"))
        realized, _ = store.performance(
            {"SOL": 110.0, "HYPE": 63.0, "BTC": 44000.0}
        )
        self.assertGreater(realized, 0.0)


if __name__ == "__main__":
    unittest.main()
