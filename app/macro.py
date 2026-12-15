"""Free macroeconomic and geopolitical context for DomBot (read-only, PAPER).

Sources: Federal Reserve monetary-policy RSS, BLS RSS/API v1, and GDELT DOC 2.0.
Headlines are context, not causal proof or standalone trade signals.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from threading import Lock
from urllib.parse import urlparse

import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from email.utils import parsedate_to_datetime
import requests

log = logging.getLogger(__name__)

FED_FEED = "https://www.federalreserve.gov/feeds/press_monetary.xml"
BLS_FEED = "https://www.bls.gov/feed/bls_latest.rss"
BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BEA_SCHEDULE = "https://www.bea.gov/news/schedule/full"
GDELT_API = "https://api.gdeltproject.org/api/v2/doc/doc"
BLS_SERIES = {
    "LNS14000000": "Taxa de desemprego dos EUA",
    "CES0000000001": "Emprego não agrícola (payroll) dos EUA",
    "CUUR0000SA0": "CPI — inflação ao consumidor dos EUA",
}

CACHE_SECONDS = 900
GDELT_CACHE_MAX_AGE_SECONDS = 1800
_cache = {"at": 0.0, "data": None}
_gdelt_cache = {"at": 0.0, "items": []}
_lock = Lock()

FED_TERMS = ("fomc", "federal funds", "monetary policy", "interest rate", "policy rate", "inflation", "balance sheet")
MACRO_TERMS = ("inflation", "consumer price", "cpi", "payroll", "employment", "unemployment", "federal reserve", "interest rate", "fomc", "treasury")
GEO_TERMS = ("war", "invasion", "missile", "military", "airstrike", "attack", "conflict", "sanction", "blockade", "ceasefire", "nuclear", "coup", "strait of hormuz", "taiwan")
HIGH_RISK_TERMS = ("invasion", "airstrike", "missile attack", "military escalation", "nuclear threat", "strait of hormuz", "major sanctions", "emergency rate hike", "unscheduled fomc")
CAUTION_TERMS = ("war", "attack", "sanction", "blockade", "tariff", "hawkish", "rate hike", "inflation accelerates", "hotter than expected", "unemployment jumps", "banking crisis", "liquidity crisis")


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
    if source == "BLS" or any(x in t for x in ("cpi", "inflation", "payroll", "employment", "unemployment")):
        return "INFLAÇÃO / EMPREGO"
    if any(x in t for x in GEO_TERMS):
        return "GEOPOLÍTICA"
    return "MACROECONOMIA"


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
    text = f"{title} {summary}".lower()
    category = _category(text, source)
    if source == "GDELT" and not any(term in text for term in GEO_TERMS):
        return None
    if source == "FED" and not any(term in text for term in FED_TERMS):
        return None
    if source == "BLS" and not any(term in text for term in MACRO_TERMS):
        return None
    return {
        "title": title, "url": str(url or ""), "source": source,
        "category": category, "severity": _severity(text),
        "published_at": _normalize_date(published_at),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "summary": re.sub(r"\s+", " ", str(summary or "")).strip()[:800],
    }


def _read_rss(url, source, timeout=(3, 7)):
    response = requests.get(url, headers={"User-Agent": "DomBot-Intelligence/2.6.1-paper"}, timeout=timeout)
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
        published = child_text("pubDate") or child_text("published") or child_text("updated")
        try:
            published_at = parsedate_to_datetime(published).astimezone(timezone.utc).isoformat() if published else None
        except Exception:
            published_at = None
        summary = child_text("description") or child_text("summary")
        item = _item(title, link, source, published_at, summary)
        if item:
            out.append(item)
    return out


def _bls_latest():
    """Fetch latest public BLS observations (API v1, no registration key)."""
    year = datetime.now(timezone.utc).year
    payload = {"seriesid": list(BLS_SERIES), "startyear": str(year - 1), "endyear": str(year)}
    response = requests.post(BLS_API, json=payload, headers={"User-Agent": "DomBot-Intelligence/2.6.1-paper"}, timeout=(3, 8))
    response.raise_for_status()
    data = response.json()
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError("BLS API não confirmou REQUEST_SUCCEEDED")
    out = []
    for series in data.get("Results", {}).get("series", []):
        sid = series.get("seriesID")
        points = [p for p in series.get("data", []) if str(p.get("period", "")).startswith("M") and p.get("period") != "M13"]
        if not points:
            continue
        point = max(points, key=lambda p: (int(p.get("year", 0)), int(str(p.get("period", "M00"))[1:] or 0)))
        observation = f"{point.get('year')}-{point.get('period')}"
        title = f"{BLS_SERIES.get(sid, sid)}: {point.get('value')} ({observation})"
        out.append({"title": title, "url": "https://www.bls.gov/data/" + sid, "source": "BLS API",
                    "category": "DADO ECONÔMICO", "severity": "INFORMATIVO",
                    "published_at": None,
                    "event_date": observation, "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "summary": "Valor da última observação mensal disponível; a data entre parênteses é o período observado, não a data de publicação. Não representa surpresa frente ao consenso."})
    return out


class _ScheduleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href", "")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            title = re.sub(r"\s+", " ", " ".join(self._text)).strip()
            if title:
                url = self._href if self._href.startswith("http") else "https://www.bea.gov" + self._href
                self.links.append((title, url))
            self._href, self._text = None, []


def _bea_schedule_items():
    response = requests.get(BEA_SCHEDULE, headers={"User-Agent": "DomBot-Intelligence/2.6.1-paper"}, timeout=(5, 12))
    response.raise_for_status()
    parser = _ScheduleParser()
    parser.feed(response.text)
    out = []
    seen = set()
    for title, url in parser.links:
        text = title.lower()
        if not any(term in text for term in ("personal income and outlays", "gross domestic product", "gdp")):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append({"title": "Calendário BEA: " + title, "url": url, "source": "BEA",
                    "category": "PCE / PIB — CALENDÁRIO", "severity": "INFORMATIVO",
                    "published_at": None,
                    "event_type": "CALENDAR", "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "summary": "Somente evento do calendário oficial; não é valor observado de PCE/PIB e não informa surpresa frente ao consenso."})
    return out[:15]


def _gdelt_geopolitics():
    """Fetch recent GDELT articles; retry once and expose cached results as stale only."""
    query = '(war OR invasion OR missile OR airstrike OR sanctions OR blockade OR "military escalation" OR "strait of hormuz" OR taiwan)'
    params = {"query": query, "mode": "ArtList", "format": "json",
              "timespan": "24h", "maxrecords": 25, "sort": "DateDesc"}
    last_error = None
    for attempt in range(2):
        try:
            response = requests.get(GDELT_API, params=params,
                                    headers={"User-Agent": "DomBot-Intelligence/2.6.1-paper"}, timeout=(5, 15))
            response.raise_for_status()
            data = response.json()
            break
        except Exception as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(1.0)
    else:
        age = time.time() - _gdelt_cache["at"] if _gdelt_cache["at"] else None
        if _gdelt_cache["items"] and age is not None and age <= GDELT_CACHE_MAX_AGE_SECONDS:
            stale = []
            for cached in _gdelt_cache["items"]:
                item = dict(cached)
                item["stale"] = True
                item["cache_age_seconds"] = int(age)
                item["summary"] = (item.get("summary", "") + f" | CACHE GDELT desatualizado: {int(age)}s; não conta como fonte disponível nesta coleta.").strip(" |")
                stale.append(item)
            log.warning("GDELT indisponível; usando %d itens de cache com idade %ss apenas como contexto.", len(stale), int(age))
            return stale
        raise last_error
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
    return out


def _risk_policy(sources_ok, high_count, moderate_count):
    """Conservative policy: macro context can only reduce planned risk."""
    if int(sources_ok) <= 0:
        return 0.0, "SEM DADOS — NOVAS ENTRADAS BLOQUEADAS"
    if int(high_count) > 0:
        return 0.50, "RISCO ELEVADO"
    if int(moderate_count) > 0 or int(sources_ok) < 5:
        return 0.75, "CAUTELA" if int(moderate_count) > 0 else "COBERTURA PARCIAL — CAUTELA"
    return 1.0, "SEM ALERTA CLASSIFICADO"


def collect(force=False):
    """Return cached macro context; failures are explicit and never interpreted as neutral evidence."""
    now = time.time()
    with _lock:
        if not force and _cache["data"] is not None and now - _cache["at"] < CACHE_SECONDS:
            return _cache["data"]
        items, errors = [], []
        for url, source in ((FED_FEED, "FED"), (BLS_FEED, "BLS")):
            try:
                items.extend(_read_rss(url, source))
            except Exception as exc:
                errors.append(f"{source}: {type(exc).__name__}: {exc}")
                log.warning("Fonte macro %s indisponível: %s", source, exc)
        try:
            items.extend(_bls_latest())
        except Exception as exc:
            errors.append(f"BLS API: {type(exc).__name__}: {exc}")
            log.warning("BLS API indisponível: %s", exc)
        try:
            items.extend(_bea_schedule_items())
        except Exception as exc:
            errors.append(f"BEA: {type(exc).__name__}: {exc}")
            log.warning("Calendário BEA indisponível: %s", exc)
        try:
            gdelt_items = _gdelt_geopolitics()
            items.extend(gdelt_items)
            if any(item.get("stale") for item in gdelt_items):
                errors.append("GDELT: cache recente utilizado; fonte não respondeu nesta coleta")
        except Exception as exc:
            errors.append(f"GDELT: {type(exc).__name__}: {exc}")
            log.warning("GDELT indisponível: %s", exc)

        dedup, seen = [], set()
        for item in items:
            key = (item.get("source", ""), item.get("url", ""), item.get("title", ""))
            if key not in seen:
                seen.add(key)
                dedup.append(item)
        high = [x for x in dedup if x["severity"] == "ALTO"]
        moderate = [x for x in dedup if x["severity"] == "MODERADO"]
        # Contextual multiplier only reduces planned risk; it never raises risk or creates entries.
        sources_ok = max(0, 5 - len(errors))
        risk_multiplier, risk_state = _risk_policy(sources_ok, len(high), len(moderate))
        result = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "items": dedup[:60], "errors": errors,
            "sources_ok": sources_ok, "sources_total": 5,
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
