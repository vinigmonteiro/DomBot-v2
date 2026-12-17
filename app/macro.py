"""Free macroeconomic and geopolitical context for DomBot (read-only, PAPER).

Sources: Federal Reserve monetary-policy RSS, BLS RSS/API v1, and GDELT DOC 2.0.
Headlines are context, not causal proof or standalone trade signals.
"""
from __future__ import annotations

import logging
import os
import re
import json
import time
import socket
import ssl
from datetime import datetime, timezone
from threading import Lock
from urllib.parse import urlparse, urlencode, urlunparse, parse_qsl
from requests.adapters import HTTPAdapter, TimeoutSauce
from .version import APP_VERSION

import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
import requests

log = logging.getLogger(__name__)

FED_FEED = "https://www.federalreserve.gov/feeds/press_monetary.xml"
BLS_FEED = "https://www.bls.gov/feed/bls_latest.rss"
BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BEA_API = "https://apps.bea.gov/api/data"
BEA_API_KEY = os.getenv("BEA_API_KEY", "").strip()
GDELT_API = "https://api.gdeltproject.org/api/v2/doc/doc"
BBC_WORLD_FEED = "https://feeds.bbci.co.uk/news/world/rss.xml"
BLS_SERIES = {
    "LNS14000000": "Taxa de desemprego dos EUA",
    "CES0000000001": "Emprego não agrícola (payroll) dos EUA",
    "CUUR0000SA0": "CPI — índice não dessazonalizado",
    "CUSR0000SA0": "CPI — inflação ao consumidor (dessazonalizado)",
    "CUSR0000SA0L1E": "Núcleo do CPI — exclui alimentos e energia",
}

CACHE_SECONDS = 900
GDELT_CACHE_MAX_AGE_SECONDS = 1800
GDELT_429_COOLDOWN_SECONDS = max(900, int(os.getenv("GDELT_429_COOLDOWN_SECONDS", "1800")))
GDELT_ERROR_COOLDOWN_SECONDS = max(300, int(os.getenv("GDELT_ERROR_COOLDOWN_SECONDS", "600")))
GDELT_CACHE_STATE_KEY = "macro.gdelt_state.v1"
BLS_CACHE_STATE_KEY = "macro.bls_state.v1"
BLS_CACHE_TTL_SECONDS = max(3600, int(os.getenv("BLS_CACHE_TTL_SECONDS", "21600")))
BLS_STALE_MAX_AGE_SECONDS = max(BLS_CACHE_TTL_SECONDS, int(os.getenv("BLS_STALE_MAX_AGE_SECONDS", "172800")))
# TLS negotiation occurs inside urllib3's connect phase. A 5s connect timeout
# was expiring during TLS before the 20s response-read timeout could apply.
# Enforce a 15s floor even if an older Render variable still says 5.
GDELT_CONNECT_TIMEOUT_SECONDS = max(15, int(os.getenv("GDELT_CONNECT_TIMEOUT_SECONDS", "15")))
GDELT_READ_TIMEOUT_SECONDS = max(15, int(os.getenv("GDELT_READ_TIMEOUT_SECONDS", "20")))
GDELT_PROBE_TIMEOUT_SECONDS = max(10, min(20, int(os.getenv("GDELT_PROBE_TIMEOUT_SECONDS", "15"))))
GDELT_FALLBACK_MAX_AGE_HOURS = max(1, min(48, int(os.getenv("GDELT_FALLBACK_MAX_AGE_HOURS", "24"))))
BEA_TIMEOUT = (5, 20)
BEA_MAX_ATTEMPTS = 4
BEA_CACHE_MAX_AGE_SECONDS = 48 * 3600
_bea_cache = {"at": 0.0, "items": []}
FED_MAX_AGE_DAYS = 30
_cache = {"at": 0.0, "data": None}
_gdelt_cache = {"at": 0.0, "items": []}
_gdelt_circuit = {"until": 0.0, "reason": None}
_gdelt_state_loaded = False
_gdelt_diagnostics = {"attempts": 0, "timeout_seconds": {"connect": GDELT_CONNECT_TIMEOUT_SECONDS, "read": GDELT_READ_TIMEOUT_SECONDS}, "transport_timeout_seconds": None, "attempt_duration_seconds": None, "total_duration_seconds": None, "last_exception_type": None, "last_exception": None, "exception_chain": [], "request_host": "api.gdeltproject.org", "proxy_configured": False, "proxy_hosts": [], "connectivity_probe": None, "fallback_filter_counts": {}}
_lock = Lock()

FED_TERMS = ("fomc", "federal funds", "monetary policy", "interest rate", "policy rate", "inflation", "balance sheet", "quantitative tightening", "quantitative easing", "reserve balances", "repo operations")
MACRO_TERMS = ("inflation", "consumer price", "cpi", "ppi", "producer price", "pce", "payroll", "employment", "unemployment", "wage", "compensation", "labor cost", "productivity", "job openings", "federal reserve", "interest rate", "fomc", "treasury", "gross domestic product", "gdp")
GEO_TERMS = ("war", "invasion", "missile", "military", "airstrike", "attack", "conflict", "sanction", "blockade", "ceasefire", "nuclear", "coup", "strait of hormuz", "taiwan")
HIGH_RISK_TERMS = ("invasion", "airstrike", "missile attack", "missile strike", "military escalation", "nuclear threat", "strait of hormuz", "major sanctions", "emergency rate hike", "unscheduled fomc", "bank collapse", "sovereign default", "exchange insolvency", "exchange hack", "exchange exploit", "bank failure")
CAUTION_TERMS = ("war", "attack", "sanction", "blockade", "tariff", "hawkish", "rate hike", "inflation accelerates", "hotter than expected", "unemployment jumps", "banking crisis", "liquidity crisis", "oil supply", "shipping disruption", "trade restriction", "export ban", "financial sanctions", "oil export ban", "energy infrastructure attack")

# A geopolitical headline is retained only when it has an identifiable transmission
# channel to financial markets. Generic violence, crime, local politics and social
# disputes are deliberately excluded even when they contain words such as war/conflict.
MARKET_CHANNEL_TERMS = (
    "oil", "crude", "brent", "wti", "natural gas", "lng", "energy supply", "energy market",
    "strait of hormuz", "red sea", "suez canal", "shipping route", "maritime trade",
    "supply chain", "global trade", "trade route", "export ban", "trade restriction",
    "tariff", "financial sanctions", "secondary sanctions", "central bank", "interest rate",
    "inflation", "currency", "foreign exchange", "treasury", "bond market", "stock market",
    "financial market", "banking system", "liquidity", "sovereign debt", "default",
    "bitcoin", "crypto", "cryptocurrency", "digital asset", "stablecoin", "crypto exchange",
    "etf", "sec", "cftc", "crypto regulation", "token", "blockchain", "solana", "hyperliquid",
)
# Geopolitical stories require a specific, plausible transmission mechanism.
# Broad words such as "market", "warned" or "announced" are not sufficient.
GEO_MARKET_TRANSMISSION_TERMS = (
    "oil", "crude", "brent", "wti", "natural gas", "lng", "energy supply",
    "energy infrastructure", "oil facility", "pipeline", "strait of hormuz",
    "red sea", "suez canal", "shipping route", "maritime trade", "shipping attacked",
    "port closed", "blockade", "supply chain", "global trade", "trade route",
    "export ban", "trade restriction", "tariff", "financial sanctions", "secondary sanctions",
    "currency", "foreign exchange", "treasury", "bond market", "stock market",
    "financial market", "banking system", "liquidity", "sovereign debt", "default",
    "bitcoin", "crypto", "cryptocurrency", "digital asset", "stablecoin", "crypto exchange",
    "crypto regulation", "solana", "hyperliquid",
)
DIRECT_MARKET_TERMS = (
    "central bank", "fomc", "federal reserve", "interest rate", "inflation", "cpi", "ppi",
    "pce", "payroll", "unemployment", "employment report", "gdp", "treasury yield",
    "bond auction", "bank failure", "bank collapse", "liquidity crisis", "credit crunch",
    "sovereign default", "debt ceiling", "financial sanctions", "tariff", "trade war",
    "crypto regulation", "bitcoin etf", "spot etf", "stablecoin", "crypto exchange",
    "exchange hack", "exchange exploit", "exchange insolvency", "digital asset",
    "bitcoin", "ethereum", "solana", "hyperliquid",
)
GEO_ESCALATION_TERMS = (
    "war", "invasion", "missile", "airstrike", "military escalation", "blockade",
    "sanction", "sanctions", "troops crossed", "strait of hormuz", "red sea", "naval attack",
    "port closed", "shipping attacked", "energy infrastructure", "oil facility", "pipeline",
)
BLS_RELEASE_TERMS = ("consumer price", "cpi", "producer price", "ppi", "employment situation", "payroll", "unemployment", "job openings", "wages", "compensation costs", "productivity", "labor costs", "import prices", "export prices")
FED_EVENT_TERMS = ("statement", "decision", "rate", "projections", "minutes", "monetary policy", "balance sheet", "reserve", "repo", "discount rate", "guidance", "policy implementation")


