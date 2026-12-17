import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import pandas as pd
import sys
from unittest.mock import MagicMock
sys.modules.setdefault("feedparser", MagicMock())

from app import store, market, engine, analysis


class MarketValidationTests(unittest.TestCase):
    def test_forming_candle_is_excluded(self):
        now = datetime.fromtimestamp(10_000 * 900 + 120, tz=timezone.utc)
        rows = [
            [10_000 * 900 - 900, 10, 11, 9, 10.5, 100],
            [10_000 * 900, 10.5, 12, 10, 11.5, 120],
        ]
        frame = market._to_frame(rows)
        result = market._closed_and_fresh(frame, "15m", now=now)
        self.assertEqual(len(result), 1)
        self.assertEqual(float(result.iloc[-1].close), 10.5)

    def test_stale_candles_are_rejected(self):
        now = datetime.fromtimestamp(20_000 * 900 + 8000, tz=timezone.utc)
        rows = [[20_000 * 900, 10, 11, 9, 10.5, 100]]
        frame = market._to_frame(rows)
        with self.assertRaisesRegex(RuntimeError, "defasados"):
            market._closed_and_fresh(frame, "15m", now=now)

    def test_invalid_ohlc_is_rejected(self):
        rows = [[10_000 * 900, 10, 9, 8, 10.5, 100]]
        with self.assertRaisesRegex(RuntimeError, "OHLCV inválido"):
            market._to_frame(rows)


class IndicatorTests(unittest.TestCase):
    def test_indicators_return_finite_values_with_sufficient_history(self):
        count = 80
        close = [100 + i * 0.2 + ((i % 5) - 2) * 0.1 for i in range(count)]
        data = pd.DataFrame({
            "open": close, "high": [v + 1 for v in close],
            "low": [v - 1 for v in close], "close": close,
            "volume": [1000 + (i % 7) * 10 for i in range(count)],
        })
        result = analysis.indicators(data)
        self.assertEqual(set(result), set(analysis.INDICATOR_COLUMNS))
        self.assertTrue(all(pd.notna(value) for value in result.values()))

    def test_insufficient_history_is_rejected(self):
        data = pd.DataFrame({"open": [1] * 20, "high": [2] * 20,
                             "low": [.5] * 20, "close": [1] * 20,
                             "volume": [100] * 20})
        with self.assertRaisesRegex(ValueError, "60 candles"):
            analysis.indicators(data)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = self.tmp.name + "/test.sqlite3"
        self.db_patch = patch.object(store, "DB", self.db_path)
        self.db_patch.start()
        store.init()

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def test_bot_close_does_not_sell_base_holdings(self):
        position_id = store.open_position("SOL", 1.0, 10.0, 9.0, 12.0, "test")
        self.assertTrue(position_id)
        self.assertAlmostEqual(store.balances()["SOL"], 1.0)
        self.assertTrue(store.close_position(position_id, 1.0, 11.0, "test close"))
        self.assertAlmostEqual(store.balances()["SOL"], 0.0)

    def test_partial_close_preserves_remaining_bot_quantity(self):
        position_id = store.open_position("HYPE", 1.0, 10.0, 9.0, 12.0, "test")
        self.assertTrue(store.close_position(position_id, 0.4, 11.0, "partial"))
        positions = list(store.open_positions())
        self.assertEqual(len(positions), 1)
        self.assertAlmostEqual(float(positions[0]["qty"]), 0.6)
        self.assertAlmostEqual(store.balances()["HYPE"], 19.68)


