import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pandas as pd
import pytest

from app import market


def _frame(asset_prices):
    now = pd.Timestamp(datetime.now(timezone.utc).replace(second=0, microsecond=0))
    return {
        asset: pd.DataFrame([{
            "time": now, "open": price, "high": price, "low": price,
            "close": price, "volume": 100.0,
        }])
        for asset, price in asset_prices.items()
    }


def test_prices_reuses_one_fresh_shared_minute_snapshot():
    cached = {
        "SOL": {"status": "OK", "consensus_method": "equal_weight_mean", "price": 100, "read_at": datetime.now(timezone.utc).isoformat()},
        "HYPE": {"status": "OK", "consensus_method": "equal_weight_mean", "price": 20, "read_at": datetime.now(timezone.utc).isoformat()},
        "BTC": {"status": "OK", "consensus_method": "equal_weight_mean", "price": 50000, "read_at": datetime.now(timezone.utc).isoformat()},
    }
    with patch("app.store.get", side_effect=lambda key, default="{}": json.dumps(cached[key.split("minute_market_")[1]]) if key.startswith("minute_market_") else default), \
         patch.object(market, "market_snapshot") as snapshot:
        result = market.prices()
    assert result == {"SOL": 100.0, "HYPE": 20.0, "BTC": 50000.0}
    snapshot.assert_not_called()


def test_prices_refreshes_stale_snapshot_from_one_minute_candles():
    stale = datetime.now(timezone.utc) - timedelta(minutes=10)
    cache = {a: json.dumps({"status": "OK", "price": 1, "read_at": stale.isoformat()}) for a in market.ASSETS}
    frames = _frame({"SOL": 101, "HYPE": 21, "BTC": 51000})
    writes = {}
    with patch("app.store.get", side_effect=lambda key, default="{}": cache.get(key, default)), \
         patch("app.store.put", side_effect=lambda key, value: writes.__setitem__(key, value)), \
         patch.object(market, "market_snapshot", return_value=(frames, {})) as snapshot, \
         patch.object(market, "source_health", return_value={f"{a}_1m": {"status": "OK", "consensus_method": "equal_weight_mean", "source_weights": {"hyperliquid": 1/3, "binance": 1/3, "coinbase": 1/3}} for a in market.ASSETS}):
        result = market.prices()
    snapshot.assert_called_once_with(interval="1m", limit=3)
    assert result == {"SOL": 101.0, "HYPE": 21.0, "BTC": 51000.0}
    assert all(f"minute_market_{a}" in writes for a in market.ASSETS)


def test_prices_never_returns_stale_cache_when_refresh_fails():
    stale = datetime.now(timezone.utc) - timedelta(minutes=10)
    cache = {a: json.dumps({"status": "OK", "price": 1, "read_at": stale.isoformat()}) for a in market.ASSETS}
    with patch("app.store.get", side_effect=lambda key, default="{}": cache.get(key, default)), \
         patch.object(market, "market_snapshot", return_value=({}, {"SOL": "feed failed", "HYPE": "feed failed", "BTC": "feed failed"})):
        with pytest.raises(RuntimeError, match="cotação vencida não será reutilizada"):
            market.prices()


def test_prices_invalidates_fresh_legacy_snapshot_without_equal_consensus_marker():
    cache = {a: json.dumps({"status": "OK", "price": 1, "read_at": datetime.now(timezone.utc).isoformat()}) for a in market.ASSETS}
    frames = _frame({"SOL": 101, "HYPE": 21, "BTC": 51000})
    writes = {}
    source = {f"{a}_1m": {"status": "OK", "consensus_method": "equal_weight_mean", "source_weights": {"hyperliquid": 1/3, "binance": 1/3, "coinbase": 1/3}} for a in market.ASSETS}
    with patch("app.store.get", side_effect=lambda key, default="{}": cache.get(key, default)), \
         patch("app.store.put", side_effect=lambda key, value: writes.__setitem__(key, value)), \
         patch.object(market, "market_snapshot", return_value=(frames, {})) as snapshot, \
         patch.object(market, "source_health", return_value=source):
        result = market.prices()
    snapshot.assert_called_once_with(interval="1m", limit=3)
    assert result == {"SOL": 101.0, "HYPE": 21.0, "BTC": 51000.0}
    for asset in market.ASSETS:
        assert json.loads(writes[f"minute_market_{asset}"])["consensus_method"] == "equal_weight_mean"