def _published(entry):
    parsed = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if parsed:
        try:
            return datetime(*parsed[:6], tzinfo=timezone.utc).isoformat()
        except Exception:
            pass
    return datetime.now(timezone.utc).isoformat()


def _severity(text):
    t = text.lower()
    if any(term in t for term in HIGH_RISK_TERMS):
        return "ALTO"
    if any(term in t for term in CAUTION_TERMS):
        return "MODERADO"
    return "BAIXO"


def _category(text, source):
    t = text.lower()
    if source == "FED" or any(x in t for x in ("fomc", "federal reserve", "interest rate", "monetary policy", "treasury")):
        return "POLÍTICA MONETÁRIA"
    if source in ("BLS", "BLS API") or any(x in t for x in ("cpi", "inflation", "payroll", "employment", "unemployment", "producer price", "pce")):
        return "INFLAÇÃO / EMPREGO"
    if source == "BEA" or any(x in t for x in ("gross domestic product", "gdp", "pce")):
        return "DADOS MACROECONÔMICOS"
    if any(x in t for x in ("crypto", "cryptocurrency", "bitcoin", "digital asset", "stablecoin", "solana", "hyperliquid", "blockchain")):
        return "MERCADO CRIPTO"
    if any(x in t for x in ("bank", "liquidity", "credit crunch", "sovereign debt", "default", "financial sanctions")):
        return "SISTEMA FINANCEIRO / LIQUIDEZ"
    if any(x in t for x in GEO_TERMS):
        return "GEOPOLÍTICA / COMÉRCIO / ENERGIA"
    return "MERCADOS FINANCEIROS"


def is_market_relevant(item_or_text, source=None):
    """Strict market-impact gate shared by ingestion and historical cleanup."""
    if isinstance(item_or_text, dict):
        item = item_or_text
        # Never trust a previously attached boolean for news: re-evaluate the
        # actual headline/summary at every ingestion and fallback boundary.
        text = f"{item.get('title', '')} {item.get('summary', '')}"
        source = str(item.get("source", source or ""))
        category = str(item.get("category", ""))
        # Official numeric observations are retained as macro indicators, not news.
        if source in ("BLS API", "BEA") or category in ("DADO ECONÔMICO", "PCE / PIB — DADO OFICIAL"):
            return True
    else:
        text = str(item_or_text or "")
        category = ""
    t = text.lower()
    src = str(source or "")
    if src == "FED":
        return any(term in t for term in FED_TERMS) and any(term in t for term in FED_EVENT_TERMS)
    if src == "BLS":
        return any(term in t for term in BLS_RELEASE_TERMS)
    if src in ("GDELT", "BBC World RSS (fallback)"):
        direct = any(term in t for term in DIRECT_MARKET_TERMS)
        geopolitical = any(term in t for term in GEO_ESCALATION_TERMS)
        transmission = any(term in t for term in GEO_MARKET_TRANSMISSION_TERMS)
        return direct or (geopolitical and transmission)
    # Unknown news sources must explicitly identify a financial/crypto market channel.
    return any(term in t for term in DIRECT_MARKET_TERMS) or any(term in t for term in MARKET_CHANNEL_TERMS)


def _normalize_date(value):
    if not value:
        return None
    raw = str(value).strip()
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        return datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat()
    except Exception:
        pass
    try:
        return parsedate_to_datetime(raw).astimezone(timezone.utc).isoformat()
    except Exception:
        return None


def _item(title, url, source, published_at=None, summary=""):
    title = re.sub(r"\s+", " ", str(title or "")).strip()[:400]
    if not title:
        return None
    combined = f"{title} {summary}"
    if not is_market_relevant(combined, source):
        return None
    category = _category(combined, source)
    return {
        "title": title, "url": str(url or ""), "source": source,
        "category": category, "severity": _severity(combined),
        "market_relevant": True,
        "impact_channel": category,
        "direction": "INDEFINIDO",
        "published_at": _normalize_date(published_at),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "summary": re.sub(r"\s+", " ", str(summary or "")).strip()[:800],
    }


def _read_rss(url, source, timeout=(3, 7)):
    response = requests.get(url, headers={"User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper"}, timeout=timeout)
    response.raise_for_status()
    root = ET.fromstring(response.content)
    out = []
    entries = root.findall(".//item")
    if not entries:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entries = root.findall(".//a:entry", ns)
    for entry in entries[:30]:
        def child_text(name):
            node = entry.find(name)
            if node is None:
                node = entry.find("{http://www.w3.org/2005/Atom}" + name)
            return (node.text or "").strip() if node is not None else ""
        title = child_text("title")
        link = child_text("link")
        if not link:
            node = entry.find("{http://www.w3.org/2005/Atom}link")
            link = node.attrib.get("href", "") if node is not None else ""
        published = (child_text("pubDate") or child_text("published") or child_text("updated")
                     or child_text("date") or child_text("{http://purl.org/dc/elements/1.1/}date"))
        published_at = _normalize_date(published)
        summary = child_text("description") or child_text("summary")
        item = _item(title, link, source, published_at, summary)
        if item:
            out.append(item)
    return out


def _period_key(point):
    return (int(point.get("year", 0)), int(str(point.get("period", "M00"))[1:] or 0))


