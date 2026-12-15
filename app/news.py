import feedparser
FEEDS=["https://www.coindesk.com/arc/outboundfeeds/rss/","https://cointelegraph.com/rss",
       "https://www.federalreserve.gov/feeds/press_all.xml"]
TERMS=("bitcoin","crypto","solana","hyperliquid","fed","federal reserve","interest rate","inflation",
       "war","sanction","iran","ukraine","china","etf","treasury")

def headlines(limit=10):
    out=[]; seen=set()
    for url in FEEDS:
        try:
            f=feedparser.parse(url)
            for e in f.entries:
                title=getattr(e,"title","")
                if not any(t in (title+" "+getattr(e,"summary","")).lower() for t in TERMS): continue
                link=getattr(e,"link","")
                if link and link not in seen:
                    seen.add(link); out.append((title,link))
        except Exception: pass
    return out[:limit]

def macro():
    return ("Radar macro: decisões e comunicados oficiais do Federal Reserve, CPI/PCE, payroll, "
            "DXY, Treasury de 2 e 10 anos, liquidez e eventos geopolíticos. Configure FRED_API_KEY "
            "para ampliar séries quantitativas. Manchetes RSS são pistas, não confirmação de causalidade.")
