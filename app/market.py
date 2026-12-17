"""Read-only market adapter with equal-weight, three-venue consensus.

Hyperliquid, Binance and Coinbase are queried concurrently. All three must
return synchronized, valid candles and agree within tolerance; no venue is
primary, fallback or independently authoritative. A missing source blocks
market analysis and new PAPER entries.
"""
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from email.utils import parsedate_to_datetime
from datetime import timedelta
import time
import os

import pandas as pd
import requests
from .version import APP_VERSION

HEADERS = {"User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper", "Content-Type": "application/json"}
HYPERLIQUID_URL = "https://api.hyperliquid.xyz/info"
BINANCE_DATA_URL = "https://data-api.binance.vision"
COINBASE_DATA_URL = "https://api.exchange.coinbase.com"
MARKET_PROVIDER = "Hyperliquid Spot + Binance Spot + Coinbase Spot (coleta paralela, consenso com pesos iguais de 1/3)"
GRANULARITY = {"1m": 60, "3m": 180, "5m": 300, "15m": 900,
               "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400,
               "8h": 28800, "12h": 43200, "1d": 86400}
ASSETS = ("SOL", "HYPE", "BTC")
ASSET_TOKEN_ALIASES = {
    "SOL": {"SOL", "USOL"},
    "HYPE": {"HYPE"},
    "BTC": {"BTC", "UBTC"},
}
BINANCE_SYMBOLS = {"SOL": "SOLUSDT", "HYPE": "HYPEUSDT", "BTC": "BTCUSDT"}
COINBASE_PRODUCTS = {"SOL": "SOL-USD", "HYPE": "HYPE-USD", "BTC": "BTC-USD"}
SPOT_META_TTL_SECONDS = 6 * 60 * 60
BINANCE_INFO_TTL_SECONDS = 6 * 60 * 60
MAX_CROSS_SOURCE_DIVERGENCE_PCT = max(0.05, min(5.0, float(os.getenv("MAX_CROSS_SOURCE_DIVERGENCE_PCT", "1.0"))))


def _cross_source_divergence_limit(asset, interval):
    """Per-asset/timeframe override, with a conservative shared default.

    Empirical calibration can be introduced from PAPER telemetry without changing
    strategy weights. Example env key: MAX_CROSS_SOURCE_DIVERGENCE_PCT_SOL_4H.
    """
    key = f"MAX_CROSS_SOURCE_DIVERGENCE_PCT_{str(asset).upper()}_{str(interval).upper()}"
    raw = os.getenv(key, str(MAX_CROSS_SOURCE_DIVERGENCE_PCT))
    try:
        return max(0.05, min(5.0, float(raw)))
    except (TypeError, ValueError):
        return MAX_CROSS_SOURCE_DIVERGENCE_PCT
MIN_COMMON_CANDLES = 3
ISOLATED_OUTLIER_NEIGHBOR_TOLERANCE_PCT = 1.0
MAX_EXECUTION_SPREAD_BPS = max(5.0, min(100.0, float(os.getenv("MAX_EXECUTION_SPREAD_BPS", "30"))))
MAX_BOOK_DIVERGENCE_PCT = max(0.1, min(2.0, float(os.getenv("MAX_BOOK_DIVERGENCE_PCT", "1.0"))))
MIN_TOP_BOOK_DEPTH_MULTIPLE = max(1.0, min(3.0, float(os.getenv("MIN_TOP_BOOK_DEPTH_MULTIPLE", "1.25"))))
_spot_market_cache = {}
_spot_meta_loaded_at = 0.0
_binance_market_cache = {}
_binance_info_loaded_at = 0.0
_spot_meta_lock = Lock()
_binance_meta_lock = Lock()
_status_lock = Lock()
_last_source_status = {}
_last_source_frames = {}
_last_source_frames_lock = Lock()
_coinbase_volume_cache = {}
_coinbase_volume_lock = Lock()
_binance_volume_cache = {}
_binance_volume_lock = Lock()
_coinbase_request_lock = Lock()
_coinbase_last_request_at = 0.0
_coinbase_rate_limit_until = 0.0
COINBASE_MIN_REQUEST_INTERVAL_SECONDS = max(0.2, float(os.getenv("COINBASE_MIN_REQUEST_INTERVAL_SECONDS", "0.5")))
COINBASE_429_DEFAULT_COOLDOWN_SECONDS = max(60, int(os.getenv("COINBASE_429_DEFAULT_COOLDOWN_SECONDS", "300")))


class CoinbaseRateLimited(RuntimeError):
    """Coinbase temporarily unavailable after HTTP 429; no immediate retry."""


def _coinbase_get(url, *, params=None, headers=None, timeout=(5, 15)):
    """Serialize Coinbase requests and enforce a shared 429 cooldown.

    A 429 is never retried immediately. Retry-After is honored when present;
    otherwise a conservative cooldown is applied to every Coinbase endpoint.
    """
    global _coinbase_last_request_at, _coinbase_rate_limit_until
    with _coinbase_request_lock:
        now = time.monotonic()
        if now < _coinbase_rate_limit_until:
            remaining = max(1, int(_coinbase_rate_limit_until - now))
            raise CoinbaseRateLimited(f"COINBASE_UNAVAILABLE_RATE_LIMIT; cooldown restante: {remaining}s")
        wait = COINBASE_MIN_REQUEST_INTERVAL_SECONDS - (now - _coinbase_last_request_at)
        if wait > 0:
            time.sleep(wait)
        response = requests.get(url, params=params, headers=headers, timeout=timeout)
        _coinbase_last_request_at = time.monotonic()
        if getattr(response, "status_code", None) == 429:
            retry_after = None
            raw_retry_after = getattr(response, "headers", {}).get("Retry-After")
            if raw_retry_after:
                try:
                    retry_after = max(1.0, float(raw_retry_after))
                except (TypeError, ValueError):
                    try:
                        retry_after = max(1.0, (parsedate_to_datetime(raw_retry_after) - datetime.now(timezone.utc)).total_seconds())
                    except Exception:
                        retry_after = None
            cooldown = retry_after if retry_after is not None else COINBASE_429_DEFAULT_COOLDOWN_SECONDS
            _coinbase_rate_limit_until = time.monotonic() + cooldown
            raise CoinbaseRateLimited(f"COINBASE_UNAVAILABLE_RATE_LIMIT; HTTP 429; cooldown: {int(cooldown)}s")
        response.raise_for_status()
        return response


def _post_info(payload):
    response = requests.post(HYPERLIQUID_URL, json=payload, headers=HEADERS, timeout=(5, 15))
    response.raise_for_status()
    return response.json()