def _fetch_bls_latest():
    """Fetch public BLS observations and calculate CPI monthly/annual changes."""
    year = datetime.now(timezone.utc).year
    payload = {"seriesid": list(BLS_SERIES), "startyear": str(year - 1), "endyear": str(year)}
    response = requests.post(BLS_API, json=payload, headers={"User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper"}, timeout=(3, 10))
    response.raise_for_status()
    data = response.json()
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError("BLS API não confirmou REQUEST_SUCCEEDED: " + "; ".join(data.get("message", [])[:2]))
    out = []
    for series in data.get("Results", {}).get("series", []):
        sid = series.get("seriesID")
        points = [p for p in series.get("data", []) if str(p.get("period", "")).startswith("M") and p.get("period") != "M13"]
        valid_points = []
        for candidate in points:
            try:
                numeric = float(candidate.get("value"))
                if __import__("math").isfinite(numeric):
                    valid_points.append(candidate)
            except (TypeError, ValueError):
                continue
        points = sorted(valid_points, key=_period_key)
        if not points:
            continue
        point = points[-1]
        observation = f"{point.get('year')}-{point.get('period')}"
        raw_value = point.get("value")
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            # BLS usa '-' quando a observação não está disponível; isso não invalida
            # as outras séries da mesma resposta.
            continue
        if not __import__("math").isfinite(value):
            continue
        if sid == "LNS14000000":
            display_value = f"{value:.1f}%".replace(".", ",")
            unit_note = "Unidade: percentual da força de trabalho."
        elif sid == "CES0000000001":
            display_value = f"{value:,.0f}".replace(",", ".") + " mil (≈" + f"{value / 1000:.1f}".replace(".", ",") + " milhões)"
            unit_note = "Unidade da série BLS: milhares de empregos não agrícolas."
        else:
            display_value = f"{value:.3f}".replace(".", ",") + " pontos de índice"
            unit_note = "Unidade: nível de índice de preços; não é uma taxa percentual de inflação."
        title = f"{BLS_SERIES.get(sid, sid)}: {display_value} ({observation})"
        summary = ("Última observação mensal numérica disponível; o período entre parênteses é o mês observado, "
                   "não a data de publicação. " + unit_note)
        if sid in ("CUUR0000SA0", "CUSR0000SA0", "CUSR0000SA0L1E"):
            lookup = {}
            for candidate in points:
                try:
                    candidate_value = float(candidate.get("value"))
                    if __import__("math").isfinite(candidate_value):
                        lookup[_period_key(candidate)] = candidate_value
                except (TypeError, ValueError):
                    continue
            year_num, month_num = _period_key(point)
            prior_month = (year_num - 1, 12) if month_num == 1 else (year_num, month_num - 1)
            prior_year = (year_num - 1, month_num)
            changes = []
            if prior_month in lookup and lookup[prior_month]:
                changes.append(f"mensal {((value / lookup[prior_month]) - 1) * 100:+.2f}%")
            if prior_year in lookup and lookup[prior_year]:
                changes.append(f"anual {((value / lookup[prior_year]) - 1) * 100:+.2f}%")
            if changes:
                summary += " Variação do índice: " + "; ".join(changes) + "."
            else:
                summary += " Variação mensal/anual indisponível por falta de período comparável."
        out.append({"title": title, "url": "https://www.bls.gov/data/" + sid, "source": "BLS API",
                    "category": "DADO ECONÔMICO", "severity": "INFORMATIVO", "market_relevant": True,
                    "impact_channel": "INFLAÇÃO / EMPREGO", "direction": "INDEFINIDO", "published_at": None, "event_date": observation,
                    "fetched_at": datetime.now(timezone.utc).isoformat(), "summary": summary})
    if not out:
        raise RuntimeError("BLS API não retornou observações mensais utilizáveis.")
    return out


