import requests, pandas as pd
from datetime import datetime, timezone

def candles(asset,interval="15m",limit=250):
    if asset in ("SOL","BTC"):
        r=requests.get("https://api.binance.com/api/v3/klines",
          params={"symbol":asset+"USDT","interval":interval,"limit":limit},timeout=15)
        r.raise_for_status()
        rows=[[x[0],x[1],x[2],x[3],x[4],x[5]] for x in r.json()]
    elif asset=="HYPE":
        end=int(datetime.now(timezone.utc).timestamp()*1000); start=end-limit*15*60*1000
        payload={"type":"candleSnapshot","req":{"coin":"HYPE","interval":interval,"startTime":start,"endTime":end}}
        r=requests.post("https://api.hyperliquid.xyz/info",json=payload,timeout=20); r.raise_for_status()
        rows=[[x["t"],x["o"],x["h"],x["l"],x["c"],x["v"]] for x in r.json()]
    else: raise ValueError(asset)
    if not rows: raise RuntimeError("Sem candles retornados")
    d=pd.DataFrame(rows,columns=["time","open","high","low","close","volume"])
    for k in ["open","high","low","close","volume"]: d[k]=pd.to_numeric(d[k])
    d["time"]=pd.to_datetime(d["time"],unit="ms",utc=True)
    return d.sort_values("time").reset_index(drop=True)

def prices():
    return {a:float(candles(a,limit=3).iloc[-1].close) for a in ("SOL","HYPE","BTC")}
