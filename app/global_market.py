"""Read-only global crypto market audit using CoinGecko and CoinMarketCap.

This module is informational only. Its data never enters strategy scores,
entry eligibility, position sizing, execution prices, or risk calculations.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
import json
import logging
import os
import time

import requests

from .version import APP_VERSION

logger = logging.getLogger(__name__)

ASSETS = ("SOL", "HYPE", "BTC")
COINGECKO_IDS = {"SOL": "solana", "HYPE": "hyperliquid", "BTC": "bitcoin"}
COINMARKETCAP_IDS = {"SOL": "5426", "HYPE": "32196", "BTC": "1"}
COINGECKO_URL = "https://api.coingecko.com/api/v3/coins/markets"
CMC_PUBLIC_URL = "https://pro-api.coinmarketcap.com/public-api/v3/cryptocurrency/quotes/latest"
CMC_PRO_URL = "https://pro-api.coinmarketcap.com/v3/cryptocurrency/quotes/latest"
REQUEST_TIMEOUT = (4, 10)
CACHE_TTL_SECONDS = max(300, int(os.getenv("GLOBAL_MARKET_CACHE_TTL_SECONDS", "900")))
MAX_DATA_AGE_SECONDS = max(900, int(os.getenv("GLOBAL_MARKET_MAX_AGE_SECONDS", "3600")))
PRICE_DIVERGENCE_WARNING_PCT = max(0.1, min(5.0, float(os.getenv("GLOBAL_MARKET_PRICE_DIVERGENCE_PCT", "1.0"))))

_lock = Lock()
_last_fetch_monotonic = 0.0
_cached_snapshot = None


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _number(value):
    try:
        result = float(value)
        if result != result or result in (float("inf"), float("-inf")):
            return None
        return result
    except (TypeError, ValueError):
        return None


def _parse_cg(payload):
    if not isinstance(payload, list):
        raise ValueError("CoinGecko retornou formato inesperado")
    by_id = {str(item.get("id", "")): item for item in payload if isinstance(item, dict)}
    result = {}
    for asset, coin_id in COINGECKO_IDS.items():
        item = by_id.get(coin_id)
        if not item:
            continue
        price = _number(item.get("current_price"))
        volume = _number(item.get("total_volume"))
        market_cap = _number(item.get("market_cap"))
        if price is None or price <= 0 or volume is None or volume < 0:
            continue
        result[asset] = {
            "price": price,
            "volume_24h_usd": volume,
            "market_cap_usd": market_cap,
            "change_24h_pct": _number(item.get("price_change_percentage_24h")),
            "change_7d_pct": _number(item.get("price_change_percentage_7d_in_currency")),
            "last_updated": item.get("last_updated"),
        }
    return result


def _parse_cmc(payload):
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, list):
        by_id = {str(item.get("id")): item for item in data if isinstance(item, dict)}
    elif isinstance(data, dict):
        by_id = data
    else:
        raise ValueError("CoinMarketCap retornou formato inesperado")
    result = {}
    for asset, coin_id in COINMARKETCAP_IDS.items():
        item = by_id.get(coin_id)
        if isinstance(item, list):
            item = item[0] if item else None
        if not isinstance(item, dict):
            continue
        quote_map = item.get("quote") or {}
        if isinstance(quote_map, list):
            usd = next((q for q in quote_map if isinstance(q, dict) and str(q.get("symbol", "USD")).upper() == "USD"), {})
        else:
            usd = quote_map.get("USD") or {}
        price = _number(usd.get("price"))
        volume = _number(usd.get("volume_24h"))
        market_cap = _number(usd.get("market_cap"))
        if price is None or price <= 0 or volume is None or volume < 0:
            continue
        result[asset] = {
            "price": price,
            "volume_24h_usd": volume,
            "volume_24h_reported_usd": _number(usd.get("volume_24h_reported")),
            "cex_volume_24h_usd": _number(usd.get("cex_volume_24h")),
            "dex_volume_24h_usd": _number(usd.get("dex_volume_24h")),
            "market_cap_usd": market_cap,
            "change_24h_pct": _number(usd.get("percent_change_24h")),
            "change_7d_pct": _number(usd.get("percent_change_7d")),
            "last_updated": usd.get("last_updated") or item.get("last_updated"),
        }
    return result


def _fetch_coingecko():
    headers = {"Accept": "application/json", "User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper"}
    api_key = os.getenv("COINGECKO_API_KEY", "").strip()
    if api_key:
        headers["x-cg-demo-api-key"] = api_key
    response = requests.get(
        COINGECKO_URL,
        params={
            "vs_currency": "usd",
            "ids": ",".join(COINGECKO_IDS.values()),
            "price_change_percentage": "24h,7d",
        },
        headers=headers,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    return _parse_cg(response.json())


def _fetch_cmc():
    api_key = os.getenv("CMC_API_KEY", "").strip()
    if api_key:
        url = CMC_PRO_URL
        headers = {"X-CMC_PRO_API_KEY": api_key, "Accept": "application/json"}
    else:
        # CMC documents this public, keyless route for quotes/latest.
        url = CMC_PUBLIC_URL
        headers = {"Accept": "application/json"}
    response = requests.get(
        url,
        params={"id": ",".join(COINMARKETCAP_IDS.values()), "convert": "USD", "skip_invalid": "true"},
        headers=headers,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    status = payload.get("status", {}) if isinstance(payload, dict) else {}
    if status and int(status.get("error_code") or 0) != 0:
        raise RuntimeError(f"CMC API error {status.get('error_code')}: {status.get('error_message')}")
    return _parse_cmc(payload)


def _timestamp_age_seconds(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _local_reference_prices():
    """Read only the existing fresh, validated 1m exchange snapshot from SQLite."""
    try:
        from .store import get
        refs = {}
        for asset in ASSETS:
            item = json.loads(get(f"minute_market_{asset}", "{}"))
            price = _number(item.get("price"))
            age = _timestamp_age_seconds(item.get("read_at"))
            if item.get("status") in {"OK", "OK_WITH_FALLBACK"} and price and price > 0 and age is not None and age <= 180:
                refs[asset] = {"price": price, "last_updated": item.get("read_at"), "age_seconds": int(age)}
        return refs
    except Exception:
        logger.exception("Não foi possível ler o snapshot local validado para comparação global")
        return {}


def _divergence_pct(a, b):
    if a is None or b is None or a <= 0 or b <= 0:
        return None
    return abs(a - b) / ((a + b) / 2.0) * 100.0


def _build_snapshot():
    checked_at = _utc_now()
    providers = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            "coingecko": pool.submit(_fetch_coingecko),
            "coinmarketcap": pool.submit(_fetch_cmc),
        }
        for name, future in futures.items():
            try:
                data = future.result()
                ages = [_timestamp_age_seconds(item.get("last_updated")) for item in data.values()]
                known_ages = [age for age in ages if age is not None]
                stale = bool(known_ages) and min(known_ages) > MAX_DATA_AGE_SECONDS
                freshness_unknown = bool(data) and not known_ages
                provider_status = "EMPTY" if not data else ("STALE" if stale else ("FRESHNESS_UNKNOWN" if freshness_unknown else "OK"))
                providers[name] = {
                    "status": provider_status,
                    "assets": data,
                    "error": None,
                    "max_age_seconds": int(max(known_ages)) if known_ages else None,
                }
            except Exception as exc:
                providers[name] = {
                    "status": "ERROR",
                    "assets": {},
                    "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                }
                logger.warning("Auditoria global %s indisponível: %s", name, providers[name]["error"])

    assets = {}
    local_refs = _local_reference_prices()
    for asset in ASSETS:
        cg = providers.get("coingecko", {}).get("assets", {}).get(asset)
        cmc = providers.get("coinmarketcap", {}).get("assets", {}).get(asset)
        local = local_refs.get(asset)
        price_div = _divergence_pct(cg.get("price") if cg else None, cmc.get("price") if cmc else None)
        cg_local_div = _divergence_pct(cg.get("price") if cg else None, local.get("price") if local else None)
        cmc_local_div = _divergence_pct(cmc.get("price") if cmc else None, local.get("price") if local else None)
        volume_div = _divergence_pct(cg.get("volume_24h_usd") if cg else None, cmc.get("volume_24h_usd") if cmc else None)
        price_state = "NOT_COMPARABLE" if price_div is None else (
            "DIVERGENCE" if price_div > PRICE_DIVERGENCE_WARNING_PCT else "AGREEMENT"
        )
        assets[asset] = {
            "coingecko": cg,
            "coinmarketcap": cmc,
            "exchange_reference": local,
            "coingecko_vs_exchange_pct": cg_local_div,
            "coinmarketcap_vs_exchange_pct": cmc_local_div,
            "price_divergence_pct": price_div,
            "price_status": price_state,
            "volume_divergence_pct": volume_div,
            # Aggregators have overlapping venues/methodologies: volume divergence is informational only.
            "volume_status": "INFORMATIONAL_ONLY" if volume_div is not None else "NOT_COMPARABLE",
        }
    ok_count = sum(1 for item in providers.values() if item.get("status") == "OK")
    return {
        "checked_at": checked_at,
        "status": "OK" if ok_count == 2 else ("PARTIAL" if ok_count == 1 else "UNAVAILABLE"),
        "providers_ok": ok_count,
        "providers_total": 2,
        "providers": providers,
        "assets": assets,
        "policy": "Somente auditoria informativa; não altera score, elegibilidade, preços de execução, sizing ou risco.",
    }


def collect_global_market(force=False):
    """Return a cached or newly fetched global-market audit snapshot."""
    global _last_fetch_monotonic, _cached_snapshot
    now = time.monotonic()
    with _lock:
        if not force and _cached_snapshot is not None and now - _last_fetch_monotonic < CACHE_TTL_SECONDS:
            return _cached_snapshot
        snapshot = _build_snapshot()
        _cached_snapshot = snapshot
        _last_fetch_monotonic = time.monotonic()
        try:
            from .store import put
            put("global_market_last_snapshot", json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")))
            put("global_market_last_status", snapshot["status"])
            put("global_market_last_checked_at", snapshot["checked_at"])
        except Exception:
            logger.exception("Não foi possível persistir o snapshot da auditoria global")
        return snapshot


def last_global_market_snapshot():
    """Return in-memory or persisted last snapshot without network access."""
    global _cached_snapshot
    if _cached_snapshot is not None:
        return _cached_snapshot
    try:
        from .store import get
        raw = get("global_market_last_snapshot", "")
        if raw:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                _cached_snapshot = parsed
                return parsed
    except Exception:
        logger.exception("Falha ao ler snapshot persistido da auditoria global")
    return None


def format_global_market(snapshot):
    """Format an audit snapshot for Telegram; no strategy recommendations."""
    if not snapshot:
        return "🌐 AUDITORIA GLOBAL — ainda não há snapshot."
    lines = [
        "🌐 AUDITORIA GLOBAL DE MERCADO — COINGECKO + COINMARKETCAP",
        f"🕒 Consulta: {snapshot.get('checked_at', 'N/D')} (UTC)",
        f"📡 Estado: {snapshot.get('status', 'N/D')} | fontes disponíveis: {snapshot.get('providers_ok', 0)}/{snapshot.get('providers_total', 2)}",
    ]
    for name in ("coingecko", "coinmarketcap"):
        provider = snapshot.get("providers", {}).get(name, {})
        status = provider.get("status", "N/D")
        detail = f"{name}: {status}"
        if provider.get("max_age_seconds") is not None:
            detail += f" | dado mais antigo há {provider['max_age_seconds']}s"
        if provider.get("error"):
            detail += f" — {provider['error']}"
        lines.append(detail)
    for asset in ASSETS:
        item = snapshot.get("assets", {}).get(asset, {})
        lines.append(f"\n🔹 {asset}")
        for key, label in (("coingecko", "CoinGecko"), ("coinmarketcap", "CoinMarketCap")):
            source = item.get(key)
            if not source:
                lines.append(f"• {label}: indisponível")
                continue
            lines.append(
                f"• {label}: preço US$ {source['price']:,.6f} | volume 24h US$ {source['volume_24h_usd']:,.0f} | "
                f"market cap US$ {source['market_cap_usd']:,.0f} | variação 24h {source.get('change_24h_pct') if source.get('change_24h_pct') is not None else 'N/D'}%"
            )
        local = item.get("exchange_reference")
        if local:
            lines.append(f"• Referência exchange validada: US$ {local['price']:,.6f} | snapshot há {local.get('age_seconds', 'N/D')}s")
            cg_local = item.get("coingecko_vs_exchange_pct")
            cmc_local = item.get("coinmarketcap_vs_exchange_pct")
            if cg_local is not None:
                lines.append(f"• CoinGecko vs exchange: {cg_local:.3f}%")
            if cmc_local is not None:
                lines.append(f"• CoinMarketCap vs exchange: {cmc_local:.3f}%")
        else:
            lines.append("• Referência exchange validada: indisponível ou snapshot 1m vencido")
        price_div = item.get("price_divergence_pct")
        volume_div = item.get("volume_divergence_pct")
        lines.append(
            f"• Divergência de preço: {price_div:.3f}% ({item.get('price_status')})"
            if price_div is not None else "• Divergência de preço: não comparável"
        )
        lines.append(
            f"• Diferença de volume 24h: {volume_div:.1f}% (informativa; metodologias/agregações podem divergir)"
            if volume_div is not None else "• Diferença de volume 24h: não comparável"
        )
    lines += [
        "\nℹ️ Volume 24h agregado não substitui volume de candles 4h/1d nem valida volume de uma exchange específica.",
        "ℹ️ CoinGecko e CoinMarketCap podem agregar mercados sobrepostos; não são duas confirmações independentes.",
        "🛡️ Auditoria somente informativa: não altera score, sinais, elegibilidade, preços de execução, alocação ou risco.",
    ]
    return "\n".join(lines)