class StopMonitoringTests(unittest.TestCase):

    def test_winner_realizes_35_percent_at_one_r(self):
        frame = pd.DataFrame([{"time": pd.Timestamp.now(tz="UTC"), "open": 100.0,
                               "high": 111.0, "low": 99.5, "close": 110.0, "volume": 1.0}])
        frames = {asset: frame for asset in market.ASSETS}
        position = {"id": 8, "symbol": "SOL", "qty": 2.0, "entry_price": 100.0,
                    "stop": 90.0, "target": 120.0, "partial_taken": 0}
        with patch.object(engine, "market_snapshot", return_value=(frames, {})), \
             patch.object(engine, "open_positions", return_value=[position]), \
             patch.object(engine, "close_position", return_value=True) as close, \
             patch.object(engine, "update_position_management") as update, \
             patch.object(engine, "balances", return_value={"USD": 200, "SOL": 5, "HYPE": 5, "BTC": .01}), \
             patch.object(engine, "equity", return_value=1000), \
             patch.object(engine, "paused", return_value=True):
            engine.cycle()
        close.assert_called_once_with(8, 0.7, 110.0, "Realização parcial PAPER de 35% em +1R")
        update.assert_called_once_with(8, stop=100.0, partial_taken=1,
                                       last_managed_candle_at=frame.iloc[0].time.isoformat())

    def test_stop_wins_if_stop_and_target_touch_same_candle(self):
        frame = pd.DataFrame([{"time": pd.Timestamp.now(tz="UTC"), "open": 100.0,
                               "high": 120.0, "low": 80.0, "close": 105.0, "volume": 1.0}])
        frames = {asset: frame for asset in market.ASSETS}
        position = {"id": 7, "symbol": "SOL", "qty": 1.0, "stop": 90.0, "target": 110.0}
        with patch.object(engine, "market_snapshot", return_value=(frames, {})), \
             patch.object(engine, "open_positions", side_effect=[[position], []]), \
             patch.object(engine, "close_position", return_value=True) as close, \
             patch.object(engine, "balances", return_value={"USD": 200, "SOL": 5, "HYPE": 5, "BTC": .01}), \
             patch.object(engine, "equity", return_value=1000), \
             patch.object(engine, "paused", return_value=True):
            messages = engine.cycle()
        close.assert_called_once_with(7, 1.0, 90.0, "Saída PAPER: stop-loss tocado no candle fechado")
        self.assertTrue(any("stop-loss" in msg for msg in messages))


class AdaptiveStrategyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(store, "DB", self.tmp.name + "/adaptive.sqlite3")
        self.db_patch.start()
        store.init()

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def _frame(self, count=100, slope=0.15):
        close = [100 + i * slope + ((i % 4) - 1.5) * 0.05 for i in range(count)]
        return pd.DataFrame({
            "open": [v - 0.03 for v in close], "high": [v + 0.5 for v in close],
            "low": [v - 0.5 for v in close], "close": close,
            "volume": [1500.0] * count,
        })

    def test_adaptive_evaluation_returns_bounded_scores_and_long_only_decision(self):
        from app.strategy import evaluate, resample_4h
        frame = self._frame()
        hourly = self._frame(count=260)
        hourly.insert(0, "time", pd.date_range("2026-01-01", periods=260, freq="1h", tz="UTC"))
        four_hour = resample_4h(hourly)
        self.assertGreaterEqual(len(four_hour), 60)
        result = evaluate("SOL", frame, hourly, four_hour)
        self.assertGreaterEqual(result["score"], 0)
        self.assertLessEqual(result["score"], 100)
        self.assertIn(result["strategy"], {"TENDÊNCIA", "ROMPIMENTO", "REVERSÃO"})
        self.assertIsInstance(result["eligible"], bool)
        self.assertIn("score_parts", result)
        self.assertIn("score_gap", result)
        self.assertIn("trend_4h", result)

    def test_resample_4h_discards_incomplete_hour_groups(self):
        from app.strategy import resample_4h
        hourly = self._frame(count=240)
        hourly.insert(0, "time", pd.date_range("2026-01-01", periods=240, freq="1h", tz="UTC"))
        complete = resample_4h(hourly)
        incomplete = hourly.iloc[:-1].copy()
        with self.assertRaisesRegex(ValueError, "Histórico 4h insuficiente"):
            resample_4h(incomplete)
        self.assertGreaterEqual(len(complete), 60)

    def test_volume_scoring_is_strategy_specific_and_progressive(self):
        from app.strategy import _volume_points
        trend_levels = [(1.1, 10), (0.9, 7), (0.75, 4)]
        self.assertEqual(_volume_points(0.80, trend_levels), 4)
        self.assertEqual(_volume_points(0.95, trend_levels), 7)
        self.assertEqual(_volume_points(1.20, trend_levels), 10)

    def test_stop_updates_never_widen(self):
        position_id = store.open_position("SOL", 1.0, 10.0, 9.0, 12.0, "test")
        self.assertTrue(store.update_position_management(position_id, stop=9.5, partial_taken=1))
        self.assertTrue(store.update_position_management(position_id, stop=9.2))
        pos = list(store.open_positions())[0]
        self.assertAlmostEqual(float(pos["stop"]), 9.5)
        self.assertEqual(int(pos["partial_taken"]), 1)


class AdaptiveMonitoringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(store, "DB", self.tmp.name + "/monitoring.sqlite3")
        self.db_patch.start()
        store.init()

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def test_score_snapshot_is_deduplicated_per_asset_candle_and_strategy(self):
        result = {
            "asset": "HYPE", "score": 69, "strategy": "TENDÊNCIA", "regime": "ALTA",
            "score_gap": 6, "eligible": False, "pre_entry": True,
            "fast": {"vol_ratio": 0.83},
            "momentum": {"acceleration": 0.02},
            "bullish_divergence": False, "trend_1h": True, "trend_4h": True,
            "candle_time": "2026-12-15T15:00:00+00:00",
        }
        store.record_score_snapshot(result)
        store.record_score_snapshot(result)
        rows = store.score_history("HYPE", 10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(store.opportunity_events("HYPE", 10)), 1)
        self.assertEqual(int(rows[0]["score"]), 69)
        self.assertEqual(int(rows[0]["pre_entry"]), 1)

    def test_opportunity_lifecycle_records_only_state_transitions(self):
        base = {"asset": "HYPE", "strategy": "TENDÊNCIA", "regime": "ALTA",
                "score_gap": 15, "eligible": False, "pre_entry": True,
                "fast": {"vol_ratio": 0.8}, "momentum": {"acceleration": 0.01},
                "bullish_divergence": False, "trend_1h": True, "trend_4h": True,
                "blockers": ["MACD pendente"]}
        store.record_score_snapshot(dict(base, score=60, candle_time="2026-12-15T15:00:00+00:00"))
        store.record_score_snapshot(dict(base, score=64, candle_time="2026-12-15T15:15:00+00:00"))
        store.record_score_snapshot(dict(base, score=100, score_gap=0, eligible=True,
                                         pre_entry=False, blockers=[], candle_time="2026-12-15T15:30:00+00:00"))
        state = store.opportunity_status("HYPE")
        events = store.opportunity_events("HYPE", 10)
        self.assertEqual(state["status"], "ELEGÍVEL")
        self.assertEqual(len(events), 2)
        self.assertEqual([row["status"] for row in reversed(events)], ["PRÉ-ENTRADA", "ELEGÍVEL"])

    def test_score_statistics_count_near_and_threshold_opportunities(self):
        base = {
            "asset": "SOL", "strategy": "REVERSÃO", "regime": "BAIXA",
            "score_gap": 15, "eligible": False, "pre_entry": True,
            "fast": {"vol_ratio": 0.9}, "momentum": {"acceleration": 0.01},
            "bullish_divergence": False, "trend_1h": False, "trend_4h": False,
        }
        store.record_score_snapshot(dict(base, score=60, candle_time="2026-12-15T15:00:00+00:00"))
        store.record_score_snapshot(dict(base, score=75, score_gap=0, eligible=True,
                                          pre_entry=False, candle_time="2026-12-15T15:15:00+00:00"))
        stats = store.score_statistics()["SOL"]
        self.assertEqual(stats["samples"], 2)
        self.assertEqual(stats["near_entry"], 2)
        self.assertEqual(stats["threshold_hits"], 1)
        self.assertEqual(stats["eligible_samples"], 1)

    def test_high_correlation_reduces_new_position_risk_multiplier(self):
        from app.strategy import correlation_risk
        count = 100
        times = pd.date_range("2026-12-01", periods=count, freq="15min", tz="UTC")
        closes = [100.0]
        for i in range(1, count):
            closes.append(closes[-1] * (1 + (0.001 if i % 2 else -0.0005)))
        frame = pd.DataFrame({
            "time": times, "close": closes,
            "open": closes, "high": [v * 1.01 for v in closes],
            "low": [v * 0.99 for v in closes], "volume": [1000.0] * count,
        })
        multiplier, corr = correlation_risk("BTC", {"BTC": frame, "SOL": frame.copy()}, {"SOL"})
        self.assertEqual(multiplier, 0.5)
        self.assertGreater(corr["SOL"], 0.99)

    def test_momentum_state_is_finite_and_has_acceleration_flag(self):
        from app.strategy import _momentum_state
        frame = AdaptiveStrategyTests()._frame(count=100, slope=0.15)
        result = _momentum_state(frame, 1.0)
        self.assertTrue(pd.notna(result["acceleration"]))
        self.assertIsInstance(result["accelerating"], bool)

    def test_divergence_detector_returns_boolean(self):
        from app.strategy import _bullish_rsi_divergence
        frame = AdaptiveStrategyTests()._frame(count=100, slope=0.05)
        self.assertIsInstance(_bullish_rsi_divergence(frame), bool)


