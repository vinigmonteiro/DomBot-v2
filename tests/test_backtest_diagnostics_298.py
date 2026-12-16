import unittest
from app.backtest import trade_diagnostics


class TradeDiagnostics298Tests(unittest.TestCase):
    def test_groups_by_score_rsi_regime_exit_and_market_context(self):
        trades = [
            {"pnl_per_unit": 2.0, "score": 82, "rsi": 55, "regime": "ALTA",
             "setup": "TENDÊNCIA", "reason": "TARGET", "atr_pct": 1.2,
             "volume_ratio": 1.4, "entry_hour_brt": 10},
            {"pnl_per_unit": -1.0, "score": 76, "rsi": 72, "regime": "LATERAL",
             "setup": "ROMPIMENTO", "reason": "STOP", "atr_pct": 2.5,
             "volume_ratio": 0.8, "entry_hour_brt": 20},
        ]
        result = trade_diagnostics(trades)
        self.assertEqual(sum(x["trades"] for x in result["score"]), 2)
        self.assertEqual(sum(x["trades"] for x in result["exit_reason"]), 2)
        self.assertEqual({x["group"] for x in result["regime"]}, {"ALTA", "LATERAL"})
        self.assertEqual({x["group"] for x in result["entry_hour_brt"]}, {"06-11h", "18-23h"})

    def test_empty_trade_list_returns_empty_groups(self):
        result = trade_diagnostics([])
        self.assertTrue(all(values == [] for values in result.values()))


if __name__ == "__main__":
    unittest.main()