def _load_spot_markets(force=False):
    """Resolve current Hyperliquid asset -> USDC spot pair from live metadata."""
    global _spot_market_cache, _spot_meta_loaded_at
    now = time.monotonic()
    if not force and _spot_market_cache and now - _spot_meta_loaded_at < SPOT_META_TTL_SECONDS:
        return dict(_spot_market_cache)
    with _spot_meta_lock:
        now = time.monotonic()
        if not force and _spot_market_cache and now - _spot_meta_loaded_at < SPOT_META_TTL_SECONDS:
            return dict(_spot_market_cache)
        meta = _post_info({"type": "spotMeta"})
        tokens, pairs = meta.get("tokens", []), meta.get("universe", [])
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
                if len(pair_tokens) == 2:
                    base, quote = (token_names.get(pair_tokens[0]), token_names.get(pair_tokens[1]))
                    if base in aliases and quote == "USDC":
                        candidates.append(pair_name)
            if len(candidates) == 1:
                resolved[asset] = candidates[0]
            elif len(candidates) > 1:
                raise RuntimeError(f"Mais de um par spot USDC encontrado para {asset}: {candidates}")
            else:
                raise RuntimeError(f"Par spot {asset}/USDC não encontrado na metadata atual da Hyperliquid.")
        _spot_market_cache, _spot_meta_loaded_at = resolved, time.monotonic()
        return dict(_spot_market_cache)


def spot_market_map(force_refresh=False):
    return _load_spot_markets(force=force_refresh)


def _load_binance_markets(force=False):
    """Verify all configured symbols are currently active Binance Spot markets."""
    global _binance_market_cache, _binance_info_loaded_at
    now = time.monotonic()
    if not force and _binance_market_cache and now - _binance_info_loaded_at < BINANCE_INFO_TTL_SECONDS:
        return dict(_binance_market_cache)
    with _binance_meta_lock:
        now = time.monotonic()
        if not force and _binance_market_cache and now - _binance_info_loaded_at < BINANCE_INFO_TTL_SECONDS:
            return dict(_binance_market_cache)
        response = requests.get(f"{BINANCE_DATA_URL}/api/v3/exchangeInfo", timeout=(5, 15), headers=HEADERS)
        response.raise_for_status()
        payload = response.json()
        symbols = payload.get("symbols", [])
        available = {str(item.get("symbol", "")): item for item in symbols}
        resolved = {}
        for asset, symbol in BINANCE_SYMBOLS.items():
            item = available.get(symbol)
            if not item or item.get("status") != "TRADING" or item.get("baseAsset") != asset or item.get("quoteAsset") != "USDT":
                raise RuntimeError(f"Par Binance Spot {symbol} ausente ou não está em negociação.")
            permissions = set(item.get("permissions") or [])
            for permission_set in (item.get("permissionSets") or []):
                permissions.update(permission_set or [])
            if permissions and "SPOT" not in permissions:
                raise RuntimeError(f"Par Binance {symbol} não possui permissão Spot.")
            resolved[asset] = symbol
        _binance_market_cache, _binance_info_loaded_at = resolved, time.monotonic()
        return dict(_binance_market_cache)


def binance_market_map(force_refresh=False):
    return _load_binance_markets(force=force_refresh)


