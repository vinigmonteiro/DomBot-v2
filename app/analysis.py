import pandas as pd

def indicators(d):
    x=d.copy(); c=x.close; delta=c.diff()
    gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    x["rsi"]=100-100/(1+gain/loss.replace(0,float("nan")))
    x["ema9"]=c.ewm(span=9,adjust=False).mean()
    x["ema21"]=c.ewm(span=21,adjust=False).mean()
    x["sma20"]=c.rolling(20).mean(); x["sma50"]=c.rolling(50).mean()
    macd=c.ewm(span=12,adjust=False).mean()-c.ewm(span=26,adjust=False).mean()
    x["macd"]=macd; x["signal"]=macd.ewm(span=9,adjust=False).mean()
    prev=c.shift()
    tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x["atr"]=tr.rolling(14).mean()
    x["vol_ratio"]=x.volume/x.volume.rolling(20).mean()
    return x.iloc[-1]

def inspect(asset):
    from .market import candles
    s=indicators(candles(asset))
    return {k:float(s[k]) for k in ("close","rsi","ema9","ema21","sma20","sma50","macd","signal","atr","vol_ratio")}