def _bls_latest():
    """Use a persistent success cache to avoid burning the BLS daily request quota."""
    cache = None
    try:
        from .store import db
        with db() as conn:
            row = conn.execute("SELECT v FROM state WHERE k=?", (BLS_CACHE_STATE_KEY,)).fetchone()
        if row:
            cache = json.loads(row[0])
    except Exception as exc:
        log.warning("Cache BLS indisponível: %s", type(exc).__name__)
    now = time.time()
    if cache and isinstance(cache.get("items"), list):
        age = max(0.0, now - float(cache.get("cached_at", 0) or 0))
        if age <= BLS_CACHE_TTL_SECONDS:
            return [dict(item) for item in cache["items"] if isinstance(item, dict)]
    try:
        items = _fetch_bls_latest()
        payload = {"cached_at": now, "items": items}
        try:
            from .store import db
            with db() as conn:
                conn.execute("INSERT INTO state(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                             (BLS_CACHE_STATE_KEY, json.dumps(payload, ensure_ascii=False)))
        except Exception as exc:
            log.warning("Não foi possível persistir cache BLS: %s", type(exc).__name__)
        return items
    except Exception:
        if cache and isinstance(cache.get("items"), list):
            age = max(0.0, now - float(cache.get("cached_at", 0) or 0))
            if age <= BLS_STALE_MAX_AGE_SECONDS:
                stale = []
                for raw in cache["items"]:
                    if not isinstance(raw, dict):
                        continue
                    item = dict(raw)
                    item["stale"] = True
                    item["cache_age_seconds"] = int(age)
                    item["summary"] = (item.get("summary", "") + f" | Cache BLS de {int(age)}s; dado de contexto desatualizado, não conta como fonte atual disponível.").strip(" |")
                    stale.append(item)
                if stale:
                    return stale
        raise


def _bea_api_request(dataset_name, table_name, frequency, years):
    if not BEA_API_KEY:
        raise RuntimeError("BEA_API_KEY não configurada; a API oficial do BEA exige chave de usuário.")
    params = {
        "UserID": BEA_API_KEY, "method": "GetData", "datasetname": dataset_name,
        "TableName": table_name, "Frequency": frequency,
        "Year": ",".join(str(y) for y in years), "ResultFormat": "JSON",
    }
    last_error = None
    for attempt in range(BEA_MAX_ATTEMPTS):
        try:
            response = requests.get(BEA_API, params=params,
                                    headers={"User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper"}, timeout=BEA_TIMEOUT)
            if getattr(response, "status_code", None) == 503 and attempt < BEA_MAX_ATTEMPTS - 1:
                retry_after = response.headers.get("Retry-After") if getattr(response, "headers", None) else None
                try:
                    delay = min(12.0, max(1.0, float(retry_after))) if retry_after else min(8.0, 2.0 ** (attempt + 1))
                except (TypeError, ValueError):
                    delay = min(8.0, 2.0 ** (attempt + 1))
                time.sleep(delay)
                continue
            response.raise_for_status()
            payload = response.json().get("BEAAPI", {})
            results = payload.get("Results", {})
            errors = results.get("Error", [])
            if errors:
                errors = errors if isinstance(errors, list) else [errors]
                descriptions = [str(e.get("APIErrorDescription", e)) if isinstance(e, dict) else str(e) for e in errors[:2]]
                raise RuntimeError("BEA API: " + "; ".join(descriptions))
            rows = results.get("Data", [])
            if not isinstance(rows, list) or not rows:
                raise RuntimeError(f"BEA API não retornou dados para {table_name}.")
            return rows
        except requests.HTTPError as exc:
            last_error = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            # Nunca propagar a URL completa: ela contém o UserID da BEA.
            if status == 503 and attempt < BEA_MAX_ATTEMPTS - 1:
                time.sleep(min(8.0, 2.0 ** (attempt + 1)))
                continue
            raise RuntimeError(f"BEA HTTP {status or 'erro'} em {table_name}; UserID ocultado.") from None
        except Exception as exc:
            last_error = exc
            if attempt < BEA_MAX_ATTEMPTS - 1 and isinstance(exc, (requests.Timeout, requests.ConnectionError)):
                time.sleep(min(8.0, 2.0 ** (attempt + 1)))
                continue
            raise
    raise RuntimeError(f"BEA indisponível após {BEA_MAX_ATTEMPTS} tentativas para {table_name}.") from last_error


def _bea_nipa_items_live():
    """Fetch BEA tables independently so one HTTP 503 cannot discard valid data."""
    current_year = datetime.now(timezone.utc).year
    years = (current_year - 1, current_year)
    out, failures = [], []

    def emit_latest(rows, line_number, title, url, change_label=None):
        matches = [r for r in rows if str(r.get("LineNumber", "")).strip() == str(line_number)]
        matches = [r for r in matches if r.get("DataValue") not in (None, "", "--")]
        if not matches:
            raise RuntimeError(f"BEA não retornou linha {line_number} para {title}.")
        def period_key(row):
            raw = str(row.get("TimePeriod", ""))
            nums = re.findall(r"\d+", raw)
            return tuple(int(n) for n in nums) if nums else (0,)
        row = max(matches, key=period_key)
        period = str(row.get("TimePeriod", "desconhecido"))
        value = float(str(row.get("DataValue", "")).replace(",", ""))
        label = f"{title}: {value:.2f}% ({period})" if change_label else f"{title}: {value:.3f} ({period})"
        summary = f"Observação efetiva publicada pelo BEA. Período observado: {period}; não representa surpresa frente ao consenso."
        if not change_label and "M" in period:
            match = re.match(r"^(\d{4})M(\d{1,2})$", period)
            if match:
                year_num, month_num = int(match.group(1)), int(match.group(2))
                history = {}
                for candidate in matches:
                    parsed = re.match(r"^(\d{4})M(\d{1,2})$", str(candidate.get("TimePeriod", "")))
                    if parsed:
                        try:
                            history[(int(parsed.group(1)), int(parsed.group(2)))] = float(str(candidate.get("DataValue", "")).replace(",", ""))
                        except (TypeError, ValueError):
                            continue
                previous_month = (year_num - 1, 12) if month_num == 1 else (year_num, month_num - 1)
                previous_year = (year_num - 1, month_num)
                changes = []
                if previous_month in history and history[previous_month]:
                    changes.append(f"mensal {(value / history[previous_month] - 1) * 100:+.2f}%")
                if previous_year in history and history[previous_year]:
                    changes.append(f"anual {(value / history[previous_year] - 1) * 100:+.2f}%")
                if changes:
                    summary += " Variação do índice: " + "; ".join(changes) + "."
        out.append({"title": label, "url": url, "source": "BEA", "category": "PCE / PIB — DADO OFICIAL",
                    "severity": "INFORMATIVO", "market_relevant": True, "impact_channel": "DADOS MACROECONÔMICOS", "direction": "INDEFINIDO", "published_at": None, "event_date": period,
                    "event_type": "OBSERVATION", "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "summary": summary})

    # Isolate the PCE and GDP requests. A failing GDP table must not erase
    # the two PCE observations returned successfully by a separate request.
    try:
        pce_rows = _bea_api_request("NIUnderlyingDetail", "U20304", "M", years)
        emit_latest(pce_rows, 1, "Índice de preços PCE", "https://apps.bea.gov/iTable/?reqid=19&step=3&isuri=1&nipa_table_list=2013")
        emit_latest(pce_rows, 25, "Núcleo do PCE (exclui alimentos e energia)", "https://apps.bea.gov/iTable/?reqid=19&step=3&isuri=1&nipa_table_list=2013")
    except Exception as exc:
        failures.append(f"NIUnderlyingDetail/U20304: {type(exc).__name__}: {str(exc)[:220]}")

    try:
        gdp_rows = _bea_api_request("NIPA", "T10101", "Q", years)
        emit_latest(gdp_rows, 1, "Variação anualizada do PIB real", "https://apps.bea.gov/iTable/?reqid=19&step=3&isuri=1&nipa_table_list=1", change_label="percent")
    except Exception as exc:
        failures.append(f"NIPA/T10101: {type(exc).__name__}: {str(exc)[:220]}")

    if failures and not out:
        raise RuntimeError("BEA indisponível em todas as tabelas: " + " | ".join(failures))
    if failures:
        for item in out:
            item["_source_warning"] = "Consulta parcial: " + " | ".join(failures)
    return out


def _bea_nipa_items():
    """Use fresh BEA observations or a clearly marked, bounded-age persistent cache."""
    if not BEA_API_KEY:
        raise RuntimeError("BEA_API_KEY não configurada; a API oficial do BEA exige chave de usuário.")
    try:
        items = _bea_nipa_items_live()
        _bea_cache.update(at=time.time(), items=[dict(item) for item in items])
        return items
    except Exception:
        age = time.time() - _bea_cache["at"] if _bea_cache["at"] else None
        if _bea_cache["items"] and age is not None and age <= BEA_CACHE_MAX_AGE_SECONDS:
            stale = []
            for cached in _bea_cache["items"]:
                item = dict(cached)
                item["stale"] = True
                item["cache_age_seconds"] = int(age)
                item["cache_fetched_at"] = datetime.fromtimestamp(_bea_cache["at"], timezone.utc).isoformat()
                item["summary"] = (item.get("summary", "") +
                    f" | Fallback de cache BEA: última consulta bem-sucedida há {int(age)}s; API indisponível nesta coleta, portanto não conta como fonte disponível.").strip(" |")
                stale.append(item)
            log.warning("BEA indisponível; usando %d observações em cache com idade %ss apenas como contexto.", len(stale), int(age))
            return stale
        raise


class _GDELTTimeoutAuditAdapter(HTTPAdapter):
    """Audit the timeout tuple and let Requests build its native urllib3 Timeout.

    Passing the original tuple is intentional: Requests' own HTTPAdapter converts
    it immediately before urllib3.urlopen. Pre-building a Timeout object here can
    obscure which phase owns the timeout and makes transport diagnostics harder
    to compare with the actual request.
    """

    def send(self, request, **kwargs):
        configured = kwargs.get("timeout")
        # Convert explicitly at the adapter boundary. This makes the exact
        # urllib3 Timeout object inspectable and avoids any later ambiguity
        # about tuple interpretation inside Requests.
        if isinstance(configured, tuple) and len(configured) == 2:
            transport_timeout = TimeoutSauce(connect=float(configured[0]), read=float(configured[1]))
        elif isinstance(configured, (int, float)):
            transport_timeout = TimeoutSauce(connect=float(configured), read=float(configured))
        elif isinstance(configured, TimeoutSauce):
            transport_timeout = configured
        else:
            transport_timeout = TimeoutSauce(connect=None, read=None)
        kwargs["timeout"] = transport_timeout
        actual = {
            "connect": transport_timeout.connect_timeout,
            "read": transport_timeout.read_timeout,
            "total": transport_timeout.total,
            "type": type(transport_timeout).__name__,
        }
        _gdelt_diagnostics["transport_timeout_seconds"] = actual
        log.info(
            "GDELT urllib3 timeout host=%s type=%s connect=%r read=%r total=%r",
            urlparse(request.url).netloc, actual["type"], actual["connect"],
            actual["read"], actual["total"]
        )
        return super().send(request, **kwargs)


def _proxy_diagnostics(session, url):
    """Expose proxy presence and host only; never log proxy credentials or query data."""
    try:
        proxies = requests.utils.get_environ_proxies(url) if session.trust_env else {}
        hosts = []
        for proxy in proxies.values():
            parsed = urlparse(str(proxy))
            if parsed.hostname:
                hosts.append(f"{parsed.scheme or 'proxy'}://{parsed.hostname}:{parsed.port or 'default'}")
        return {"proxy_configured": bool(hosts), "proxy_hosts": sorted(set(hosts))}
    except Exception:
        return {"proxy_configured": None, "proxy_hosts": []}


def _exception_chain(exc):
    """Return a short, cycle-safe chain of transport exception types/messages."""
    chain, seen, current = [], set(), exc
    while current is not None and id(current) not in seen and len(chain) < 5:
        seen.add(id(current))
        chain.append({"type": type(current).__name__, "message": _safe_gdelt_exception(current)})
        current = current.__cause__ or current.__context__
    return chain


def _safe_gdelt_exception(exc):
    """Keep transport diagnostics useful without exposing request query strings."""
    message = str(exc)
    message = re.sub(r"(https?://[^\s?]+)\?[^\s)\]]*", r"\1?[query redacted]", message)
    message = re.sub(r"(\burl:\s*[^\s?]+)\?[^\s)\]]*", r"\1?[query redacted]", message, flags=re.IGNORECASE)
    return message[:500]


def _gdelt_request(params, timeout, attempt):
    """Perform GDELT request and audit the timeout object passed to urllib3."""
    with requests.Session() as session:
        session.mount("https://", _GDELTTimeoutAuditAdapter(max_retries=0))
        _gdelt_diagnostics.update(_proxy_diagnostics(session, GDELT_API))
        return session.get(
            GDELT_API,
            params=params,
            headers={"User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper"},
            timeout=timeout,
        )


def _gdelt_connectivity_probe():
    """Probe DNS, TCP, TLS handshake and HTTP response as distinct timed stages."""
    host = urlparse(GDELT_API).hostname or "api.gdeltproject.org"
    result = {"host": host, "checked_at": datetime.now(timezone.utc).isoformat(),
              "timeout_seconds": GDELT_PROBE_TIMEOUT_SECONDS, "stages": {}}
    sock = None
    tls_sock = None
    try:
        started = time.monotonic()
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        resolved = sorted({entry[4][0] for entry in addresses if entry and entry[4]})
        result["stages"]["dns"] = {"status": "OK", "duration_seconds": round(time.monotonic()-started, 3),
                                    "address_count": len(addresses), "addresses": resolved[:4]}
    except Exception as exc:
        result["stages"]["dns"] = {"status": "ERROR", "exception_type": type(exc).__name__,
                                    "message": _safe_gdelt_exception(exc)[:240]}
        result["overall"] = "ERROR"
        return result

    try:
        started = time.monotonic()
        sock = socket.create_connection((host, 443), timeout=GDELT_PROBE_TIMEOUT_SECONDS)
        result["stages"]["tcp"] = {"status": "OK", "duration_seconds": round(time.monotonic()-started, 3)}
    except Exception as exc:
        result["stages"]["tcp"] = {"status": "ERROR", "exception_type": type(exc).__name__,
                                    "message": _safe_gdelt_exception(exc)[:240]}
        result["overall"] = "ERROR"
        return result

    try:
        # The socket's connect timeout is inherited by wrap_socket. Explicitly set
        # it before the handshake and call do_handshake() so TLS errors cannot be
        # mislabeled as HTTP/read failures.
        sock.settimeout(GDELT_PROBE_TIMEOUT_SECONDS)
        context = ssl.create_default_context()
        # GDELT probe uses HTTP/1.1 explicitly; SNI remains enabled through
        # server_hostname and certificate verification remains mandatory.
        set_alpn = getattr(context, "set_alpn_protocols", None)
        if callable(set_alpn):
            set_alpn(["http/1.1"])
        tls_sock = context.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
        sock = None
        tls_sock.settimeout(GDELT_PROBE_TIMEOUT_SECONDS)
        started = time.monotonic()
        tls_sock.do_handshake()
        cert = tls_sock.getpeercert() or {}
        result["stages"]["tls"] = {"status": "OK", "duration_seconds": round(time.monotonic()-started, 3),
                                    "tls_version": tls_sock.version(),
                                    "cipher": (tls_sock.cipher() or [None])[0],
                                    "alpn_protocol": (tls_sock.selected_alpn_protocol() if callable(getattr(tls_sock, "selected_alpn_protocol", None)) else None),
                                    "sni_host": host,
                                    "certificate_present": bool(cert)}
    except Exception as exc:
        result["stages"]["tls"] = {"status": "ERROR", "duration_seconds": round(time.monotonic()-started, 3),
                                    "exception_type": type(exc).__name__,
                                    "message": _safe_gdelt_exception(exc)[:240]}
        result["overall"] = "ERROR"
        return result

    try:
        path = urlparse(GDELT_API).path + "?" + urlencode({"query": "test", "mode": "ArtList", "format": "json", "timespan": "1h", "maxrecords": 1})
        request = f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: DomBot-Intelligence/{APP_VERSION}-probe\r\nConnection: close\r\n\r\n"
        tls_sock.settimeout(GDELT_PROBE_TIMEOUT_SECONDS)
        started = time.monotonic()
        tls_sock.sendall(request.encode("ascii"))
        response_head = tls_sock.recv(1024).decode("iso-8859-1", errors="replace")
        status_line = response_head.splitlines()[0] if response_head else ""
        match = re.match(r"HTTP/\d(?:\.\d)?\s+(\d{3})", status_line)
        status_code = int(match.group(1)) if match else None
        result["stages"]["http"] = {"status": "OK" if status_code and status_code < 500 else "ERROR",
                                     "duration_seconds": round(time.monotonic()-started, 3),
                                     "status_code": status_code}
    except Exception as exc:
        result["stages"]["http"] = {"status": "ERROR", "duration_seconds": round(time.monotonic()-started, 3),
                                     "exception_type": type(exc).__name__,
                                     "message": _safe_gdelt_exception(exc)[:240]}
    finally:
        for connection in (tls_sock, sock):
            try:
                if connection:
                    connection.close()
            except Exception:
                pass
    result["overall"] = "OK" if all(result["stages"].get(stage, {}).get("status") == "OK"
                                    for stage in ("dns", "tcp", "tls", "http")) else "ERROR"
    return result


def _load_gdelt_state():
    """Load bounded GDELT cache/circuit state from the existing persistent SQLite DB."""
    global _gdelt_state_loaded
    if _gdelt_state_loaded:
        return
    _gdelt_state_loaded = True
    try:
        from .store import db
        with db() as conn:
            row = conn.execute("SELECT v FROM state WHERE k=?", (GDELT_CACHE_STATE_KEY,)).fetchone()
        if not row:
            return
        payload = json.loads(row[0])
        cached_at = float(payload.get("cache_at", 0) or 0)
        cached_items = payload.get("items", [])
        if cached_at and isinstance(cached_items, list) and time.time() - cached_at <= GDELT_CACHE_MAX_AGE_SECONDS:
            _gdelt_cache.update(at=cached_at, items=[x for x in cached_items[:50] if isinstance(x, dict)])
        _gdelt_circuit.update(until=float(payload.get("circuit_until", 0) or 0),
                              reason=str(payload.get("circuit_reason") or "") or None)
    except Exception as exc:
        log.warning("Não foi possível carregar estado persistente GDELT: %s", type(exc).__name__)


def _save_gdelt_state():
    """Persist only small, non-secret cache and breaker metadata."""
    try:
        from .store import db
        payload = {
            "cache_at": float(_gdelt_cache.get("at", 0) or 0),
            "items": list(_gdelt_cache.get("items", []))[:50],
            "circuit_until": float(_gdelt_circuit.get("until", 0) or 0),
            "circuit_reason": _gdelt_circuit.get("reason"),
        }
        with db() as conn:
            conn.execute("INSERT INTO state(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                         (GDELT_CACHE_STATE_KEY, json.dumps(payload, ensure_ascii=False)))
    except Exception as exc:
        log.warning("Não foi possível persistir estado GDELT: %s", type(exc).__name__)


def _gdelt_cached_items():
    age = time.time() - _gdelt_cache["at"] if _gdelt_cache["at"] else None
    if not _gdelt_cache["items"] or age is None or age > GDELT_CACHE_MAX_AGE_SECONDS:
        return None
    stale = []
    for cached in _gdelt_cache["items"]:
        item = dict(cached)
        item["stale"] = True
        item["cache_age_seconds"] = int(age)
        item["cache_fetched_at"] = datetime.fromtimestamp(_gdelt_cache["at"], timezone.utc).isoformat()
        item["summary"] = (item.get("summary", "") + f" | CACHE GDELT desatualizado: {int(age)}s; não conta como fonte disponível.").strip(" |")
        stale.append(item)
    return stale


def _gdelt_geopolitics():
    """Fetch GDELT with persistent cooldown, no retry on 429, and stale context cache."""
    _load_gdelt_state()
    query = '("central bank" OR FOMC OR "interest rate" OR inflation OR CPI OR PCE OR payroll OR unemployment OR GDP OR "treasury yield" OR "bank failure" OR "liquidity crisis" OR tariff OR sanctions OR "oil supply" OR "shipping disruption" OR bitcoin OR cryptocurrency OR "digital asset" OR stablecoin OR "crypto exchange" OR "spot ETF" OR "crypto regulation" OR war OR invasion OR missile OR airstrike OR blockade OR "Strait of Hormuz" OR Taiwan)'
    params = {"query": query, "mode": "ArtList", "format": "json",
              "timespan": "24h", "maxrecords": 50, "sort": "DateDesc"}
    effective_timeout = (GDELT_CONNECT_TIMEOUT_SECONDS, GDELT_READ_TIMEOUT_SECONDS)
    started_total = time.monotonic()
    _gdelt_diagnostics.update(
        attempts=0,
        timeout_seconds={"connect": effective_timeout[0], "read": effective_timeout[1]},
        transport_timeout_seconds=None, attempt_duration_seconds=None, total_duration_seconds=None,
        last_exception_type=None, last_exception=None, exception_chain=[],
        request_host=urlparse(GDELT_API).netloc,
        requests_version=getattr(requests, "__version__", "unknown"),
        urllib3_version=__import__("urllib3").__version__,
        proxy_configured=False, proxy_hosts=[], connectivity_probe=None,
        http_status=None, circuit_breaker="CLOSED", cooldown_remaining_seconds=0,
    )
    now = time.time()
    if _gdelt_circuit["until"] > now:
        remaining = int(_gdelt_circuit["until"] - now)
        _gdelt_diagnostics.update(circuit_breaker="OPEN", cooldown_remaining_seconds=remaining,
                                  circuit_reason=_gdelt_circuit.get("reason"))
        stale = _gdelt_cached_items()
        log.warning("GDELT circuit breaker OPEN por %ss (motivo=%s); consulta ignorada.", remaining, _gdelt_circuit.get("reason"))
        if stale is not None:
            return stale
        raise RuntimeError(f"GDELT circuit breaker OPEN; nova tentativa em {remaining}s")

    last_error = None
    data = None
    for attempt in range(2):
        attempt_started = time.monotonic()
        _gdelt_diagnostics["attempts"] = attempt + 1
        try:
            log.info("GDELT request version=%s host=%s timeout connect/read=%s/%ss attempt=%s",
                     APP_VERSION, urlparse(GDELT_API).netloc, *effective_timeout, attempt + 1)
            response = _gdelt_request(params, effective_timeout, attempt + 1)
            response.raise_for_status()
            data = response.json()
            _gdelt_diagnostics["attempt_duration_seconds"] = round(time.monotonic() - attempt_started, 3)
            break
        except Exception as exc:
            last_error = exc
            elapsed = round(time.monotonic() - attempt_started, 3)
            _gdelt_diagnostics["attempt_duration_seconds"] = elapsed
            _gdelt_diagnostics["last_exception_type"] = type(exc).__name__
            safe_error = _safe_gdelt_exception(exc)
            _gdelt_diagnostics["last_exception"] = safe_error
            _gdelt_diagnostics["exception_chain"] = _exception_chain(exc)
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            _gdelt_diagnostics["http_status"] = status_code
            if status_code == 429:
                _gdelt_circuit.update(until=time.time() + GDELT_429_COOLDOWN_SECONDS, reason="HTTP_429_RATE_LIMIT")
                _gdelt_diagnostics.update(circuit_breaker="OPEN", cooldown_seconds=GDELT_429_COOLDOWN_SECONDS,
                                          http_status=429)
                _save_gdelt_state()
            elif status_code and status_code >= 500:
                _gdelt_circuit.update(until=time.time() + GDELT_ERROR_COOLDOWN_SECONDS, reason=f"HTTP_{status_code}")
                _gdelt_diagnostics.update(circuit_breaker="OPEN", cooldown_seconds=GDELT_ERROR_COOLDOWN_SECONDS,
                                          http_status=status_code)
                _save_gdelt_state()
            log.warning("GDELT failed version=%s attempt=%s/2 elapsed=%.3fs status=%s timeout=%r transport_timeout=%r exception=%s",
                        APP_VERSION, attempt + 1, elapsed, status_code, effective_timeout,
                        _gdelt_diagnostics.get("transport_timeout_seconds"), safe_error)
            # Rate limits are authoritative: do not hammer the endpoint with a second request.
            if status_code == 429 or (status_code and status_code >= 500):
                break
            if attempt == 0:
                time.sleep(1.0)

    if data is None:
        _gdelt_diagnostics["total_duration_seconds"] = round(time.monotonic() - started_total, 3)
        if _gdelt_circuit["until"] <= time.time():
            _gdelt_circuit.update(until=time.time() + GDELT_ERROR_COOLDOWN_SECONDS,
                                  reason=type(last_error).__name__ if last_error else "UNKNOWN_ERROR")
            _gdelt_diagnostics.update(circuit_breaker="OPEN", cooldown_seconds=GDELT_ERROR_COOLDOWN_SECONDS)
            _save_gdelt_state()
        stale = _gdelt_cached_items()
        if stale is not None:
            log.warning("GDELT indisponível; usando %d itens do cache persistente como contexto.", len(stale))
            return stale
        # The active circuit breaker already tells us this is a service/rate-limit failure;
        # a connectivity probe would add latency and another request immediately after a 429.
        if not (_gdelt_diagnostics.get("http_status") == 429):
            try:
                _gdelt_diagnostics["connectivity_probe"] = _gdelt_connectivity_probe()
            except Exception as probe_exc:
                _gdelt_diagnostics["connectivity_probe"] = {"overall": "ERROR", "exception_type": type(probe_exc).__name__,
                                                              "message": _safe_gdelt_exception(probe_exc)[:240]}
        raise last_error or RuntimeError("GDELT indisponível")

    _gdelt_circuit.update(until=0.0, reason=None)
    _gdelt_diagnostics.update(circuit_breaker="CLOSED", cooldown_remaining_seconds=0)
    _gdelt_diagnostics["connectivity_probe"] = None
    _gdelt_diagnostics["total_duration_seconds"] = round(time.monotonic() - started_total, 3)
    out = []
    for article in data.get("articles", []):
        title = article.get("title", "")
        url = article.get("url", "")
        domain = urlparse(url).netloc
        item = _item(title, url, "GDELT", article.get("seendate") or None,
                     f"Fonte monitorada: {domain}" if domain else "")
        if item:
            item["summary"] = (item["summary"] + " | notícia agregada pelo GDELT; requer confirmação editorial.").strip(" |")
            out.append(item)
    _gdelt_cache.update(at=time.time(), items=[dict(x) for x in out])
    _save_gdelt_state()
    return out


GEO_EVENT_ACTION_TERMS = (
    "launched", "launches", "struck", "strike", "strikes", "attacked", "attack", "attacks",
    "invaded", "invasion", "advanced", "advances", "clashes", "clash", "fighting", "killed",
    "wounded", "bombed", "bombing", "airstrike", "missile strike", "troops", "deployed",
    "deployment", "seized", "blockade", "blocked", "sanctioned", "sanctions", "ceasefire",
    "escalation", "escalated", "offensive", "coup", "detained", "shot down", "intercepted",
    "retaliated", "retaliation", "explosion", "detonation", "hostages seized",
    "border closed", "border clashes", "troops crossed", "withdrawal", "peace deal",
    "ceasefire deal", "mobilized", "mobilised", "military operation", "naval operation",
    "announced", "warned", "threatened", "threatens", "signed", "agreed", "agreement reached",
    "deal reached", "ordered", "urged", "pledged", "called for", "condemned", "rejected",
    "approved", "imposed", "lifted", "suspended", "withdrew", "expelled", "evacuated",
    "released", "responded", "held talks", "peace talks", "ceasefire talks", "met with",
    "border crossing", "crossed the border", "military buildup", "troop buildup",
)
GEO_HIGH_RISK_PHRASES = (
    "military escalation", "missile strike", "missile attack", "airstrike", "air strike",
    "cross-border attack", "invasion", "nuclear threat", "major offensive", "declares war",
    "war declared", "strait of hormuz closed", "troops cross border",
)
GEO_MODERATE_RISK_PHRASES = (
    "financial sanctions", "secondary sanctions", "major sanctions", "sanctions imposed",
    "oil supply disruption", "energy supply disruption", "shipping disruption",
    "shipping route closed", "port closed", "trade blockade", "export ban",
    "trade restriction", "tariff imposed", "naval blockade", "energy infrastructure attacked",
    "military buildup", "troop buildup", "border clashes", "naval attack",
)


def _canonical_news_url(value):
    try:
        parsed = urlparse(str(value or "").strip())
        if not parsed.scheme or not parsed.netloc:
            return ""
        query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid", "ocid", "cmpid"}]
        return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", urlencode(query), ""))
    except Exception:
        return ""


def _fallback_geo_severity(text):
    """Severity requires an explicit risk event, not merely an action verb."""
    value = str(text or "").lower()
    if any(term in value for term in GEO_HIGH_RISK_PHRASES):
        return "ALTO"
    if any(term in value for term in GEO_MODERATE_RISK_PHRASES):
        return "MODERADO"
    return "BAIXO"


def _geopolitical_rss_fallback():
    """Secondary editorial context: fresh, action-relevant and deduplicated; never primary coverage."""
    candidates = _read_rss(BBC_WORLD_FEED, "BBC World RSS (fallback)", timeout=(5, 12))
    now = datetime.now(timezone.utc).timestamp()
    selected, seen_urls, seen_titles = [], set(), set()
    counts = {"feed_items": len(candidates), "geopolitical_matches": 0,
              "action_matches": 0, "dated_action_matches": 0,
              "recent_matches": 0, "selected": 0}
    for original in candidates:
        item = dict(original)
        text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
        published = item.get("published_at")
        if not any(term in text for term in GEO_TERMS):
            continue
        counts["geopolitical_matches"] += 1
        # Require both a concrete event and a plausible transmission path to markets.
        if not any(term in text for term in GEO_EVENT_ACTION_TERMS):
            continue
        # Recompute relevance from raw title/summary. The RSS parser's prior
        # market_relevant flag must never bypass this stricter fallback gate.
        if not is_market_relevant(text, source="BBC World RSS (fallback)"):
            continue
        counts["action_matches"] += 1
        if not published:
            continue
        counts["dated_action_matches"] += 1
        try:
            normalized = _normalize_date(published)
            if not normalized:
                continue
            published_ts = datetime.fromisoformat(normalized.replace("Z", "+00:00")).timestamp()
            age = now - published_ts
            if age > GDELT_FALLBACK_MAX_AGE_HOURS * 3600 or age < -3600:
                continue
        except Exception:
            continue
        counts["recent_matches"] += 1
        canonical_url = _canonical_news_url(item.get("url"))
        title_key = re.sub(r"[^a-z0-9]+", " ", str(item.get("title", "")).lower()).strip()
        if (canonical_url and canonical_url in seen_urls) or (title_key and title_key in seen_titles):
            continue
        if canonical_url:
            seen_urls.add(canonical_url)
        if title_key:
            seen_titles.add(title_key)
        item["severity"] = _fallback_geo_severity(text)
        item["category"] = "GEOPOLÍTICA"
        item["summary"] = (item.get("summary", "") + " | FONTE ALTERNATIVA: BBC World RSS; GDELT primário indisponível. Contexto editorial, não sinal de trading.").strip(" |")
        item["fallback_age_hours"] = round(max(0, age) / 3600, 2)
        selected.append((published_ts, item))
    selected.sort(key=lambda pair: pair[0], reverse=True)
    result = [item for _, item in selected[:15]]
    counts["selected"] = len(result)
    _gdelt_diagnostics["fallback_filter_counts"] = counts
    log.info("BBC fallback filter counts=%s max_age_hours=%s", counts, GDELT_FALLBACK_MAX_AGE_HOURS)
    return result


def _risk_policy(sources_ok, high_count, moderate_count):
    """Only classified market alerts reduce risk; source coverage alone does not.

    Zero valid primary sources remains fail-closed for new entries. With at least
    one valid source, partial coverage without a moderate/high alert is neutral.
    """
    if int(sources_ok) <= 0:
        return 0.0, "SEM DADOS — NOVAS ENTRADAS BLOQUEADAS"
    if int(high_count) > 0:
        return 0.50, "RISCO ELEVADO"
    if int(moderate_count) > 0:
        return 0.75, "CAUTELA"
    return 1.0, "SEM ALERTA CLASSIFICADO"


def collect(force=False):
    """Return cached macro context; failures are explicit and never interpreted as neutral evidence."""
    now = time.time()
    with _lock:
        if not force and _cache["data"] is not None and now - _cache["at"] < CACHE_SECONDS:
            return _cache["data"]
        items, errors = [], []
        source_status = {}
        def run_source(name, callback, *, counts=True):
            started = datetime.now(timezone.utc).isoformat()
            timeout_info = ({"connect": GDELT_CONNECT_TIMEOUT_SECONDS,
                             "read": GDELT_READ_TIMEOUT_SECONDS} if name == "GDELT" else None)
            try:
                values = callback()
                completed = datetime.now(timezone.utc).isoformat()
                stale = any(x.get("stale") for x in values if isinstance(x, dict))
                partial_warnings = list(dict.fromkeys(
                    str(x.pop("_source_warning")) for x in values
                    if isinstance(x, dict) and x.get("_source_warning")
                ))
                source_state = "STALE" if stale else ("PARTIAL" if partial_warnings else "OK")
                source_status[name] = {"status": source_state, "checked_at": completed,
                                       "started_at": started, "items": len(values),
                                       "counts_as_available": bool(counts and not stale)}
                if partial_warnings:
                    source_status[name]["partial_errors"] = partial_warnings
                    errors.extend(f"{name}: {warning}" for warning in partial_warnings)
                if timeout_info:
                    source_status[name]["timeout_seconds"] = dict(_gdelt_diagnostics.get("timeout_seconds", timeout_info))
                    source_status[name]["attempts"] = int(_gdelt_diagnostics.get("attempts", 0))
                    source_status[name]["request_host"] = _gdelt_diagnostics.get("request_host", "api.gdeltproject.org")
                    source_status[name]["transport_timeout_seconds"] = _gdelt_diagnostics.get("transport_timeout_seconds")
                    source_status[name]["transport_runtime"] = {"requests": _gdelt_diagnostics.get("requests_version"), "urllib3": _gdelt_diagnostics.get("urllib3_version")}
                    source_status[name]["attempt_duration_seconds"] = _gdelt_diagnostics.get("attempt_duration_seconds")
                    source_status[name]["total_duration_seconds"] = _gdelt_diagnostics.get("total_duration_seconds")
                    source_status[name]["proxy_configured"] = _gdelt_diagnostics.get("proxy_configured")
                    source_status[name]["proxy_hosts"] = _gdelt_diagnostics.get("proxy_hosts", [])
                    source_status[name]["connectivity_probe"] = _gdelt_diagnostics.get("connectivity_probe")
                    source_status[name]["circuit_breaker"] = _gdelt_diagnostics.get("circuit_breaker", "CLOSED")
                    source_status[name]["cooldown_remaining_seconds"] = _gdelt_diagnostics.get("cooldown_remaining_seconds", 0)
                if stale:
                    cache_ages = [int(x.get("cache_age_seconds", 0)) for x in values if x.get("stale")]
                    source_status[name]["cache_age_seconds"] = max(cache_ages) if cache_ages else None
                    source_status[name]["last_successful_at"] = next((x.get("cache_fetched_at") for x in values if x.get("cache_fetched_at")), None)
                if stale:
                    ages = [int(x.get("cache_age_seconds", 0)) for x in values if x.get("stale")]
                    age = max(ages) if ages else 0
                    errors.append(f"{name}: API indisponível; usando fallback da última consulta bem-sucedida há {age}s; não conta como fonte disponível")
                return values
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"
                if name == "GDELT":
                    message = f"{type(exc).__name__}: {_safe_gdelt_exception(exc)}"
                # Defesa adicional contra vazamento de credenciais em exceções de URL.
                if name == "BEA" and BEA_API_KEY:
                    message = message.replace(BEA_API_KEY, "***")
                errors.append(f"{name}: {message}")
                source_status[name] = {"status": "ERROR", "checked_at": datetime.now(timezone.utc).isoformat(),
                                       "started_at": started, "items": 0,
                                       "counts_as_available": False, "error": message}
                if timeout_info:
                    source_status[name]["timeout_seconds"] = dict(_gdelt_diagnostics.get("timeout_seconds", timeout_info))
                    source_status[name]["attempts"] = int(_gdelt_diagnostics.get("attempts", 0))
                    source_status[name]["request_host"] = _gdelt_diagnostics.get("request_host", "api.gdeltproject.org")
                    source_status[name]["transport_exception_type"] = _gdelt_diagnostics.get("last_exception_type")
                    source_status[name]["transport_exception"] = _gdelt_diagnostics.get("last_exception")
                    source_status[name]["exception_chain"] = _gdelt_diagnostics.get("exception_chain", [])
                    source_status[name]["transport_timeout_seconds"] = _gdelt_diagnostics.get("transport_timeout_seconds")
                    source_status[name]["transport_runtime"] = {"requests": _gdelt_diagnostics.get("requests_version"), "urllib3": _gdelt_diagnostics.get("urllib3_version")}
                    source_status[name]["attempt_duration_seconds"] = _gdelt_diagnostics.get("attempt_duration_seconds")
                    source_status[name]["total_duration_seconds"] = _gdelt_diagnostics.get("total_duration_seconds")
                    source_status[name]["proxy_configured"] = _gdelt_diagnostics.get("proxy_configured")
                    source_status[name]["proxy_hosts"] = _gdelt_diagnostics.get("proxy_hosts", [])
                    source_status[name]["connectivity_probe"] = _gdelt_diagnostics.get("connectivity_probe")
                    source_status[name]["circuit_breaker"] = _gdelt_diagnostics.get("circuit_breaker", "CLOSED")
                    source_status[name]["cooldown_remaining_seconds"] = _gdelt_diagnostics.get("cooldown_remaining_seconds", 0)
                log.warning("Fonte macro %s indisponível: %s", name, message)
                return []

        fed_items = run_source("FED", lambda: _read_rss(FED_FEED, "FED"))
        # Releases antigos continuam acessíveis no feed, mas não são republicados
        # como acontecimentos atuais no radar de notícias.
        cutoff = datetime.now(timezone.utc).timestamp() - FED_MAX_AGE_DAYS * 86400
        fed_items = [x for x in fed_items if x.get("published_at") and
                     datetime.fromisoformat(x["published_at"].replace("Z", "+00:00")).timestamp() >= cutoff]
        items.extend(fed_items)
        source_status["FED"]["items"] = len(fed_items)
        items.extend(run_source("BLS RSS", lambda: _read_rss(BLS_FEED, "BLS")))
        items.extend(run_source("BLS API", _bls_latest))
        items.extend(run_source("BEA", _bea_nipa_items))
        gdelt_items = run_source("GDELT", _gdelt_geopolitics)
        items.extend(gdelt_items)
        if source_status.get("GDELT", {}).get("status") == "ERROR":
            fallback_items = run_source("GDELT fallback", _geopolitical_rss_fallback, counts=False)
            items.extend(fallback_items)
            source_status["GDELT fallback"]["filter_counts"] = dict(_gdelt_diagnostics.get("fallback_filter_counts", {}))
            source_status["GDELT fallback"]["role"] = "CONTEXT_ONLY_NOT_PRIMARY_COVERAGE"
            source_status["GDELT fallback"]["primary_source"] = "GDELT"
            if fallback_items:
                errors.append(f"GDELT: fonte primária indisponível; BBC World RSS forneceu {len(fallback_items)} notícias de contexto, sem substituir a cobertura primária")

        # Final defense-in-depth gate: irrelevant headlines never reach /macro or history.
        items = [item for item in items if is_market_relevant(item)]
        dedup, seen_exact, seen_urls, seen_titles = [], set(), set(), set()
        for item in items:
            url_key = _canonical_news_url(item.get("url"))
            title_key = re.sub(r"[^a-z0-9]+", " ", str(item.get("title", "")).lower()).strip()
            exact_key = (item.get("source", ""), url_key, title_key)
            if exact_key in seen_exact or (url_key and url_key in seen_urls) or (title_key and title_key in seen_titles):
                continue
            seen_exact.add(exact_key)
            if url_key:
                seen_urls.add(url_key)
            if title_key:
                seen_titles.add(title_key)
            dedup.append(item)
        high = [x for x in dedup if x["severity"] == "ALTO"]
        moderate = [x for x in dedup if x["severity"] == "MODERADO"]
        # Contextual multiplier only reduces planned risk; it never raises risk or creates entries.
        sources_ok = sum(1 for source in source_status.values() if source.get("counts_as_available"))
        sources_total = len(source_status)
        risk_multiplier, risk_state = _risk_policy(sources_ok, len(high), len(moderate))
        checked_at = datetime.now(timezone.utc).isoformat()
        result = {
            "checked_at": checked_at, "source_status": source_status,
            "items": dedup[:60], "errors": errors,
            "sources_ok": sources_ok, "sources_total": sources_total,
            "risk_state": risk_state, "risk_multiplier": risk_multiplier,
            "high_count": len(high), "moderate_count": len(moderate),
            "status": "PARCIAL" if errors else "OK",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
        _cache.update(at=now, data=result)
        return result


def summary(force=False):
    data = collect(force=force)
    return data


def last_snapshot():
    """Return the latest in-process macro snapshot without triggering network I/O."""
    return _cache.get("data")
