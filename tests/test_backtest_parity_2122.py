import unittest
import numpy as np
import pandas as pd
from app.backtest import _simulate_portfolio


class BacktestParity2122Tests(unittest.TestCase):
    def _frame(self, times, close):
        close = np.asarray(close, dtype=float)
        return pd.DataFrame({
            "time": times, "open": close, "high": close * 1.01,
            "low": close * 0.99, "close": close, "volume": np.full(len(close), 1000.0),
        })

    def test_default_starting_wallet_matches_paper_2110_base(self):
        times = pd.date_range("2026-01-01", periods=2, freq="4h", tz="UTC")
        hype = self._frame(times, [60, 61])
        result = _simulate_portfolio({}, initial_prices={"HYPE": 60}, frames_by_asset={"HYPE": hype})
        self.assertEqual(result["initial_cash"], 500.0)
        self.assertEqual(result["initial_holdings"], {"SOL": 0.0, "HYPE": 19.08, "BTC": 0.0})
        self.assertAlmostEqual(result["starting_equity"], 1644.8)

    def test_open_at_sample_end_is_marked_not_counted_as_realized_close(self):
        times = pd.date_range("2026-01-01", periods=2, freq="4h", tz="UTC")
        frame = self._frame(times, [100, 110])
        trades = {"SOL": [{
            "entry_time": str(times[0]), "exit_time": str(times[1]),
            "entry": 100.0, "exit": 110.0, "pnl_per_unit": 9.0,
            "initial_risk_per_unit": 5.0, "reason": "FIM_DA_AMOSTRA",
        }]}
        result = _simulate_portfolio(
            trades, initial_cash=10000, initial_holdings={},
            initial_prices={"SOL": 100}, frames_by_asset={"SOL": frame},
        )
        self.assertEqual(result["open_at_end"], 1)
        self.assertEqual(result["realized_pnl"], 0.0)
        self.assertGreater(result["unrealized_pnl"], 0.0)

    def test_portfolio_replay_applies_live_correlation_multiplier(self):
        times = pd.date_range("2026-01-01", periods=100, freq="4h", tz="UTC")
        values = np.linspace(100, 150, len(times))
        sol = self._frame(times, values)
        hype = self._frame(times, values * 0.5)
        entry = times[-1]
        trades = {
            "SOL": [{"entry_time": str(entry), "exit_time": str(entry + pd.Timedelta(hours=4)),
                     "entry": 100.0, "exit": 100.0, "pnl_per_unit": -1.0,
                     "initial_risk_per_unit": 1.0, "reason": "STOP"}],
            "HYPE": [{"entry_time": str(entry + pd.Timedelta(minutes=1)),
                      "exit_time": str(entry + pd.Timedelta(hours=8)),
                      "entry": 50.0, "exit": 50.0, "pnl_per_unit": -1.0,
                      "initial_risk_per_unit": 1.0, "reason": "STOP"}],
        }
        result = _simulate_portfolio(
            trades, initial_cash=10000, initial_holdings={},
            initial_prices={"SOL": 100, "HYPE": 50},
            frames_by_asset={"SOL": sol, "HYPE": hype},
        )
        hype_entry = next(x for x in result["accepted"] if x["asset"] == "HYPE") if "accepted" in result else None
        # The accepted list is intentionally represented in the result for auditability.
        self.assertIsNotNone(hype_entry)
        self.assertEqual(hype_entry["correlation_multiplier"], 0.5)


if __name__ == "__main__":
    unittest.main()
