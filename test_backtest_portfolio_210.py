import unittest
from app.backtest import _simulate_portfolio


class PortfolioReplay210Tests(unittest.TestCase):
    def _trade(self, entry_time, exit_time, entry=100.0, pnl=2.0, risk=5.0):
        return {"entry_time": entry_time, "exit_time": exit_time, "entry": entry,
                "pnl_per_unit": pnl, "initial_risk_per_unit": risk}

    def test_shared_cash_and_risk_limits_reject_excess_entries(self):
        trades = {
            "SOL": [self._trade("2026-01-01T00:00:00Z", "2026-01-01T02:00:00Z")],
            "HYPE": [self._trade("2026-01-01T00:30:00Z", "2026-01-01T01:30:00Z")],
            "BTC": [self._trade("2026-01-01T01:00:00Z", "2026-01-01T03:00:00Z")],
        }
        result = _simulate_portfolio(
            trades, initial_cash=1000, initial_holdings={},
            risk_fraction=0.10, allocation_fraction=0.15,
            aggregate_risk_fraction=0.05, max_positions=2,
        )
        self.assertEqual(result["accepted_trades"], 2)
        self.assertEqual(result["rejected_trades"], 1)
        self.assertEqual(result["open_at_end"], 0)
        self.assertGreater(result["ending_equity"], result["starting_equity"])

    def test_aggregate_risk_argument_no_longer_caps_concurrent_positions(self):
        trades = {
            "SOL": [self._trade("2026-01-01T00:00:00Z", "2026-01-01T03:00:00Z", entry=100.0, risk=100.0)],
            "HYPE": [self._trade("2026-01-01T00:30:00Z", "2026-01-01T03:30:00Z", entry=100.0, risk=100.0)],
        }
        result = _simulate_portfolio(
            trades, initial_cash=1000, initial_holdings={},
            risk_fraction=0.10, allocation_fraction=0.15,
            aggregate_risk_fraction=0.01, max_positions=5,
        )
        self.assertEqual(result["accepted_trades"], 2)

    def test_initial_inventory_is_marked_into_starting_equity(self):
        result = _simulate_portfolio({}, initial_cash=600,
                                     initial_holdings={"SOL": 5},
                                     initial_prices={"SOL": 50}, max_positions=5)
        self.assertEqual(result["starting_equity"], 850)
        self.assertEqual(result["ending_equity"], 850)


if __name__ == "__main__":
    unittest.main()
