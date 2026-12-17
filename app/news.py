"""Market-relevant RSS risk vetoes for DomBot (PAPER only)."""
import feedparser
import re
import requests
from .version import APP_VERSION
from .macro import is_market_relevant

FEEDS = [
    ("https://www.coindesk.com/arc/outboundfeeds/rss/", "CRYPTO RSS"),
    ("https://cointelegraph.com/rss", "CRYPTO RSS"),
    ("https://www.federalreserve.gov/feeds/press_all.xml", "FED"),
]
SEVERE_RISK_TERMS = (
    "hack", "hacked", "exploit", "security breach", "breach", "insolvency", "bankruptcy",
    "bankrupt", "delisting", "delist", "withdrawals suspended", "withdrawal suspension",
    "outage", "depeg", "fraud", "sanction", "ban", "lawsuit", "liquidation",
)
ASSET_TERMS = {
    "SOL": ("solana",),
    "HYPE": ("hyperliquid",),
    "BTC": ("bitcoin", "btc"),
}
MARKET_WIDE_TERMS = (
    "crypto market", "digital asset market", "stablecoin", "federal reserve",
    "financial sanctions", "banking crisis", "liquidity crisis", "oil supply disruption",
)


def headlines(limit=10):
    """Fetch only headlines with an explicit financial/crypto market connection."""
    out = []
    seen = set()
    for url, source in FEEDS:
        try:
            response = requests.get(
                url,
                headers={"User-Agent": f"DomBot-Intelligence/{APP_VERSION}-paper"},
                timeout=(3, 5),
            )
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            for entry in feed.entries:
                title = getattr(entry, "title", "")
                summary = getattr(entry, "summary", "")
                text = f"{title} {summary}"
                if not is_market_relevant(text, source):
                    continue
                link = getattr(entry, "link", "")
                if link and link not in seen:
                    seen.add(link)
                    out.append((title, link))
        except Exception:
            continue
    return out[:limit]


def severe_news_alerts(items=None):
    """Return asset-specific severe market alerts; this is a blocking veto only."""
    items = headlines(20) if items is None else items
    alerts = {asset: [] for asset in ASSET_TERMS}
    market_wide = []
    for title, _url in items:
        text = title.lower()
        if not is_market_relevant(text, "CRYPTO RSS"):
            continue
        matched = [term for term in SEVERE_RISK_TERMS
                   if re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", text)]
        if not matched:
            continue
        for asset, terms in ASSET_TERMS.items():
            if any(re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", text) for term in terms):
                alerts[asset].append(title)
        if any(term in text for term in MARKET_WIDE_TERMS):
            market_wide.append(title)
    if market_wide:
        for asset in alerts:
            alerts[asset].extend(market_wide)
    return {asset: list(dict.fromkeys(titles)) for asset, titles in alerts.items()}


def macro():
    return ("Radar macro: comunicados oficiais do Federal Reserve, CPI/PCE, payroll, DXY, "
            "Treasuries, liquidez, regulação e eventos geopolíticos com canal financeiro identificável. "
            "RSS é contexto auxiliar e não confirmação de causalidade nem sinal autônomo de compra.")