class TelegramMonitorTests(unittest.IsolatedAsyncioTestCase):
    def _load_bot_module(self):
        import importlib, sys, types
        telegram = types.ModuleType("telegram")
        telegram.Update = object
        telegram_ext = types.ModuleType("telegram.ext")
        telegram_ext.Application = object
        telegram_ext.CommandHandler = object
        telegram_ext.ContextTypes = object
        with patch.dict(sys.modules, {"telegram": telegram, "telegram.ext": telegram_ext}):
            return importlib.import_module("app.bot")

    async def _run_monitor(self, chat_id, messages):
        import tempfile
        from unittest.mock import AsyncMock
        from app import store
        bot = self._load_bot_module()
        tmp = tempfile.TemporaryDirectory()
        db_patch = patch.object(store, "DB", tmp.name + "/monitor.sqlite3")
        db_patch.start()
        store.init()
        context = type("Context", (), {})()
        context.bot = type("TelegramBot", (), {"send_message": AsyncMock()})()
        try:
            with patch.object(bot, "get", return_value=chat_id), \
                 patch.object(bot, "cycle", return_value=messages) as cycle_mock:
                await bot.monitor(context)
            return context.bot.send_message, cycle_mock
        finally:
            db_patch.stop()
            tmp.cleanup()

    async def test_monitor_runs_cycle_without_registered_chat_and_does_not_send(self):
        send_message, cycle_mock = await self._run_monitor("", ["Nenhuma operação PAPER."])
        cycle_mock.assert_called_once_with()
        send_message.assert_not_awaited()

    async def test_monitor_sends_operational_event_when_chat_is_registered(self):
        send_message, cycle_mock = await self._run_monitor("12345", ["COMPRA PAPER #1: SOL"])
        cycle_mock.assert_called_once_with()
        send_message.assert_awaited_once()
        self.assertEqual(send_message.await_args.kwargs["chat_id"], 12345)

class MarketSnapshotTests(unittest.TestCase):
    def test_snapshot_returns_assets_in_stable_order_and_isolates_failures(self):
        frame = pd.DataFrame([{"time": pd.Timestamp.now(tz="UTC"), "open": 1.0,
                               "high": 1.1, "low": 0.9, "close": 1.0, "volume": 10.0}])
        def fake_candles(asset, interval="15m", limit=250):
            if asset == "HYPE":
                raise RuntimeError("provider timeout")
            return frame.copy()
        with patch.object(market, "candles", side_effect=fake_candles):
            frames, errors = market.market_snapshot()
        self.assertEqual(tuple(frames), ("SOL", "BTC"))
        self.assertEqual(tuple(errors), ("HYPE",))
        self.assertIn("provider timeout", errors["HYPE"])


