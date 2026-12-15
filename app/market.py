"""Single-source, read-only Hyperliquid SPOT market data adapter.

The bot uses spot pairs quoted in USDC for SOL, HYPE and BTC. Pair identifiers
are resolved dynamically from spotMeta; numeric @indices are never hard-coded.
Only closed, fresh and structurally valid OHLCV candles are returned.
"""
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
import time

import pandas as pd
import requests

HEADERS = {"User-Agent": "DomBot-Intelligence/2.3.4-paper", "Content-Type": "application/json"}
HYPERLIQUID_URL = "https://api.hyperliquid.xyz/info"
MARKET_PROVIDER = "Hyperliquid Spot (pares USDC)"
GRANULARITY = {"1m": 60, "3m": 180, "5m": 300, "15m": 900,
               "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400,
               "8h": 28800, "12h": 43200, "1d": 86400}
ASSETS = ("SOL", "HYPE", "BTC")
ASSET_TOKEN_ALIASES = {
    "SOL": {"SOL", "USOL"},
    "HYPE": {"HYPE"},
    "BTC": {"BTC", "UBTC"},
}
SPOT_META_TTL_SECONDS = 6 * 60 * 60
_spot_market_cache = {}
_spot_meta_loaded_at = 0.0
_spot_meta_lock = Lock()


def _post_info(payload):
    response = requests.post(HYPERLIQUID_URL, json=payload, headers=HEADERS, timeout=(5, 15))
    response.raise_for_status()
    return response.json()


def _load_spot_markets(force=False):
    """Resolve current asset -> spot pair name from live spotMeta metadata."""
    global _spot_market_cache, _spot_meta_loaded_at
    now = time.monotonic()
    if not force and _spot_market_cache and now - _spot_meta_loaded_at < SPOT_META_TTL_SECONDS:
        return dict(_spot_market_cache)
    with _spot_meta_lock:
        now = time.monotonic()
        if not force and _spot_market_cache and now - _spot_meta_loaded_at < SPOT_META_TTL_SECONDS:
            return dict(_spot_market_cache)
        meta = _post_info({"type": "spotMeta"})
        tokens = meta.get("tokens", [])
        pairs = meta.get("universe", [])
        if not isinstance(tokens, list) or not isinstance(pairs, list):
            raise RuntimeError("Resposta spotMeta inválida: tokens/universe ausentes.")
        token_names = {}
        for token in tokens:
            try:
                token_names[int(token["index"])] = str(token["name"]).upper()
            except (KeyError, TypeError, ValueError):
                continue

        resolved = {}
        for asset, aliases in ASSET_TOKEN_ALIASES.items():
            candidates = []
            for pair in pairs:
                try:
                    pair_tokens = [int(x) for x in pair["tokens"]]
                    pair_name = str(pair["name"])
                except (KeyError, TypeError, ValueError):
                    continue
                if len(pair_tokens) != 2:
                    continue
                base, quote = (token_names.get(pair_tokens[0]), token_names.get(pair_tokens[1]))
                if base in aliases and quote == "USDC":
                    # API coin identifiers are normally @<spot-universe-index>.
                    # Keep the exact name returned by metadata rather than guessing.
                    candidates.append(pair_name)
            if len(candidates) == 1:
                resolved[asset] = candidates[0]
            elif len(candidates) > 1:
                raise RuntimeError(f"Mais de um par spot USDC encontrado para {asset}: {candidates}")
            else:
                raise RuntimeError(f"Par spot {asset}/USDC não encontrado na metadata atual da Hyperliquid.")
        _spot_market_cache = resolved
        _spot_meta_loaded_at = time.monotonic()
        return dict(_spot_market_cache)


def spot_market_map(force_refresh=False):
    """Public read-only mapping useful for diagnostics and tests."""
    return _load_spot_markets(force=force_refresh)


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
    if interval not in GRANULARITY:
        raise ValueError(f"Intervalo não suportado: {interval}")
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


def candles(asset, interval="15m", limit=250):
    asset = str(asset).upper()
    if asset not in ASSETS:
        raise ValueError(f"Ativo não suportado: {asset}")
    if interval not in GRANULARITY:
        raise ValueError(f"Intervalo não suportado: {interval}")
    limit = max(1, min(int(limit), 5000))
    pair_map = _load_spot_markets()
    coin = pair_map[asset]
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    seconds = GRANULARITY[interval]
    payload = {"type": "candleSnapshot", "req": {
        "coin": coin, "interval": interval,
        "startTime": end_ms - (limit + 3) * seconds * 1000,
        "endTime": end_ms,
    }}
    raw = _post_info(payload)
    if not isinstance(raw, list):
        raise RuntimeError(f"Resposta de candles inválida para {asset} ({coin}).")
    rows = []
    for item in raw:
        try:
            rows.append([int(item["t"] / 1000), item["o"], item["h"],
                         item["l"], item["c"], item["v"]])
        except (KeyError, TypeError, ValueError):
            continue
    return _closed_and_fresh(_to_frame(rows), interval).tail(limit).reset_index(drop=True)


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
    return ({asset: frames[asset] for asset in ASSETS if asset in frames},
            {asset: errors[asset] for asset in ASSETS if asset in errors})


def prices():
    frames, errors = market_snapshot(interval="15m", limit=3)
    latest = {asset: float(frame.iloc[-1].close) for asset, frame in frames.items()}
    if errors:
        raise RuntimeError("Falha ao consultar preços: " + " | ".join(f"{a}: {e}" for a, e in errors.items()))
    return latest
