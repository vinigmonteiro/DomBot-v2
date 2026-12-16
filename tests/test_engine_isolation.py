import unittest
from unittest.mock import patch
import pandas as pd

from app import engine


class EngineIsolationTests(unittest.TestCase):
    def _frame(self):
        return pd.DataFrame([{"time": pd.Timestamp("2026-12-15T15:00:00Z"), "open": 100,
                              "high": 101, "low": 99, "close": 100, "volume": 1000}])

    def _result(self, asset):
        return {"asset": asset, "score": 40, "regime": "LATERAL", "strategy": "OBSERVAÇÃO",
                "reasons": ["teste"], "eligible": False, "fast": {"close": 100, "atr": 1}}

    def test_failed_sol_does_not_prevent_healthy_asset_snapshots(self):
        healthy = {"HYPE": self._frame(), "BTC": self._frame()}
        errors = {"SOL": "divergência 5.1%"}
        with patch.object(engine, "market_snapshot", side_effect=[(healthy, errors), (healthy, errors), (healthy, errors)]), \
             patch.object(engine, "resample_4h", side_effect=lambda f: f), \
             patch.object(engine, "collect_macro", return_value={"items": [], "risk_multiplier": 0.75,
                   "checked_at": "2026-12-15T15:00:00+00:00", "sources_ok": 4, "sources_total": 5,
                   "risk_state": "CAUTELA", "status": "PARCIAL", "errors": ["GDELT timeout"]}), \
             patch("app.store.record_macro_events"), \
             patch.object(engine, "evaluate", side_effect=lambda a, *_, **__: self._result(a)), \
             patch.object(engine, "record_score_snapshot") as snapshot, \
             patch.object(engine, "open_positions", return_value=[]), \
             patch.object(engine, "paused", return_value=False):
            notes = engine.cycle()
        self.assertEqual(snapshot.call_count, 4)
        saved_assets = {snapshot.call_args_list[i].args[0]["asset"] for i in range(4)}
        self.assertEqual(saved_assets, {"HYPE", "BTC"})
        saved_modes = {snapshot.call_args_list[i].args[0]["strategy_mode"] for i in range(4)}
        self.assertEqual(saved_modes, {"DAY", "SWING"})
        self.assertTrue(any("Ciclo parcial: 2/3" in n for n in notes))
        self.assertTrue(any("Novas entradas bloqueadas" in n for n in notes))

    def test_healthy_assets_can_open_paper_positions_when_sol_feed_fails(self):
        from datetime import datetime, timezone, timedelta
        healthy = {"HYPE": self._frame(), "BTC": self._frame()}
        errors = {"SOL": "divergência 5.1%"}
        macro = {"items": [], "risk_multiplier": 0.75, "checked_at": "2026-12-15T15:00:00+00:00",
                 "sources_ok": 4, "sources_total": 5, "risk_state": "CAUTELA", "status": "PARCIAL", "errors": ["GDELT timeout"]}
        def eligible(asset, *_, **__):
            return {"asset": asset, "score": 90, "regime": "ALTA", "strategy": "TENDÊNCIA",
                    "reasons": ["setup confirmado"], "eligible": True,
                    "fast": {"close": 100.0, "atr": 1.0}}
        with patch.object(engine, "market_snapshot", side_effect=[(healthy, errors), (healthy, errors), (healthy, errors)]), \
             patch.object(engine, "resample_4h", side_effect=lambda f: f), \
             patch.object(engine, "collect_macro", return_value=macro), \
             patch("app.store.record_macro_events"), patch.object(engine, "put"), \
             patch.object(engine, "evaluate", side_effect=eligible), \
             patch.object(engine, "record_score_snapshot"), \
             patch.object(engine, "get", side_effect=lambda key, default="": ("100" if key == "last_valid_price_SOL" else (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat() if key == "last_valid_price_SOL_at" else default)), \
             patch.object(engine, "balances", return_value={"USD": 200, "SOL": 5, "HYPE": 5, "BTC": .01}), \
             patch.object(engine, "open_positions", return_value=[]), \
             patch.object(engine, "open_position", return_value=123) as open_pos, \
             patch.object(engine, "execution_quality", return_value={"paper_buy_price": 100.1, "spread_bps": 5.0, "estimated_slippage_bps": 2.5, "top_level_depth_usd": 1000.0}), \
             patch.object(engine, "correlation_risk", return_value=(1.0, {})), \
             patch.object(engine, "severe_news_alerts", return_value={"SOL": [], "HYPE": [], "BTC": []}), \
             patch.object(engine, "paused", return_value=False):
            notes = engine.cycle()
        opened_assets = [call.args[0] for call in open_pos.call_args_list]
        self.assertEqual(opened_assets, ["HYPE", "BTC"], notes)
        self.assertFalse(any(call.args[0] == "SOL" for call in open_pos.call_args_list))
        self.assertTrue(any("Ciclo parcial: 2/3" in note for note in notes))


if __name__ == "__main__":
    unittest.main()
