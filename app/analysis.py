import math
import pandas as pd

INDICATOR_COLUMNS = ("open", "close", "rsi", "ema9", "ema21", "sma20", "sma50", "macd", "signal", "atr", "vol_ratio")


def indicators(data):
    if data is None or len(data) < 60:
        raise ValueError("Histórico insuficiente: são necessários ao menos 60 candles fechados.")
    x = data.copy()
    c = pd.to_numeric(x.close, errors="coerce")
    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = gain / loss.replace(0, float("nan"))
    x["rsi"] = 100 - 100 / (1 + rs)
    # Flat markets -> RSI 50; uninterrupted gains -> RSI 100.
    x.loc[(loss == 0) & (gain > 0), "rsi"] = 100.0
    x.loc[(loss == 0) & (gain == 0), "rsi"] = 50.0
    x["ema9"] = c.ewm(span=9, adjust=False, min_periods=9).mean()
    x["ema21"] = c.ewm(span=21, adjust=False, min_periods=21).mean()
    x["sma20"] = c.rolling(20, min_periods=20).mean()
    x["sma50"] = c.rolling(50, min_periods=50).mean()
    macd = c.ewm(span=12, adjust=False, min_periods=26).mean() - c.ewm(span=26, adjust=False, min_periods=26).mean()
    x["macd"] = macd
    x["signal"] = macd.ewm(span=9, adjust=False, min_periods=9).mean()
    prev = c.shift()
    tr = pd.concat([x.high - x.low, (x.high - prev).abs(), (x.low - prev).abs()], axis=1).max(axis=1)
    x["atr"] = tr.rolling(14, min_periods=14).mean()
    # Compare the current closed candle with the 20 PREVIOUS closed candles.
    # Including the current candle in its own baseline dampens volume spikes.
    avg_volume = x.volume.shift(1).rolling(20, min_periods=20).mean()
    x["vol_ratio"] = x.volume.div(avg_volume.where(avg_volume > 0))
    last = x.iloc[-1]
    result = {k: float(last[k]) for k in INDICATOR_COLUMNS}
    if not all(math.isfinite(v) for v in result.values()):
        raise ValueError("Indicadores indisponíveis ou não finitos no último candle fechado.")
    if result["close"] <= 0 or result["atr"] <= 0:
        raise ValueError("Preço ou ATR inválido no último candle.")
    return result


def inspect(asset):
    from .market import candles
    return indicators(candles(asset, interval="4h", limit=250))
