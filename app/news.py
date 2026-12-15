import feedparser
import re
import requests
from .version import APP_VERSION

FEEDS=[
    "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "https://cointelegraph.com/rss",
    "https://www.federalreserve.gov/feeds/press_all.xml",
]
TERMS=("bitcoin","btc","crypto","solana","sol","hyperliquid","hype","fed","federal reserve",
       "interest rate","inflation","war","sanction","iran","ukraine","china","etf","treasury")
SEVERE_RISK_TERMS=(
    "hack", "hacked", "exploit", "security breach", "breach", "insolvency", "bankruptcy",
    "bankrupt", "delisting", "delist", "withdrawals suspended", "withdrawal suspension",
    "outage", "depeg", "fraud", "charges filed", "sanction", "ban", "lawsuit",
)
ASSET_TERMS={
    "SOL": ("solana",),
    "HYPE": ("hyperliquid", "hype"),
    "BTC": ("bitcoin", "btc"),
}

def headlines(limit=10):
    out=[]; seen=set()
    for url in FEEDS:
        try:
            response = requests.get(
                url, headers={"User-Agent": "DomBot-Intelligence/2.6.3"},
                timeout=(3, 5),
            )
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            for entry in feed.entries:
                title=getattr(entry,"title","")
                summary=getattr(entry,"summary","")
                text=(title+" "+summary).lower()
                if not any(term in text for term in TERMS):
                    continue
                link=getattr(entry,"link","")
                if link and link not in seen:
                    seen.add(link); out.append((title,link))
        except Exception:
            continue
    return out[:limit]

def severe_news_alerts(items=None):
    """Return conservative asset-specific alerts from severe RSS headline keywords.

    This is a heuristic safety veto, not sentiment scoring or a source of trade signals.
    It never creates a buy signal; it only blocks a new entry when a severe, relevant
    risk term appears in a matching headline.
    """
    items = headlines(20) if items is None else items
    alerts={asset:[] for asset in ASSET_TERMS}
    market_wide=[]
    for title, _url in items:
        text=title.lower()
        matched=[term for term in SEVERE_RISK_TERMS if re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", text)]
        if not matched:
            continue
        for asset, terms in ASSET_TERMS.items():
            if any(re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", text) for term in terms):
                alerts[asset].append(title)
        if any(re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", text) for term in ("crypto market", "digital asset market", "stablecoin", "federal reserve", "sanction")):
            market_wide.append(title)
    if market_wide:
        for asset in alerts:
            alerts[asset].extend(market_wide)
    return {asset:list(dict.fromkeys(titles)) for asset,titles in alerts.items()}

def macro():
    return ("Radar macro: comunicados oficiais do Federal Reserve, CPI/PCE, payroll, DXY, "
            "Treasuries, liquidez e eventos geopolíticos. RSS é contexto auxiliar e não confirmação "
            "de causalidade nem sinal autônomo de compra.")