def _to_frame(rows, time_unit="s"):
    if not rows:
        raise RuntimeError("A fonte de dados não retornou candles.")
    frame = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
    for col in ("open", "high", "low", "close", "volume"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["time"] = pd.to_datetime(frame["time"], unit=time_unit, utc=True, errors="coerce")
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
    frame = frame.loc[frame.time < pd.to_datetime(current_bucket, unit="s", utc=True)].copy()
    if frame.empty:
        raise RuntimeError("Ainda não há candle fechado disponível.")
    latest_ts = int(frame.iloc[-1].time.timestamp())
    age = now_ts - (latest_ts + seconds)
    if age > seconds * max_age_intervals:
        raise RuntimeError(f"Dados defasados: último candle fechado tem {age}s de atraso.")
    return frame.reset_index(drop=True)


def _hyperliquid_candles(asset, interval, limit):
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
        raise RuntimeError(f"Resposta Hyperliquid inválida para {asset} ({coin}).")
    rows = []
    for item in raw:
        try:
            rows.append([int(item["t"] / 1000), item["o"], item["h"], item["l"], item["c"], item["v"]])
        except (KeyError, TypeError, ValueError):
            continue
    return _closed_and_fresh(_to_frame(rows), interval).tail(limit).reset_index(drop=True), coin


def _binance_candles(asset, interval, limit):
    symbols = _load_binance_markets()
    symbol = symbols[asset]
    response = requests.get(f"{BINANCE_DATA_URL}/api/v3/klines", params={
        "symbol": symbol, "interval": interval, "limit": min(1000, limit + 3)
    }, timeout=(5, 15), headers=HEADERS)
    response.raise_for_status()
    raw = response.json()
    if not isinstance(raw, list):
        raise RuntimeError(f"Resposta Binance inválida para {asset} ({symbol}).")
    rows = []
    for item in raw:
        try:
            rows.append([int(item[0]), item[1], item[2], item[3], item[4], item[5]])
        except (IndexError, TypeError, ValueError):
            continue
    return _closed_and_fresh(_to_frame(rows, time_unit="ms"), interval).tail(limit).reset_index(drop=True), symbol


def _coinbase_candles_window(asset, interval, start, end):
    """Fetch a bounded Coinbase OHLCV window; derive 4h bars from complete 1h bars."""
    if interval not in {"1m", "5m", "15m", "1h", "4h", "1d"}:
        raise RuntimeError(f"Coinbase não oferece granularidade para {interval}.")
    product = COINBASE_PRODUCTS.get(str(asset).upper())
    if not product:
        raise RuntimeError(f"Produto Coinbase não configurado para {asset}.")
    source_interval = "1h" if interval == "4h" else interval
    source_seconds = GRANULARITY[source_interval]
    target_seconds = GRANULARITY[interval]
    start_ts = int(pd.Timestamp(start).timestamp())
    end_ts = int(pd.Timestamp(end).timestamp())
    if end_ts <= start_ts:
        raise RuntimeError("Janela histórica Coinbase inválida.")
    cursor = (start_ts // source_seconds) * source_seconds
    end_bound = ((end_ts + source_seconds - 1) // source_seconds) * source_seconds
    rows = []
    # Coinbase returns [time, low, high, open, close, volume], newest first,
    # with a hard limit of 300 buckets per request.
    while cursor < end_bound:
        chunk_end = min(end_bound, cursor + 299 * source_seconds)
        response = _coinbase_get(
            f"{COINBASE_DATA_URL}/products/{product}/candles",
            params={"granularity": source_seconds,
                    "start": pd.to_datetime(cursor, unit="s", utc=True).isoformat(),
                    "end": pd.to_datetime(chunk_end, unit="s", utc=True).isoformat()},
            headers={"User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper", "Accept": "application/json"},
            timeout=(5, 15),
        )
        payload = response.json()
        if not isinstance(payload, list):
            raise RuntimeError(f"Resposta Coinbase inválida para {product}.")
        for item in payload:
            try:
                # Coinbase order: time, low, high, open, close, volume.
                rows.append([int(item[0]), item[3], item[2], item[1], item[4], item[5]])
            except (IndexError, TypeError, ValueError):
                continue
        cursor = chunk_end
    if not rows:
        raise RuntimeError(f"Coinbase não retornou candles para {product}.")
    frame = _to_frame(rows)
    frame = frame.loc[(frame.time >= pd.to_datetime(start_ts, unit="s", utc=True)) &
                      (frame.time <= pd.to_datetime(end_ts, unit="s", utc=True))].copy()
    if interval == "4h":
        frame = frame.set_index("time").sort_index()
        grouped = frame.resample("4h", label="left", closed="left", origin="epoch")
        frame = grouped.agg({"open": "first", "high": "max", "low": "min",
                             "close": "last", "volume": "sum"})
        counts = grouped["close"].count()
        frame = frame.loc[counts == 4].reset_index()
        frame = frame.loc[(frame.time >= pd.to_datetime(start_ts, unit="s", utc=True)) &
                          (frame.time <= pd.to_datetime(end_ts, unit="s", utc=True))]
    return frame.sort_values("time").drop_duplicates("time").reset_index(drop=True), product


def _coinbase_candles(asset, interval, limit):
    """Fetch fresh, closed Coinbase candles as an equal-authority market source."""
    step = GRANULARITY[interval]
    now_ts = int(datetime.now(timezone.utc).timestamp())
    end_ts = (now_ts // step) * step
    start_ts = end_ts - (int(limit) + 3) * step
    frame, product = _coinbase_candles_window(
        asset, interval, pd.to_datetime(start_ts, unit="s", utc=True),
        pd.to_datetime(end_ts, unit="s", utc=True))
    return _closed_and_fresh(frame, interval).tail(limit).reset_index(drop=True), product


def _volume_profile(frame):
    """Describe one venue's latest closed candle against its own prior 20.

    Raw base volume and quote-notional estimates are venue-local fields; they
    must never be added across venues. Relative activity is calculated only
    after the caller has verified a complete, identical timestamp window.
    """
    x = frame.sort_values("time").copy()
    if x["time"].duplicated().any():
        raise RuntimeError("timestamps duplicados na série de volume")
    x["volume"] = pd.to_numeric(x["volume"], errors="coerce")
    values = x["volume"]
    if len(x) < 21 or values.tail(21).isna().any():
        raise RuntimeError("menos de 20 candles anteriores válidos para referência de volume")
    if (values.tail(21) < 0).any():
        raise RuntimeError("volume negativo na série")
    baseline = values.shift(1).rolling(20, min_periods=20).mean()
    if pd.isna(baseline.iloc[-1]) or float(baseline.iloc[-1]) <= 0:
        raise RuntimeError("média dos 20 candles anteriores inválida ou igual a zero")
    current = float(values.iloc[-1])
    average = float(baseline.iloc[-1])
    result = {"current": current, "average_previous_20": average,
              "ratio": current / average,
              "zero_candles_previous_20": int((values.iloc[-21:-1] == 0).sum()),
              "candle_at": x.iloc[-1]["time"].isoformat(),
              "volume_unit": "base_asset_units"}
    if "close" in x.columns:
        close = pd.to_numeric(x["close"], errors="coerce")
        if pd.notna(close.iloc[-1]) and float(close.iloc[-1]) > 0:
            result["current_quote_notional_estimate"] = current * float(close.iloc[-1])
            result["average_quote_notional_previous_20_estimate"] = float(
                (close.shift(1) * values.shift(1)).rolling(20, min_periods=20).mean().iloc[-1]
            )
            result["quote_unit"] = "USD_or_USDT_approximation"
    return result


def _symmetric_delta_pct(a, b):
    """Order-independent percentage distance between two relative-activity ratios."""
    a, b = float(a), float(b)
    denominator = (abs(a) + abs(b)) / 2.0
    if denominator == 0:
        return 0.0
    return abs(a - b) / denominator * 100.0


def volume_validation(asset, interval, primary_frame):
    """Read-only equal-weight volume audit across all three venues.

    Uses the raw frames from the same successful three-source candle fetch when
    available. Otherwise all three venues are queried concurrently. Each venue
    is normalized against its own prior 20 candles; raw volumes are never added.
    """
    asset = str(asset).upper()
    if interval not in {"1m", "4h", "1d"}:
        return {"status": "NOT_SUPPORTED", "interval": interval}
    if primary_frame is None or primary_frame.empty:
        return {"status": "CONSENSUS_UNAVAILABLE", "interval": interval}
    key = (asset, interval)
    with _last_source_frames_lock:
        cached = _last_source_frames.get(key)
        raw = {name: frame.copy() for name, frame in cached.items()} if cached else None
    if raw and set(raw) == {"hyperliquid", "binance", "coinbase"}:
        try:
            if pd.Timestamp(raw["hyperliquid"].iloc[-1].time) != pd.Timestamp(primary_frame.iloc[-1].time):
                raw = None
        except Exception:
            raw = None
    if not raw or set(raw) != {"hyperliquid", "binance", "coinbase"}:
        # In a standalone diagnostic, the supplied frame is the Hyperliquid
        # observation; the other two venues are still fetched concurrently.
        raw = {"hyperliquid": primary_frame.copy()}
        fetchers = {"binance": _binance_candles, "coinbase": _coinbase_candles}
        errors = {}
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="volume-source") as pool:
            futures = {pool.submit(fn, asset, interval, 30): name for name, fn in fetchers.items()}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    raw[name] = future.result()[0]
                except Exception as exc:
                    errors[name] = f"{type(exc).__name__}: {exc}"
        if errors:
            return {"status": "PARTIAL_SOURCES", "interval": interval,
                    "common_candles": 0, "errors": errors,
                    "interpretation": "diagnostic_only_no_score_or_entry_change"}
    step = GRANULARITY[interval]
    normalized = {}
    errors = {}
    for venue in ("hyperliquid", "binance", "coinbase"):
        frame = raw.get(venue)
        if frame is None or frame.empty:
            errors[venue] = "fonte sem candles"
            continue
        try:
            columns = ["time", "volume"] + (["close"] if "close" in frame.columns else [])
            x = frame[columns].copy().sort_values("time")
            if x["time"].duplicated().any():
                raise RuntimeError("timestamps duplicados")
            if len(x) < 21:
                raise RuntimeError("menos de 21 candles")
            x = x.tail(21).reset_index(drop=True)
            normalized[venue] = x
        except Exception as exc:
            errors[venue] = f"{type(exc).__name__}: {exc}"
    if len(normalized) != 3:
        return {"status": "PARTIAL_SOURCES", "interval": interval,
                "common_candles": 0, "errors": errors,
                "interpretation": "diagnostic_only_no_score_or_entry_change"}
    anchor = min(pd.Timestamp(x.iloc[-1]["time"]) for x in normalized.values())
    expected = pd.date_range(end=anchor, periods=21, freq=pd.Timedelta(seconds=step))
    profiles = {}
    for venue, frame in normalized.items():
        if not pd.DatetimeIndex(frame["time"]).equals(expected):
            errors[venue] = "21 candles não são consecutivos e idênticos"
            continue
        try:
            profiles[venue] = _volume_profile(frame)
        except Exception as exc:
            errors[venue] = f"{type(exc).__name__}: {exc}"
    if len(profiles) != 3:
        status = "MISALIGNED" if any("consecutivos" in value for value in errors.values()) else "INVALID_VOLUME"
        return {"status": status, "interval": interval, "common_candles": 0,
                "aligned": False, "errors": errors,
                "interpretation": "diagnostic_only_no_score_or_entry_change"}
    pairs = (("hyperliquid", "binance"), ("hyperliquid", "coinbase"), ("binance", "coinbase"))
    deltas = {f"{a}_vs_{b}_delta_pct": _symmetric_delta_pct(profiles[a]["ratio"], profiles[b]["ratio"])
              for a, b in pairs}
    divergent = any(value > 50.0 for value in deltas.values())
    return {"status": "DIVERGENCE" if divergent else "AGREEMENT",
            "interval": interval, "common_candles": 21, "aligned": True,
            "candle_at": expected[-1].isoformat(), **profiles, **deltas,
            "errors": errors, "source_weights": {name: 1.0 / 3.0 for name in profiles},
            "ratio_semantics": "cada venue normaliza volume-base atual pela própria média dos 20 candles anteriores; ratios comparam atividade relativa, não volume absoluto",
            "comparison_method": "symmetric_percentage_difference",
            "interpretation": "diagnostic_only_no_score_or_entry_change"}


def _coinbase_audit_text(primary, secondary, asset, interval, error):
    """Compare Coinbase with both feeds at timestamps where HL/Binance disagree.

    This is diagnostic only: it never changes the selected source, quarantines a
    candle, or unblocks the market/backtest. Two-source agreement is reported as
    a consensus clue, not proof that either feed is correct.
    """
    try:
        left = primary[["time", "close"]].rename(columns={"close": "hl_close"})
        right = secondary[["time", "close"]].rename(columns={"close": "bn_close"})
        common = left.merge(right, on="time", how="inner").sort_values("time")
        common["hl_bn_pct"] = (common.hl_close / common.bn_close - 1).abs() * 100
        bad = common.loc[common.hl_bn_pct > MAX_CROSS_SOURCE_DIVERGENCE_PCT]
        if bad.empty:
            return f" | Coinbase audit não executada: {error}"
        step = GRANULARITY[interval]
        start = bad.time.min() - pd.Timedelta(seconds=step)
        end = bad.time.max() + pd.Timedelta(seconds=step * 2)
        cb, product = _coinbase_candles_window(asset, interval, start, end)
        joined = bad.merge(cb[["time", "close"]].rename(columns={"close": "cb_close"}),
                           on="time", how="left")
        details = []
        for _, row in joined.iterrows():
            stamp = row.time.isoformat()
            if pd.isna(row.get("cb_close")):
                details.append(f"{stamp}: Coinbase sem candle correspondente")
                continue
            hl, bn, cbv = float(row.hl_close), float(row.bn_close), float(row.cb_close)
            d_hc = abs(hl / cbv - 1) * 100
            d_bc = abs(bn / cbv - 1) * 100
            if d_hc <= MAX_CROSS_SOURCE_DIVERGENCE_PCT and d_bc > MAX_CROSS_SOURCE_DIVERGENCE_PCT:
                clue = "Coinbase mais próxima de Hyperliquid; Binance é a discrepante no par"
            elif d_bc <= MAX_CROSS_SOURCE_DIVERGENCE_PCT and d_hc > MAX_CROSS_SOURCE_DIVERGENCE_PCT:
                clue = "Coinbase mais próxima de Binance; Hyperliquid é a discrepante no par"
            elif d_hc <= MAX_CROSS_SOURCE_DIVERGENCE_PCT and d_bc <= MAX_CROSS_SOURCE_DIVERGENCE_PCT:
                clue = "as três fontes concordam dentro do limite neste candle"
            else:
                clue = "sem consenso de duas fontes dentro do limite"
            details.append(
                f"{stamp}: HL {hl:.8f} | Binance {bn:.8f} | Coinbase {cbv:.8f} "
                f"(HL/CB {d_hc:.3f}%; BN/CB {d_bc:.3f}%) — {clue}"
            )
        return (f" | AUDITORIA COINBASE ({product}, somente leitura): " + " ; ".join(details) +
                ". Diagnóstico não escolhe fonte nem libera backtest/entradas automaticamente.")
    except Exception as audit_exc:
        return f" | Auditoria Coinbase indisponível: {type(audit_exc).__name__}: {audit_exc}."



def _ohlc_consensus_pct(left_row, right_row):
    """Return maximum relative OHLC difference; volume is venue-specific."""
    values = []
    for field in ("open", "high", "low", "close"):
        a, b = float(left_row[field]), float(right_row[field])
        if a <= 0 or b <= 0:
            raise RuntimeError(f"OHLC inválido em {field} durante consenso de fontes.")
        values.append(abs(a / b - 1.0) * 100.0)
    return max(values)


def _backtest_consensus_repair(primary, secondary, asset, interval, original_error):
    """For BACKTEST ONLY, replace anomalous HL candles with Binance candles
    only when Coinbase independently confirms Binance OHLC at the same timestamps.

    Original input frames are not mutated. No live-market caller should use this.
    """
    left = primary.copy().reset_index(drop=True)
    right = secondary.copy().reset_index(drop=True)
    if left.time.duplicated().any() or right.time.duplicated().any():
        raise RuntimeError("Consenso de backtest recusado: timestamps duplicados.") from original_error
    common = left[["time", "open", "high", "low", "close"]].merge(
        right[["time", "open", "high", "low", "close"]], on="time", how="inner",
        suffixes=("_hl", "_bn")).sort_values("time").reset_index(drop=True)
    if len(common) < MIN_COMMON_CANDLES:
        raise RuntimeError("Consenso de backtest recusado: candles sincronizados insuficientes.") from original_error
    bad = []
    for idx, row in common.iterrows():
        hl = {f: row[f"{f}_hl"] for f in ("open", "high", "low", "close")}
        bn = {f: row[f"{f}_bn"] for f in ("open", "high", "low", "close")}
        if _ohlc_consensus_pct(hl, bn) > MAX_CROSS_SOURCE_DIVERGENCE_PCT:
            bad.append(idx)
    if not bad:
        raise RuntimeError(f"Divergência original sem candles OHLC divergentes identificáveis: {original_error}") from original_error
    # A disagreement in the newest closed candle is never repaired for backtest.
    if bad[-1] == len(common) - 1:
        raise RuntimeError("Consenso recusado: candle mais recente apresenta divergência.") from original_error
    step = GRANULARITY[interval]
    start = common.iloc[bad[0]].time - pd.Timedelta(seconds=step)
    end = common.iloc[bad[-1]].time + pd.Timedelta(seconds=step * 2)
    coinbase, product = _coinbase_candles_window(asset, interval, start, end)
    cb_index = coinbase.set_index("time", drop=False)
    bn_index = right.set_index("time", drop=False)
    repaired = left.set_index("time", drop=False).copy()
    audit_rows = []
    for idx in bad:
        stamp = common.iloc[idx].time
        if stamp not in cb_index.index or stamp not in bn_index.index:
            raise RuntimeError(f"Consenso recusado: candle ausente em Binance/Coinbase em {stamp.isoformat()}.") from original_error
        bn_row, cb_row = bn_index.loc[stamp], cb_index.loc[stamp]
        if isinstance(bn_row, pd.DataFrame) or isinstance(cb_row, pd.DataFrame):
            raise RuntimeError(f"Consenso recusado: timestamp duplicado em fonte de referência {stamp.isoformat()}.") from original_error
        diff = _ohlc_consensus_pct(bn_row, cb_row)
        if diff > MAX_CROSS_SOURCE_DIVERGENCE_PCT:
            raise RuntimeError(
                f"Consenso recusado em {stamp.isoformat()}: Binance/Coinbase divergem "
                f"{diff:.3f}% no OHLC (limite {MAX_CROSS_SOURCE_DIVERGENCE_PCT:.2f}%)."
            ) from original_error
        # Use Binance OHLCV as the backtest candle, because Coinbase confirms its OHLC.
        for field in ("open", "high", "low", "close", "volume"):
            repaired.at[stamp, field] = float(bn_row[field])
        hl_row = left.loc[left.time == stamp].iloc[0]
        audit_rows.append({
            "time": stamp.isoformat(),
            "hyperliquid_vs_binance_ohlc_pct": _ohlc_consensus_pct(
                {f: hl_row[f] for f in ("open", "high", "low", "close")},
                {f: bn_row[f] for f in ("open", "high", "low", "close")}
            ),
            "binance_vs_coinbase_ohlc_pct": diff,
            "backtest_reference": "Binance OHLCV; OHLC corroborado pela Coinbase",
        })
    output = repaired.reset_index(drop=True).sort_values("time").reset_index(drop=True)
    status = {
        "status": "OK_WITH_THIRD_SOURCE_REPAIR",
        "hyperliquid_pair": spot_market_map().get(asset),
        "binance_pair": BINANCE_SYMBOLS.get(asset),
        "coinbase_pair": product,
        "backtest_reference": "Binance OHLCV confirmado pela Coinbase nos candles divergentes",
        "repaired_candles": audit_rows,
        "repaired_count": len(audit_rows),
        "original_divergence_preserved": True,
        "operational_series_modified": False,
    }
    return output, status

def _validate_cross_source(primary, secondary, asset, interval, primary_name="Hyperliquid", secondary_name="Binance"):
    """Validate synchronized closes and quarantine only sparse, isolated historical anomalies.

    A mismatch is never silently assigned to either exchange. A candle is excluded
    from the analysis series only when it is an internal, isolated timestamp, both
    adjacent common candles agree within tolerance, the latest candle is valid, and
    the total anomaly rate is <= 1%. Adjacent, boundary, latest, or widespread
    divergences fail closed. Original source frames are not mutated.
    """
    left = primary[["time", "close"]].rename(columns={"close": "hl_close"})
    right = secondary[["time", "close"]].rename(columns={"close": "bn_close"})
    if left["time"].duplicated().any() or right["time"].duplicated().any():
        raise RuntimeError(f"Validação cruzada {asset} {interval}: timestamps duplicados na série histórica.")
    common = left.merge(right, on="time", how="inner").sort_values("time").reset_index(drop=True)
    if len(common) < MIN_COMMON_CANDLES:
        raise RuntimeError(f"Validação cruzada {asset} {interval}: apenas {len(common)} candles sincronizados; mínimo {MIN_COMMON_CANDLES}.")
    common["divergence_pct"] = (common["hl_close"] / common["bn_close"] - 1.0).abs() * 100.0
    bad_indices = [int(i) for i in common.index[common["divergence_pct"] > MAX_CROSS_SOURCE_DIVERGENCE_PCT]]
    quarantined = []
    if bad_indices:
        # Never quarantine the newest candle: it is the live safety gate.
        sparse_limit = max(1, int(len(common) * 0.01))
        isolated = len(bad_indices) <= sparse_limit and all(
            0 < idx < len(common) - 1
            and (idx - 1) not in bad_indices and (idx + 1) not in bad_indices
            and float(common.iloc[idx - 1]["divergence_pct"]) <= ISOLATED_OUTLIER_NEIGHBOR_TOLERANCE_PCT
            and float(common.iloc[idx + 1]["divergence_pct"]) <= ISOLATED_OUTLIER_NEIGHBOR_TOLERANCE_PCT
            for idx in bad_indices
        )
        if not isolated:
            worst = common.loc[common["divergence_pct"].idxmax()]
            latest = common.iloc[-1]
            preview = ", ".join(
                f"{common.iloc[idx]['time'].isoformat()} ({float(common.iloc[idx]['divergence_pct']):.3f}%)"
                for idx in bad_indices[:5]
            )
            raise RuntimeError(
                f"Divergência entre {primary_name} e {secondary_name} em {asset} {interval}: "
                f"{len(bad_indices)} candle(s) acima de {MAX_CROSS_SOURCE_DIVERGENCE_PCT:.2f}% "
                f"({preview}); máxima {float(worst['divergence_pct']):.3f}% em {worst['time'].isoformat()} "
                f"({primary_name} {float(worst['hl_close']):.8f}; {secondary_name} {float(worst['bn_close']):.8f}); "
                f"último candle {common.iloc[-1]['time'].isoformat()} = "
                f"{float(latest['divergence_pct']):.3f}% "
                f"({primary_name} {float(latest['hl_close']):.8f}; {secondary_name} {float(latest['bn_close']):.8f}); "
                f"limite {MAX_CROSS_SOURCE_DIVERGENCE_PCT:.2f}%. "
                "Histórico ambíguo: backtest/entradas bloqueados; nenhuma fonte foi presumida correta."
            )
        for idx in bad_indices:
            bad = common.iloc[idx]
            quarantined.append({
                "time": bad["time"].isoformat(),
                "divergence_pct": float(bad["divergence_pct"]),
                "hyperliquid_close": float(bad["hl_close"]),
                "binance_close": float(bad["bn_close"]),
                "primary_source": primary_name,
                "secondary_source": secondary_name,
                "reason": "anomalia histórica isolada; candles vizinhos sincronizados dentro do limite; excluída sem atribuir fonte correta",
            })
        common = common.drop(index=bad_indices).reset_index(drop=True)
        if len(common) < MIN_COMMON_CANDLES:
            raise RuntimeError(f"Validação cruzada {asset} {interval}: dados insuficientes após quarentena dos candles históricos isolados.")
    max_row = common.loc[common["divergence_pct"].idxmax()]
    latest = common.iloc[-1]
    latest_left, latest_right = primary.iloc[-1].time, secondary.iloc[-1].time
    if latest_left != latest_right or float(latest["divergence_pct"]) > MAX_CROSS_SOURCE_DIVERGENCE_PCT:
        raise RuntimeError(f"Último candle não sincronizado ou divergente entre as fontes para {asset} {interval}.")
    return {
        "common_candles": len(common),
        "max_divergence_pct": float(max_row["divergence_pct"]),
        "latest_divergence_pct": float(latest["divergence_pct"]),
        "hyperliquid_latest": latest_left.isoformat(),
        "binance_latest": latest_right.isoformat(),
        "primary_source": primary_name,
        "secondary_source": secondary_name,
        "primary_latest": latest_left.isoformat(),
        "secondary_latest": latest_right.isoformat(),
        "quarantined_candles": quarantined,
        "quarantined_count": len(quarantined),
        "historical_coverage_pct": len(common) / len(left.merge(right, on="time", how="inner")) * 100.0,
    }


def _set_status(asset, interval, status):
    with _status_lock:
        _last_source_status[(asset, interval)] = dict(status)


def source_health():
    with _status_lock:
        return {f"{asset}_{interval}": dict(value)
                for (asset, interval), value in _last_source_status.items()}


def source_frames(asset, interval):
    """Return defensive copies of the latest validated raw frames per venue."""
    with _last_source_frames_lock:
        frames = _last_source_frames.get((str(asset).upper(), str(interval)))
        if not frames:
            return {}
        return {name: frame.copy() for name, frame in frames.items()}


def _three_source_consensus(frames, asset, interval):
    """Build an equal-weight consensus OHLCV frame from all three venues.

    Requires exact timestamp coverage and current-candle pairwise OHLC agreement
    within the configured asset/timeframe limit. Older divergences are diagnostic.
    OHLC values are a reference series only; strategy indicators are calculated
    independently on each venue. Volume is
    converted to a venue-local relative-activity index (current volume / its own
    prior-20 mean) before taking the arithmetic mean; raw volumes are never combined.
    """
    required = ("hyperliquid", "binance", "coinbase")
    if set(frames) != set(required):
        missing = sorted(set(required) - set(frames))
        raise RuntimeError(f"Consenso 3 fontes bloqueado para {asset} {interval}: fontes ausentes {missing}.")
    ordered = {name: frames[name].sort_values("time").reset_index(drop=True).copy() for name in required}
    for name, frame in ordered.items():
        if frame.empty or frame["time"].duplicated().any():
            raise RuntimeError(f"Consenso 3 fontes bloqueado: {name} sem candles ou com timestamps duplicados.")
        if any(col not in frame.columns for col in ("time", "open", "high", "low", "close", "volume")):
            raise RuntimeError(f"Consenso 3 fontes bloqueado: colunas OHLCV ausentes em {name}.")
    reference = pd.DatetimeIndex(ordered[required[0]]["time"])
    for name in required[1:]:
        if not reference.equals(pd.DatetimeIndex(ordered[name]["time"])):
            raise RuntimeError(f"Consenso 3 fontes bloqueado para {asset} {interval}: candles ausentes ou timestamps desalinhados em {name}.")
    if len(reference) < MIN_COMMON_CANDLES:
        raise RuntimeError(f"Consenso 3 fontes bloqueado: apenas {len(reference)} candles sincronizados; mínimo {MIN_COMMON_CANDLES}.")

    divergence, latest_divergence, recent_divergence = {}, {}, {}
    pairs = (("hyperliquid", "binance"), ("hyperliquid", "coinbase"), ("binance", "coinbase"))
    limit_pct = _cross_source_divergence_limit(asset, interval)
    for left_name, right_name in pairs:
        left, right = ordered[left_name], ordered[right_name]
        diffs = []
        for field in ("open", "high", "low", "close"):
            a = pd.to_numeric(left[field], errors="coerce")
            b = pd.to_numeric(right[field], errors="coerce")
            if a.isna().any() or b.isna().any() or (a <= 0).any() or (b <= 0).any():
                raise RuntimeError(f"Consenso 3 fontes bloqueado: OHLC inválido em {left_name}/{right_name}.")
            denominator = ((a.abs() + b.abs()) / 2.0).replace(0, pd.NA)
            symmetric = ((a - b).abs() / denominator * 100.0).fillna(0.0)
            diffs.append(symmetric.to_numpy())
        all_values = [float(v) for values in diffs for v in values]
        latest_values = [float(values[-1]) for values in diffs]
        recent_values = [float(v) for values in diffs for v in values[-3:]]
        divergence[f"{left_name}_vs_{right_name}"] = max(all_values)
        latest_divergence[f"{left_name}_vs_{right_name}"] = max(latest_values)
        recent_divergence[f"{left_name}_vs_{right_name}"] = max(recent_values)
        # Only current closed-candle disagreement is a hard data-integrity veto.
        # Older spikes remain visible for audit but cannot poison today's reading.
        latest_pair_pct = latest_divergence[f"{left_name}_vs_{right_name}"]
        if latest_pair_pct > limit_pct:
            raise RuntimeError(
                f"Consenso 3 fontes bloqueado para {asset} {interval}: fontes {left_name}/{right_name} "
                f"divergem até {latest_pair_pct:.3f}% no candle atual (limite {limit_pct:.2f}%)."
            )

    output = pd.DataFrame({"time": reference})
    for field in ("open", "close"):
        output[field] = pd.concat([ordered[name][field].reset_index(drop=True) for name in required], axis=1).mean(axis=1)
    # Conservative envelope: any venue's traded high/low remains visible to the
    # PAPER stop/target monitor; never fabricate an average extreme.
    output["high"] = pd.concat([ordered[name]["high"].reset_index(drop=True) for name in required], axis=1).max(axis=1)
    output["low"] = pd.concat([ordered[name]["low"].reset_index(drop=True) for name in required], axis=1).min(axis=1)
    relative_volumes = []
    for name in required:
        volume = pd.to_numeric(ordered[name]["volume"], errors="coerce")
        if volume.isna().any() or (volume < 0).any():
            raise RuntimeError(f"Consenso 3 fontes bloqueado: volume inválido em {name}.")
        baseline = volume.shift(1).rolling(20, min_periods=20).mean()
        ratio = (volume / baseline).replace([float("inf"), -float("inf")], pd.NA)
        relative_volumes.append(ratio)
    volume_matrix = pd.concat(relative_volumes, axis=1)
    # A neutral index of 100 is used only during the initial 20-bar warm-up.
    output["volume"] = volume_matrix.mean(axis=1, skipna=False).fillna(1.0) * 100.0
    output = output[["time", "open", "high", "low", "close", "volume"]]
    latest = output.iloc[-1]
    status = {
        "status": "OK", "consensus_method": "equal_weight_mean",
        "sources": list(required), "source_weights": {name: 1.0 / 3.0 for name in required},
        "source_count": 3, "analysis_source": "consenso_3_fontes",
        "validation_source": "Hyperliquid+Binance+Coinbase",
        "common_candles": len(output), "latest_candle": pd.Timestamp(latest.time).isoformat(),
        "latest_price": float(latest.close),
        "reference_ohlc_method": "open_close_equal_mean_high_max_low_min; strategy_indicators_per_venue",
        "pairwise_max_ohlc_divergence_pct": divergence,
        "latest_pairwise_ohlc_divergence_pct": latest_divergence,
        "recent_3_candles_pairwise_ohlc_divergence_pct": recent_divergence,
        "max_pairwise_divergence_pct": max(divergence.values()),
        "latest_max_pairwise_divergence_pct": max(latest_divergence.values()),
        "recent_3_candles_max_pairwise_divergence_pct": max(recent_divergence.values()),
        "divergence_limit_pct": limit_pct,
        "historical_divergence_is_diagnostic_only": True,
        "volume_method": "media_aritmetica_dos_ratios_de_volume_normalizados_por_venue_com_peso_1_3; nunca soma volumes brutos",
        "interpretation": "all_three_sources_required_equal_weight_no_fallback",
    }
    return output, status


def candles(asset, interval="15m", limit=250, backtest_consensus=False):
    asset = str(asset).upper()
    if asset not in ASSETS:
        raise ValueError(f"Ativo não suportado: {asset}")
    if interval not in GRANULARITY:
        raise ValueError(f"Intervalo não suportado: {interval}")
    limit = max(1, min(int(limit), 5000))

    # All three venues are always queried concurrently. A failure or divergence
    # in any one source blocks the consensus; no fallback or source reweighting.
    fetchers = {
        "hyperliquid": _hyperliquid_candles,
        "binance": _binance_candles,
        "coinbase": _coinbase_candles,
    }
    results, errors = {}, {}
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="equal-source") as pool:
        futures = {pool.submit(fetcher, asset, interval, limit): name for name, fetcher in fetchers.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
            except Exception as exc:
                errors[name] = f"{type(exc).__name__}: {exc}"
    if errors:
        detail = " | ".join(f"{name}: {error}" for name, error in sorted(errors.items()))
        status = {"status": "FAIL", "error": detail, "failed_sources": sorted(errors),
                  "available_sources": sorted(results), "required_sources": list(fetchers),
                  "consensus_method": "equal_weight_mean", "fallback_used": False}
        _set_status(asset, interval, status)
        raise RuntimeError(f"Consenso 3 fontes bloqueado para {asset} {interval}; todas as fontes são obrigatórias. {detail}")

    raw_frames = {name: result[0] for name, result in results.items()}
    try:
        selected, validation = _three_source_consensus(raw_frames, asset, interval)
    except Exception as exc:
        _set_status(asset, interval, {"status": "FAIL", "error": f"{type(exc).__name__}: {exc}",
                                     "sources": list(fetchers), "consensus_method": "equal_weight_mean",
                                     "fallback_used": False})
        raise
    validation.update({
        "hyperliquid_pair": results["hyperliquid"][1],
        "binance_pair": results["binance"][1],
        "coinbase_pair": results["coinbase"][1],
        "fallback_used": False,
    })
    _set_status(asset, interval, validation)
    with _last_source_frames_lock:
        _last_source_frames[(asset, interval)] = {name: frame.copy() for name, frame in raw_frames.items()}
    return selected.tail(limit).reset_index(drop=True)



def _book_levels(levels):
    """Normalize exchange level arrays into (price, base quantity) tuples."""
    out = []
    for level in levels or []:
        try:
            if isinstance(level, dict):
                price, size = float(level["px"]), float(level["sz"])
            else:
                price, size = float(level[0]), float(level[1])
            if price > 0 and size > 0:
                out.append((price, size))
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    return out


def _hyperliquid_book(asset):
    pair = _load_spot_markets()[asset]
    payload = _post_info({"type": "l2Book", "coin": pair})
    levels = payload.get("levels", []) if isinstance(payload, dict) else []
    if len(levels) < 2:
        raise RuntimeError(f"Livro Hyperliquid inválido para {asset}.")
    bids, asks = _book_levels(levels[0]), _book_levels(levels[1])
    if not bids or not asks or bids[0][0] >= asks[0][0]:
        raise RuntimeError(f"Livro Hyperliquid sem bid/ask válido para {asset}.")
    return {"bid": bids[0][0], "ask": asks[0][0],
            "buy_depth_usd": asks[0][0] * asks[0][1],
            "sell_depth_usd": bids[0][0] * bids[0][1], "pair": pair}


def _binance_book(asset):
    symbol = _load_binance_markets()[asset]
    response = requests.get(f"{BINANCE_DATA_URL}/api/v3/ticker/bookTicker",
                            params={"symbol": symbol}, timeout=(4, 10), headers=HEADERS)
    response.raise_for_status()
    book = response.json()
    bid, ask = float(book["bidPrice"]), float(book["askPrice"])
    bid_qty, ask_qty = float(book["bidQty"]), float(book["askQty"])
    if min(bid, ask, bid_qty, ask_qty) <= 0 or bid >= ask:
        raise RuntimeError(f"BookTicker Binance inválido para {asset}.")
    return {"bid": bid, "ask": ask, "buy_depth_usd": ask * ask_qty,
            "sell_depth_usd": bid * bid_qty, "pair": symbol}


def _coinbase_book(asset):
    product = COINBASE_PRODUCTS[asset]
    response = _coinbase_get(f"{COINBASE_DATA_URL}/products/{product}/book",
                             params={"level": 1}, headers={"User-Agent": HEADERS["User-Agent"],
                             "Accept": "application/json"}, timeout=(4, 10))
    book = response.json()
    bids, asks = _book_levels(book.get("bids", [])[:1]), _book_levels(book.get("asks", [])[:1])
    if not bids or not asks or bids[0][0] >= asks[0][0]:
        raise RuntimeError(f"Order book Coinbase inválido para {asset}.")
    return {"bid": bids[0][0], "ask": asks[0][0],
            "buy_depth_usd": asks[0][0] * asks[0][1],
            "sell_depth_usd": bids[0][0] * bids[0][1], "pair": product}


def execution_quality(asset, notional_usd, max_spread_bps=None, max_divergence_pct=None):
    """Equal-weight, three-venue top-of-book validation for PAPER fills only."""
    asset = str(asset).upper()
    max_spread_bps = MAX_EXECUTION_SPREAD_BPS if max_spread_bps is None else float(max_spread_bps)
    max_divergence_pct = MAX_BOOK_DIVERGENCE_PCT if max_divergence_pct is None else float(max_divergence_pct)
    if asset not in ASSETS or float(notional_usd) <= 0:
        raise ValueError("Ativo ou notional inválido para validação de execução.")
    fetchers = {"hyperliquid": _hyperliquid_book, "binance": _binance_book,
                "coinbase": _coinbase_book}
    books, errors = {}, {}
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="book-source") as pool:
        futures = {pool.submit(fn, asset): name for name, fn in fetchers.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                books[name] = future.result()
            except Exception as exc:
                errors[name] = f"{type(exc).__name__}: {exc}"
    if errors or len(books) != 3:
        raise RuntimeError("Qualidade de execução bloqueada: as três fontes são obrigatórias; " +
                           " | ".join(f"{name}: {error}" for name, error in sorted(errors.items())))

    metrics = {}
    for name, book in books.items():
        bid, ask = float(book["bid"]), float(book["ask"])
        mid = (bid + ask) / 2.0
        metrics[name] = {"bid": bid, "ask": ask, "mid": mid,
                         "spread_bps": (ask - bid) / mid * 10000.0,
                         "buy_depth_usd": float(book["buy_depth_usd"]),
                         "sell_depth_usd": float(book["sell_depth_usd"]),
                         "pair": book["pair"]}
    mids = [metrics[name]["mid"] for name in fetchers]
    consensus_mid = float(pd.Series(mids).mean())
    pairwise_divergences = {}
    for left, right in (("hyperliquid", "binance"), ("hyperliquid", "coinbase"), ("binance", "coinbase")):
        pairwise_divergences[f"{left}_vs_{right}_pct"] = _symmetric_delta_pct(metrics[left]["mid"], metrics[right]["mid"])
    divergence = max(pairwise_divergences.values())
    spread = max(item["spread_bps"] for item in metrics.values())
    # Require every venue to support the simulated notional at the same depth threshold.
    depth = min(min(item["buy_depth_usd"], item["sell_depth_usd"]) for item in metrics.values())
    if divergence > max_divergence_pct:
        raise RuntimeError(f"Divergência entre livros {asset}: {divergence:.3f}% > {max_divergence_pct:.2f}%.")
    if spread > max_spread_bps:
        spread_detail = " | ".join(f"{name} {metrics[name]['spread_bps']:.1f} bps" for name in fetchers)
        raise RuntimeError(f"Spread excessivo {asset}: {spread_detail}; limite {max_spread_bps:.1f} bps.")
    if depth < float(notional_usd) * MIN_TOP_BOOK_DEPTH_MULTIPLE:
        raise RuntimeError(f"Profundidade insuficiente {asset}: pior melhor-nível entre as três fontes US$ {depth:.2f} para ordem simulada US$ {float(notional_usd):.2f}.")
    estimated_slippage_bps = spread / 2.0
    equal_weight_ask = float(pd.Series([metrics[name]["ask"] for name in fetchers]).mean())
    equal_weight_bid = float(pd.Series([metrics[name]["bid"] for name in fetchers]).mean())
    return {"mid": consensus_mid, "spread_bps": spread,
            "cross_source_divergence_pct": divergence,
            "pairwise_divergences_pct": pairwise_divergences,
            "top_level_depth_usd": depth, "estimated_slippage_bps": estimated_slippage_bps,
            "equal_weight_ask": equal_weight_ask, "equal_weight_bid": equal_weight_bid,
            "paper_buy_price": equal_weight_ask * (1 + estimated_slippage_bps / 10000.0),
            "paper_sell_price": equal_weight_bid * (1 - estimated_slippage_bps / 10000.0),
            "source_weights": {name: 1.0 / 3.0 for name in fetchers},
            "sources": metrics, "consensus_method": "equal_weight_mean_mid"}


def market_snapshot(interval="15m", limit=250):
    frames, errors = {}, {}
    with ThreadPoolExecutor(max_workers=len(ASSETS), thread_name_prefix="market") as pool:
        futures = {pool.submit(candles, asset, interval=interval, limit=limit): asset for asset in ASSETS}
        for future in as_completed(futures):
            asset = futures[future]
            try:
                frames[asset] = future.result()
            except Exception as exc:
                errors[asset] = f"{type(exc).__name__}: {exc}"
    return ({asset: frames[asset] for asset in ASSETS if asset in frames},
            {asset: errors[asset] for asset in ASSETS if asset in errors})


def prices(max_age_seconds=180):
    """Return one shared, fresh 1m-validated price snapshot for all portfolio views.

    Reuses the monitor's persisted snapshot when every asset is fresh. If missing
    or stale, refreshes all assets together; never silently falls back to 15m data.
    """
    import json
    from .store import get, put

    now = datetime.now(timezone.utc)
    cached = {}
    cache_ok = True
    for asset in ASSETS:
        try:
            item = json.loads(get(f"minute_market_{asset}", "{}"))
            stamp = datetime.fromisoformat(str(item.get("read_at", "")).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            age = (now - stamp.astimezone(timezone.utc)).total_seconds()
            price = float(item.get("price", 0))
            if item.get("status") != "OK" or item.get("consensus_method") != "equal_weight_mean" or price <= 0 or age < -30 or age > max_age_seconds:
                cache_ok = False
                break
            cached[asset] = price
        except Exception:
            cache_ok = False
            break
    if cache_ok and len(cached) == len(ASSETS):
        return cached

    frames, errors = market_snapshot(interval="1m", limit=3)
    if errors or any(asset not in frames or frames[asset].empty for asset in ASSETS):
        detail = " | ".join(f"{a}: {e}" for a, e in errors.items())
        raise RuntimeError("Snapshot 1m validado indisponível; cotação vencida não será reutilizada. " + detail)
    statuses = source_health()
    refreshed = {}
    read_at = now.isoformat()
    for asset in ASSETS:
        frame = frames[asset]
        latest = frame.iloc[-1]
        price = float(latest.close)
        if price <= 0:
            raise RuntimeError(f"Preço 1m inválido para {asset}.")
        source = statuses.get(f"{asset}_1m", {})
        payload = {
            "status": source.get("status", "OK"), "price": price,
            "consensus_method": source.get("consensus_method", ""),
            "source_weights": source.get("source_weights", {}),
            "high": float(latest.high), "low": float(latest.low),
            "candle_at": pd.Timestamp(latest.time).tz_convert("UTC").isoformat(),
            "read_at": read_at,
            "analysis_source": source.get("analysis_source", "desconhecida"),
            "validation_source": source.get("validation_source", "desconhecida"),
            "failed_source": source.get("failed_source", ""),
            "fallback_source": source.get("fallback_source", ""),
        }
        if payload["status"] not in {"OK", "OK_WITH_FALLBACK"}:
            raise RuntimeError(f"Validação de preço não está OK para {asset}: {payload['status']}.")
        put(f"minute_market_{asset}", json.dumps(payload, ensure_ascii=False))
        refreshed[asset] = price
    put("minute_monitor_last_at", read_at)
    put("minute_monitor_status", "OK")
    put("minute_monitor_errors", "")
    return refreshed
