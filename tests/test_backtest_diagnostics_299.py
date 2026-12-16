import math
import unittest
from app.backtest import trade_diagnostics, _metrics


class TradeDiagnostics299Tests(unittest.TestCase):
    def test_rsi_counterfactual_is_diagnostic_and_separates_trades(self):
        trades = [
            {"pnl_per_unit": 2.0, "pnl_r": 1.0, "rsi": 55},
            {"pnl_per_unit": -1.0, "pnl_r": -0.5, "rsi": 72},
        ]
        result = trade_diagnostics(trades)["rsi_penalty_test"]
        self.assertEqual(result["retained"]["trades"], 1)
        self.assertEqual(result["excluded"]["trades"], 1)
        self.assertEqual(result["retained"]["net_pnl_per_unit"], 2.0)
        self.assertIn("não aplicado", result["rule"])

    def test_metrics_include_r_and_excursion_aggregates(self):
        trades = [
            {"pnl_per_unit": 2.0, "pnl_r": 1.0, "mfe_r": 1.5,
             "mae_r": 0.25, "stop_distance_atr": 2.0},
            {"pnl_per_unit": -1.0, "pnl_r": -0.5, "mfe_r": 0.5,
             "mae_r": 1.0, "stop_distance_atr": 2.8},
        ]
        result = _metrics(trades)
        self.assertAlmostEqual(result["net_r"], 0.5)
        self.assertAlmostEqual(result["avg_r"], 0.25)
        self.assertAlmostEqual(result["avg_mfe_r"], 1.0)
        self.assertAlmostEqual(result["avg_mae_r"], 0.625)
        self.assertAlmostEqual(result["avg_stop_distance_atr"], 2.4)
        self.assertIn("max_drawdown_r", result)


if __name__ == "__main__":
    unittest.main()