class NewsFetchTests(unittest.TestCase):
    def test_market_irrelevant_headlines_do_not_trigger_asset_veto(self):
        from app import news
        alerts = news.severe_news_alerts([
            ("New Zealand mayor faces conflict training after threat to journalist", "https://example.com/local"),
            ("Health facilities sanctioned over unauthorized insurance charges", "https://example.com/ghana"),
        ])
        self.assertEqual(alerts, {"SOL": [], "HYPE": [], "BTC": []})

    def test_asset_specific_crypto_exploit_remains_a_severe_veto(self):
        from app import news
        alerts = news.severe_news_alerts([
            ("Hyperliquid suffers security breach after protocol exploit", "https://example.com/hype"),
        ])
        self.assertEqual(len(alerts["HYPE"]), 1)
        self.assertEqual(alerts["SOL"], [])
        self.assertEqual(alerts["BTC"], [])

    def test_rss_fetch_uses_explicit_timeout(self):
        from app import news
        response = MagicMock()
        response.content = b"<rss></rss>"
        with patch.object(news.requests, "get", return_value=response) as request:
            news.headlines()
        self.assertEqual(request.call_args.kwargs["timeout"], (3, 5))


class CycleHealthTests(unittest.IsolatedAsyncioTestCase):
    async def _run_cycle(self, cycle_result, record_snapshot=False):
        import tempfile
        from unittest.mock import AsyncMock
        from app import store
        bot = TelegramMonitorTests()._load_bot_module()
        tmp = tempfile.TemporaryDirectory()
        db_patch = patch.object(store, "DB", tmp.name + "/cycle-health.sqlite3")
        db_patch.start()
        store.init()
        context = type("Context", (), {})()
        context.bot = type("TelegramBot", (), {"send_message": AsyncMock()})()

        def fake_cycle():
            if record_snapshot:
                store.record_score_snapshot({
                    "asset": "SOL", "score": 62, "strategy": "TENDÊNCIA",
                    "regime": "ALTA", "score_gap": 13, "eligible": False,
                    "pre_entry": True, "fast": {"vol_ratio": 0.9},
                    "momentum": {"acceleration": 0.01},
                    "bullish_divergence": False, "trend_1h": True,
                    "trend_4h": True, "candle_time": "2026-12-15T16:45:00+00:00",
                })
            return cycle_result

        try:
            with patch.object(bot, "get", return_value=""), patch.object(bot, "cycle", side_effect=fake_cycle):
                await bot.monitor(context)
            return store.get("last_cycle_status"), store.get("last_cycle_snapshot_count")
        finally:
            db_patch.stop()
            tmp.cleanup()

    async def test_monitor_marks_market_data_failures_as_degraded(self):
        status, _ = await self._run_cycle(["SOL: dados 4h indisponíveis (timeout)."])
        self.assertEqual(status, "DEGRADADO")

    async def test_monitor_records_success_and_snapshot_count(self):
        status, count = await self._run_cycle(["Nenhuma operação PAPER."], record_snapshot=True)
        self.assertEqual(status, "OK")
        self.assertEqual(count, "1")


if __name__ == "__main__":
    unittest.main()


class VolumeBaseline2116Tests(unittest.TestCase):
    def test_latest_volume_is_compared_to_previous_twenty_not_inclusive_window(self):
        count = 80
        close = [100.0 + i * 0.1 for i in range(count)]
        volume = [100.0] * (count - 1) + [1000.0]
        frame = pd.DataFrame({
            "open": close, "high": [v + 1 for v in close],
            "low": [v - 1 for v in close], "close": close,
            "volume": volume,
        })
        result = analysis.indicators(frame)
        self.assertAlmostEqual(result["vol_ratio"], 10.0, places=6)
