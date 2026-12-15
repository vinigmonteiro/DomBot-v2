"""Read-only market data adapters with closed-candle and freshness validation."""
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
import pandas as pd
import requests

HEADERS = {"User-Agent": "DomBot-Intelligence/2.0"}
COINBASE_URL = "https://api.exchange.coinbase.com"
HYPERLIQUID_URL = "https://api.hyperliquid.xyz/info"
GRANULARITY = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "6h": 21600, "1d": 86400}
ASSETS = ("SOL", "HYPE", "BTC")


def _to_frame(rows):
    if not rows:
        raise RuntimeError("A fonte de dados não retornou candles.")
    frame = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["time"] = pd.to_datetime(frame["time"], unit="s", utc=True, errors="coerce")
    frame = frame.dropna().sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if frame.empty:
        raise RuntimeError("Nenhum candle válido foi recebido.")
    valid = (
        (frame[["open", "high", "low", "close"]] > 0).all(axis=1)
        & (frame["volume"] >= 0)
        & (frame["high"] >= frame[["open", "close", "low"]].max(axis=1))
        & (frame["low"] <= frame[["open", "close", "high"]].min(axis=1))
    )
    frame = frame.loc[valid].reset_index(drop=True)
    if frame.empty:
        raise RuntimeError("Candles recebidos com OHLCV inválido.")
    return frame


def _closed_and_fresh(frame, interval="15m", now=None, max_age_intervals=2):
    seconds = GRANULARITY[interval]
    now = now or datetime.now(timezone.utc)
    now_ts = int(now.timestamp())
    current_bucket = (now_ts // seconds) * seconds
    # O candle que começa no bucket atual ainda está em formação.
    frame = frame.loc[frame.time < pd.to_datetime(current_bucket, unit="s", utc=True)].copy()
    if frame.empty:
        raise RuntimeError("Ainda não há candle fechado disponível.")
    latest_ts = int(frame.iloc[-1].time.timestamp())
    age = now_ts - (latest_ts + seconds)
    if age > seconds * max_age_intervals:
        raise RuntimeError(f"Dados defasados: último candle fechado tem {age}s de atraso.")
    return frame.reset_index(drop=True)


def _coinbase_candles(asset, interval="15m", limit=250):
    if interval not in GRANULARITY:
        raise ValueError(f"Intervalo não suportado pela Coinbase: {interval}")
    seconds = GRANULARITY[interval]
    end = int(datetime.now(timezone.utc).timestamp())
    start = end - seconds * min(int(limit) + 3, 300)
    response = requests.get(
        f"{COINBASE_URL}/products/{asset}-USD/candles",
        params={"granularity": seconds, "start": start, "end": end},
        headers=HEADERS, timeout=(5, 12),
    )
    response.raise_for_status()
    raw = response.json()
    rows = [[r[0], r[3], r[2], r[1], r[4], r[5]] for r in raw]
    return _closed_and_fresh(_to_frame(rows), interval).tail(limit).reset_index(drop=True)


def _hyperliquid_candles(interval="15m", limit=250):
    if interval not in GRANULARITY:
        raise ValueError(f"Intervalo não suportado pela Hyperliquid: {interval}")
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    seconds = GRANULARITY[interval]
    payload = {"type": "candleSnapshot", "req": {
        "coin": "HYPE", "interval": interval,
        "startTime": end_ms - (int(limit) + 3) * seconds * 1000,
        "endTime": end_ms,
    }}
    response = requests.post(HYPERLIQUID_URL, json=payload, headers=HEADERS, timeout=(5, 12))
    response.raise_for_status()
    raw = response.json()
    rows = [[int(r["t"] / 1000), r["o"], r["h"], r["l"], r["c"], r["v"]] for r in raw]
    return _closed_and_fresh(_to_frame(rows), interval).tail(limit).reset_index(drop=True)


def candles(asset, interval="15m", limit=250):
    asset = asset.upper()
    if asset in ("SOL", "BTC"):
        return _coinbase_candles(asset, interval, limit)
    if asset == "HYPE":
        return _hyperliquid_candles(interval, limit)
    raise ValueError(f"Ativo não suportado: {asset}")


def market_snapshot(interval="15m", limit=250):
    """Fetch assets concurrently and return validated frames plus per-asset errors."""
    frames, errors = {}, {}
    with ThreadPoolExecutor(max_workers=len(ASSETS), thread_name_prefix="market") as pool:
        futures = {
            pool.submit(candles, asset, interval=interval, limit=limit): asset
            for asset in ASSETS
        }
        for future in as_completed(futures):
            asset = futures[future]
            try:
                frames[asset] = future.result()
            except Exception as exc:
                errors[asset] = f"{type(exc).__name__}: {exc}"
    # Keep deterministic ordering for reports, logs and tests.
    return ({asset: frames[asset] for asset in ASSETS if asset in frames},
            {asset: errors[asset] for asset in ASSETS if asset in errors})


def prices():
    frames, errors = market_snapshot(interval="15m", limit=3)
    latest = {asset: float(frame.iloc[-1].close) for asset, frame in frames.items()}
    if errors:
        raise RuntimeError("Falha ao consultar preços: " + " | ".join(f"{a}: {e}" for a, e in errors.items()))
    return latest
