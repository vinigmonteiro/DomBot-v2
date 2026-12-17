from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pandas as pd
import pytest

from app import market


def _frame(close=100.0, volume_scale=1.0, periods=30):
    times = pd.date_range('2026-12-01', periods=periods, freq='1min', tz='UTC')
    closes = [close + i * 0.01 for i in range(periods)]
    return pd.DataFrame({
        'time': times,
        'open': [x - 0.01 for x in closes],
        'high': [x + 0.05 for x in closes],
        'low': [x - 0.05 for x in closes],
        'close': closes,
        'volume': [100.0 * volume_scale] * (periods - 1) + [200.0 * volume_scale],
    })


def setup_function():
    market._last_source_status.clear()
    market._last_source_frames.clear()


def test_three_source_consensus_uses_equal_median_ohlc_and_relative_volume():
    frames = {
        'hyperliquid': _frame(100.0, 1.0),
        'binance': _frame(100.1, 10.0),
        'coinbase': _frame(99.9, 100.0),
    }
    consensus, status = market._three_source_consensus(frames, 'SOL', '1m')
    assert status['source_weights'] == {'hyperliquid': 1/3, 'binance': 1/3, 'coinbase': 1/3}
    assert status['source_count'] == 3
    assert status['consensus_method'] == 'equal_weight_mean'
    assert consensus.iloc[-1].close == pytest.approx(100.29)
    assert consensus.iloc[-1].high == pytest.approx(100.44)  # highest venue extreme
    assert consensus.iloc[-1].low == pytest.approx(100.14)   # lowest venue extreme
    # Scaling raw venue volume does not change its relative-volume contribution.
    assert consensus.iloc[-1].volume == pytest.approx(200.0)


def test_any_timestamp_mismatch_blocks_consensus():
    frames = {'hyperliquid': _frame(), 'binance': _frame(), 'coinbase': _frame()}
    frames['coinbase'] = frames['coinbase'].iloc[:-1].copy()
    with pytest.raises(RuntimeError, match='timestamps desalinhados'):
        market._three_source_consensus(frames, 'SOL', '1m')


def test_any_pairwise_ohlc_divergence_above_limit_blocks_consensus():
    frames = {'hyperliquid': _frame(100), 'binance': _frame(100), 'coinbase': _frame(103)}
    with pytest.raises(RuntimeError, match='divergem até'):
        market._three_source_consensus(frames, 'SOL', '1m')


def test_candles_starts_all_three_fetches_before_waiting_for_any_result():
    barrier = Barrier(3)
    frames = _frame()
    def fetch(*args):
        barrier.wait(timeout=2)
        return frames.copy(), 'pair'
    with patch.object(market, '_hyperliquid_candles', side_effect=fetch), \
         patch.object(market, '_binance_candles', side_effect=fetch), \
         patch.object(market, '_coinbase_candles', side_effect=fetch):
        result = market.candles('SOL', '1m', 30)
    assert len(result) == 30
    assert market.source_health()['SOL_1m']['source_count'] == 3


def test_execution_quality_uses_all_three_books_and_equal_mid_consensus():
    books = {
        'hl': {'bid': 99.99, 'ask': 100.01, 'buy_depth_usd': 10000, 'sell_depth_usd': 10000, 'pair': 'HL'},
        'bn': {'bid': 100.09, 'ask': 100.11, 'buy_depth_usd': 10000, 'sell_depth_usd': 10000, 'pair': 'BN'},
        'cb': {'bid': 99.89, 'ask': 99.91, 'buy_depth_usd': 10000, 'sell_depth_usd': 10000, 'pair': 'CB'},
    }
    with patch.object(market, '_hyperliquid_book', return_value=books['hl']), \
         patch.object(market, '_binance_book', return_value=books['bn']), \
         patch.object(market, '_coinbase_book', return_value=books['cb']):
        result = market.execution_quality('SOL', 100)
    assert result['mid'] == pytest.approx(100.0)
    assert result['source_weights'] == {'hyperliquid': 1/3, 'binance': 1/3, 'coinbase': 1/3}
    assert result['consensus_method'] == 'equal_weight_mean_mid'
    assert result['equal_weight_ask'] == pytest.approx(100.01)
    assert result['equal_weight_bid'] == pytest.approx(99.99)
    assert result['paper_buy_price'] > result['equal_weight_ask']
    assert result['paper_sell_price'] < result['equal_weight_bid']
    assert set(result['sources']) == {'hyperliquid', 'binance', 'coinbase'}


def test_execution_quality_blocks_if_any_book_is_unavailable():
    with patch.object(market, '_hyperliquid_book', return_value={'bid': 99.99, 'ask': 100.01, 'buy_depth_usd': 10000, 'sell_depth_usd': 10000, 'pair': 'HL'}), \
         patch.object(market, '_binance_book', return_value={'bid': 99.99, 'ask': 100.01, 'buy_depth_usd': 10000, 'sell_depth_usd': 10000, 'pair': 'BN'}), \
         patch.object(market, '_coinbase_book', side_effect=RuntimeError('offline')):
        with pytest.raises(RuntimeError, match='as três fontes são obrigatórias'):
            market.execution_quality('SOL', 100)


def test_old_historical_spike_is_diagnostic_and_does_not_block_current_consensus():
    frames = {
        "hyperliquid": _frame(100),
        "binance": _frame(100),
        "coinbase": _frame(100),
    }
    # A historical candle differs materially, while the latest candle agrees.
    for field in ("open", "high", "low", "close"):
        frames["coinbase"].loc[5, field] = frames["coinbase"].loc[5, field] * 1.03
    consensus, status = market._three_source_consensus(frames, "SOL", "1m")
    assert len(consensus) == 30
    assert status["latest_max_pairwise_divergence_pct"] == pytest.approx(0.0)
    assert status["max_pairwise_divergence_pct"] > 1.0
    assert status["historical_divergence_is_diagnostic_only"] is True
