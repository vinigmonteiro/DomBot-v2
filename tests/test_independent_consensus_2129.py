from unittest.mock import patch

import pandas as pd
import pytest

from app import market, strategy

VENUES = ("hyperliquid", "binance", "coinbase")


def _frame(close):
    times = pd.date_range("2026-01-01", periods=70, freq="4h", tz="UTC")
    values = [float(close) + i * 0.01 for i in range(70)]
    return pd.DataFrame({
        "time": times,
        "open": [v - 0.01 for v in values],
        "high": [v + 0.05 for v in values],
        "low": [v - 0.05 for v in values],
        "close": values,
        "volume": [100.0] * 70,
    })


def _fake_result(asset, decision, confirm, structure, mode="SWING"):
    close = float(decision.close.iloc[-1])
    venue_index = int(round(close - 100.69))
    # Each venue's own evaluation produces a distinct score and eligibility.
    score = {0: 88, 1: 84, 2: 70}[venue_index]
    eligible = venue_index in {0, 1}
    regime = "BAIXA" if venue_index == 2 and getattr(_fake_result, "bearish_third", False) else (
        "ALTA" if venue_index == 0 else "LATERAL")
    return {
        "asset": asset, "fast": {"close": close, "rsi": 60 + venue_index, "atr": 1.0},
        "slow": {"close": close, "rsi": 55 + venue_index},
        "four": {"close": close, "rsi": 57 + venue_index},
        "candle_time": str(decision.time.iloc[-1]), "regime": regime,
        "strategy": "TENDÊNCIA", "score": score,
        "scores": {"TENDÊNCIA": score, "ROMPIMENTO": score - 10, "REVERSÃO": score - 20},
        "score_parts": {"TENDÊNCIA": {"estrutura EMA": score, "volume": 0}},
        "strategy_eligibility": {"TENDÊNCIA": eligible, "ROMPIMENTO": False, "REVERSÃO": False},
        "eligible": eligible, "reasons": [f"score {score}"], "blockers": [] if eligible else ["score baixo"],
        "breakout": False, "atr_pct": 1.0, "trend_4h": eligible, "trend_daily": eligible,
        "trend_weekly": False, "volume_ratio": 1.2 + venue_index,
        "momentum": {"histogram": 0.1 + venue_index, "acceleration": 0.2, "accelerating": eligible},
        "bullish_divergence": False,
    }


def setup_function():
    market._last_source_frames.clear()
    _fake_result.bearish_third = False


def _seed_source_frames():
    for interval in ("4h", "1d"):
        market._last_source_frames[("SOL", interval)] = {
            "hyperliquid": _frame(100.0),
            "binance": _frame(101.0),
            "coinbase": _frame(102.0),
        }


def test_indicators_are_evaluated_independently_and_two_of_three_can_reach_moderate_consensus():
    _seed_source_frames()
    with patch.object(strategy, "evaluate", side_effect=_fake_result) as evaluator:
        result = strategy.evaluate_equal_consensus("SOL", "4h", "1d", "4h", "SWING")

    assert evaluator.call_count == 3
    assert result["consensus_method"] == "independent_signal_equal_weight_vote"
    assert result["consensus_source_weights"] == {name: 1 / 3 for name in VENUES}
    assert result["consensus_level"] == "MODERADO"
    assert result["consensus_votes"] == 2
    assert result["score"] == 81  # mean(88, 84, 70) rounded
    assert result["eligible"] is True
    assert set(result["source_evaluations"]) == set(VENUES)


def test_moderate_consensus_is_blocked_when_third_source_is_bearish():
    _seed_source_frames()
    _fake_result.bearish_third = True
    with patch.object(strategy, "evaluate", side_effect=_fake_result):
        result = strategy.evaluate_equal_consensus("SOL", "4h", "1d", "4h", "SWING")
    assert result["consensus_level"] == "MODERADO"
    assert result["consensus_bearish_dissent"] is True
    assert result["eligible"] is False
    assert any("divergência baixista" in item for item in result["blockers"])


def test_moderate_consensus_needs_extra_score_margin():
    _seed_source_frames()
    original = _fake_result

    def lower_scores(asset, decision, confirm, structure, mode="SWING"):
        result = original(asset, decision, confirm, structure, mode)
        result["scores"]["TENDÊNCIA"] = {0: 80, 1: 78, 2: 70}[int(round(float(decision.close.iloc[-1]) - 100.69))]
        result["score_parts"]["TENDÊNCIA"]["estrutura EMA"] = result["scores"]["TENDÊNCIA"]
        return result

    with patch.object(strategy, "evaluate", side_effect=lower_scores):
        result = strategy.evaluate_equal_consensus("SOL", "4h", "1d", "4h", "SWING")
    assert result["consensus_votes"] == 2
    assert result["score"] < 80
    assert result["eligible"] is False


def test_equal_source_evaluator_requires_all_three_independent_frames():
    _seed_source_frames()
    del market._last_source_frames[("SOL", "4h")]["coinbase"]
    with pytest.raises(ValueError, match="incompletas"):
        strategy.evaluate_equal_consensus("SOL", "4h", "1d", "4h", "SWING")
