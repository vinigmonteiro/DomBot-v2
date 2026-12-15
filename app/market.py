"""Public market-data adapters for DomBot Intelligence.

SOL/BTC: Coinbase Exchange public candles (USD pairs).
HYPE: Hyperliquid public candleSnapshot endpoint.
This module is read-only; it never submits orders.
"""
from datetime import datetime, timezone

import pandas as pd
import requests

HEADERS = {"User-Agent": "DomBot-Intelligence/1.0"}
COINBASE_URL = "https://api.exchange.coinbase.com"
HYPERLIQUID_URL = "https://api.hyperliquid.xyz/info"

_GRANULARITY = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "6h": 21600,
    "1d": 86400,
}


def _to_frame(rows):
    """Build a normalized OHLCV DataFrame; input timestamps are seconds."""
    if not rows:
        raise RuntimeError("A fonte de dados não retornou candles.")

    frame = pd.DataFrame(
        rows,
        columns=["time", "open", "high", "low", "close", "volume"],
    )
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame["time"] = pd.to_datetime(frame["time"], unit="s", utc=True)
    frame = frame.dropna().sort_values("time").reset_index(drop=True)

    if frame.empty:
        raise RuntimeError("Candles recebidos, mas nenhum registro válido foi encontrado.")
    return frame


def _coinbase_candles(asset, interval="15m", limit=250):
    """Fetch SOL-USD or BTC-USD candles from Coinbase Exchange."""
    if interval not in _GRANULARITY:
        raise ValueError(f"Intervalo não suportado pela Coinbase: {interval}")

    product = f"{asset}-USD"
    granularity = _GRANULARITY[interval]
    end = int(datetime.now(timezone.utc).timestamp())
    start = end - granularity * min(int(limit), 300)

    response = requests.get(
        f"{COINBASE_URL}/products/{product}/candles",
        params={
            "granularity": granularity,
            "start": start,
            "end": end,
        },
        headers=HEADERS,
        timeout=20,
    )
    response.raise_for_status()

    # Coinbase format: [time, low, high, open, close, volume]
    raw = response.json()
    rows = [
        [item[0], item[3], item[2], item[1], item[4], item[5]]
        for item in raw
    ]
    return _to_frame(rows).tail(limit).reset_index(drop=True)


def _hyperliquid_candles(interval="15m", limit=250):
    """Fetch HYPE candles from Hyperliquid public info endpoint."""
    if interval != "15m":
        raise ValueError("Nesta versão, HYPE está configurado para candles de 15m.")

    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - int(limit) * 15 * 60 * 1000

    payload = {
        "type": "candleSnapshot",
        "req": {
            "coin": "HYPE",
            "interval": interval,
            "startTime": start_ms,
            "endTime": end_ms,
        },
    }

    response = requests.post(
        HYPERLIQUID_URL,
        json=payload,
        headers=HEADERS,
        timeout=20,
    )
    response.raise_for_status()

    raw = response.json()
    rows = [
        [
            int(item["t"] / 1000),
            item["o"],
            item["h"],
            item["l"],
            item["c"],
            item["v"],
        ]
        for item in raw
    ]
    return _to_frame(rows).tail(limit).reset_index(drop=True)


def candles(asset, interval="15m", limit=250):
    """Return normalized candles for SOL, BTC or HYPE."""
    asset = asset.upper()
    if asset in ("SOL", "BTC"):
        return _coinbase_candles(asset, interval, limit)
    if asset == "HYPE":
        return _hyperliquid_candles(interval, limit)
    raise ValueError(f"Ativo não suportado: {asset}")


def prices():
    """Return latest close for all portfolio assets or raise a useful error."""
    latest = {}
    errors = []

    for asset in ("SOL", "HYPE", "BTC"):
        try:
            data = candles(asset, interval="15m", limit=3)
            if data.empty:
                raise RuntimeError("sem candles")
            latest[asset] = float(data.iloc[-1]["close"])
        except Exception as exc:
            errors.append(f"{asset}: {type(exc).__name__}: {exc}")

    if errors:
        raise RuntimeError("Falha ao consultar preços: " + " | ".join(errors))
    return latest
