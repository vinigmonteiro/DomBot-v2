import unittest
import numpy as np
import pandas as pd
from app.backtest import _metrics, _simulate_portfolio


class BacktestAccounting2123Tests(unittest.TestCase):
    def frame(self, times, closes):
        closes = np.asarray(closes, dtype=float)
        return pd.DataFrame({
            "time": times, "open": closes, "high": closes * 1.01,
            "low": closes * 0.99, "close": closes,
            "volume": np.full(len(closes), 1000.0),
        })

    def test_inventory_uses_earliest_timestamp_not_first_input_row(self):
        times = pd.date_range("2026-01-01", periods=3, freq="4h", tz="UTC")
        # Deliberately reverse provider order. Earliest close is 50, not 90.
        hype = self.frame(times[::-1], [90, 70, 50])
        result = _simulate_portfolio(
            {}, initial_cash=100, initial_holdings={"HYPE": 2},
            frames_by_asset={"HYPE": hype},
        )
        self.assertAlmostEqual(result["starting_equity"], 200.0)
        self.assertAlmostEqual(result["initial_inventory_marks"]["HYPE"]["price"], 50.0)
        self.assertAlmostEqual(result["ending_inventory_marks"]["HYPE"]["price"], 90.0)
        self.assertAlmostEqual(result["inventory_market_change"], 80.0)
        self.assertAlmostEqual(result["reconciliation_residual"], 0.0, places=7)

    def test_open_trade_excluded_from_closed_trade_statistics(self):
        stats = _metrics([
            {"reason": "STOP", "pnl_per_unit": -2.0, "pnl_r": -1.0},
            {"reason": "FIM_DA_AMOSTRA", "is_open_at_end": True,
             "pnl_per_unit": 10.0, "unrealized_pnl_per_unit": 10.0, "pnl_r": 2.0},
        ])
        self.assertEqual(stats["trades"], 1)
        self.assertEqual(stats["losses"], 1)
        self.assertEqual(stats["open_trades"], 1)
        self.assertAlmostEqual(stats["net_pnl_per_unit"], -2.0)
        self.assertAlmostEqual(stats["open_unrealized_pnl_per_unit"], 10.0)

    def test_partial_proceeds_and_final_exit_reconcile(self):
        times = pd.date_range("2026-01-01", periods=3, freq="4h", tz="UTC")
        sol = self.frame(times, [100, 110, 115])
        trade = {
            "entry_time": str(times[0]), "exit_time": str(times[-1]),
            "entry": 100.0, "exit": 115.0, "initial_risk_per_unit": 10.0,
            "reason": "TARGET", "is_open_at_end": False,
            "partial_taken": True, "partial_fraction": 0.35,
            "partial_exit": 110.0, "partial_exit_time": str(times[1]),
        }
        result = _simulate_portfolio(
            {"SOL": [trade]}, initial_cash=10000, initial_holdings={},
            initial_prices={"SOL": 100}, frames_by_asset={"SOL": sol},
        )
        self.assertEqual(result["open_at_end"], 0)
        self.assertGreater(result["realized_pnl"], 0)
        self.assertAlmostEqual(result["unrealized_pnl"], 0.0)
        self.assertAlmostEqual(result["reconciliation_residual"], 0.0, places=6)

    def test_partial_proceeds_and_remaining_open_quantity_reconcile(self):
        times = pd.date_range("2026-01-01", periods=3, freq="4h", tz="UTC")
        sol = self.frame(times, [100, 110, 120])
        trade = {
            "entry_time": str(times[0]), "exit_time": str(times[-1]),
            "entry": 100.0, "exit": 120.0, "initial_risk_per_unit": 10.0,
            "reason": "FIM_DA_AMOSTRA", "is_open_at_end": True,
            "partial_taken": True, "partial_fraction": 0.35,
            "partial_exit": 110.0, "partial_exit_time": str(times[1]),
        }
        result = _simulate_portfolio(
            {"SOL": [trade]}, initial_cash=10000, initial_holdings={},
            initial_prices={"SOL": 100}, frames_by_asset={"SOL": sol},
        )
        self.assertEqual(result["open_at_end"], 1)
        self.assertGreater(result["realized_pnl"], 0)
        self.assertGreater(result["unrealized_pnl"], 0)
        self.assertAlmostEqual(result["reconciliation_residual"], 0.0, places=6)


if __name__ == "__main__":
    unittest.main()
