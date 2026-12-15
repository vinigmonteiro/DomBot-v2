"""Adaptive long-only scoring for PAPER simulation; no exchange execution."""
import pandas as pd
from .analysis import indicators


def _clamp(value, low=0.0, high=100.0):
    return max(low, min(high, float(value)))


def resample_4h(frame_1h):
    """Build complete 4h OHLCV candles from closed 1h candles only."""
    if frame_1h is None or len(frame_1h) < 4:
        raise ValueError("Histórico 1h insuficiente para agregar candles de 4h.")
    x = frame_1h.copy()
    x["time"] = pd.to_datetime(x["time"], utc=True)
    x = x.sort_values("time").drop_duplicates("time").set_index("time")
    grouped = x.resample("4h", origin="epoch", label="left", closed="left")
    rows = []
    for bucket, part in grouped:
        if len(part) != 4:
            continue
        expected = pd.date_range(bucket, periods=4, freq="1h", tz="UTC")
        if not part.index.equals(expected):
            continue
        rows.append({
            "time": bucket, "open": float(part.open.iloc[0]),
            "high": float(part.high.max()), "low": float(part.low.min()),
            "close": float(part.close.iloc[-1]), "volume": float(part.volume.sum()),
        })
    result = pd.DataFrame(rows)
    if len(result) < 60:
        raise ValueError(f"Histórico 4h insuficiente: {len(result)} candles completos; necessários 60.")
    return result.reset_index(drop=True)


def _volume_points(ratio, levels):
    for threshold, points in levels:
        if ratio >= threshold:
            return points
    return 0


def evaluate(asset, frame_15m, frame_1h, frame_4h=None):
    fast = indicators(frame_15m)
    slow = indicators(frame_1h)
    four = indicators(frame_4h if frame_4h is not None else resample_4h(frame_1h))
    previous = indicators(frame_15m.iloc[:-1])

    px, atr = fast['close'], fast['atr']
    atr_pct = atr / px * 100.0
    trend_15 = fast['ema9'] > fast['ema21'] and px > fast['sma20']
    trend_1h = slow['ema9'] > slow['ema21'] and slow['close'] > slow['sma20']
    bearish_1h = slow['ema9'] < slow['ema21'] and slow['close'] < slow['sma20']
    trend_4h = four['ema9'] > four['ema21'] and four['close'] > four['sma20']
    bearish_4h = four['ema9'] < four['ema21'] and four['close'] < four['sma20']
    breakout = px > float(frame_15m.high.iloc[-21:-1].max())
    range_regime = abs(fast['sma20'] - fast['sma50']) / px < 0.0025 and 0.5 <= atr_pct <= 2.0
    high_vol = atr_pct > 2.0
    recovery = fast['close'] > fast['open']
    rsi_rising = fast['rsi'] > previous['rsi']
    momentum_improving = fast['macd'] > previous['macd'] or fast['macd'] > fast['signal']

    # Trend score: volume contributes progressively; a quiet pullback is not auto-rejected.
    trend_parts = {
        'estrutura EMA': 25 if fast['ema9'] > fast['ema21'] else (10 if fast['ema9'] >= fast['ema21'] * 0.999 else 0),
        'preço/SMA20': 15 if px > fast['sma20'] else (5 if px >= fast['sma20'] * 0.997 else 0),
        'MACD': 15 if fast['macd'] > fast['signal'] else (5 if fast['macd'] > previous['macd'] else 0),
        'RSI': 10 if 50 <= fast['rsi'] <= 68 else (5 if 45 <= fast['rsi'] < 50 else 0),
        'volume': _volume_points(fast['vol_ratio'], [(1.1, 10), (0.9, 7), (0.75, 4)]),
        'confirmação 1h': 10 if trend_1h else (4 if not bearish_1h else 0),
        'confirmação 4h': 15 if trend_4h else (7 if not bearish_4h else 0),
    }

    breakout_parts = {
        'rompimento': 30 if breakout else 0,
        'volume': _volume_points(fast['vol_ratio'], [(1.5, 25), (1.3, 20), (1.1, 12), (0.9, 5)]),
        'MACD': 10 if fast['macd'] > fast['signal'] else 0,
        'confirmação 1h': 15 if trend_1h else 0,
        'confirmação 4h': 10 if trend_4h else 0,
        'RSI': 10 if 52 <= fast['rsi'] <= 72 else (5 if 48 <= fast['rsi'] < 52 else 0),
    }

    # Reversal uses its own confirmation logic; no breakout-style volume requirement.
    reversal_parts = {
        'regime lateral': 15 if range_regime else 0,
        'RSI/recuperação': 20 if fast['rsi'] <= 35 else (12 if fast['rsi'] <= 40 else (6 if fast['rsi'] <= 45 else 0)),
        'RSI ascendente': 10 if rsi_rising else 0,
        'recuperação do candle': 15 if recovery else 0,
        'preço acima EMA9': 10 if px > fast['ema9'] else 0,
        'MACD melhorando': 10 if momentum_improving else 0,
        'volume': _volume_points(fast['vol_ratio'], [(1.1, 10), (0.9, 7), (0.7, 4)]),
        'confirmação 1h': 5 if not bearish_1h else 0,
        'confirmação 4h': 5 if not bearish_4h else 0,
    }

    parts = {'TENDÊNCIA': trend_parts, 'ROMPIMENTO': breakout_parts, 'REVERSÃO': reversal_parts}
    scores = {name: _clamp(sum(values.values())) for name, values in parts.items()}
    strategy, score = max(scores.items(), key=lambda item: item[1])
    regime = 'ALTA' if trend_1h and trend_4h else ('BAIXA' if bearish_1h and bearish_4h else ('LATERAL' if range_regime else 'TRANSIÇÃO'))
    if high_vol:
        regime += ' / VOLATILIDADE ELEVADA'

    blockers = []
    if bearish_1h:
        blockers.append('tendência de 1h contrária')
    if bearish_4h:
        blockers.append('tendência de 4h contrária')
    if fast['rsi'] >= 75:
        blockers.append('RSI elevado: risco de entrada esticada')
    if strategy == 'TENDÊNCIA' and fast['vol_ratio'] < 0.75:
        blockers.append('volume muito fraco para tendência')
    if strategy == 'ROMPIMENTO':
        if not breakout: blockers.append('rompimento ainda não confirmado')
        if fast['vol_ratio'] < 1.2: blockers.append('rompimento exige volume mínimo de 1,20x')
        if not trend_1h: blockers.append('rompimento exige confirmação de 1h')
    if strategy == 'REVERSÃO':
        if fast['rsi'] > 45: blockers.append('RSI ainda não indica sobrevenda suficiente')
        if not recovery: blockers.append('candle ainda não confirma recuperação compradora')
        if not rsi_rising and not momentum_improving: blockers.append('momentum ainda não confirma reversão')

    if score < 75:
        blockers.append(f'score abaixo do mínimo por {75 - int(round(score))} pontos')

    strategy_ok = True
    if strategy == 'TENDÊNCIA':
        strategy_ok = fast['vol_ratio'] >= 0.75 and not bearish_1h and not bearish_4h
    elif strategy == 'ROMPIMENTO':
        strategy_ok = breakout and fast['vol_ratio'] >= 1.2 and trend_1h and not bearish_4h
    else:
        strategy_ok = fast['rsi'] <= 45 and recovery and (rsi_rising or momentum_improving) and not bearish_1h and not bearish_4h

    eligible = score >= 75 and strategy_ok and atr > 0 and fast['rsi'] < 75
    reasons = [f"volume {fast['vol_ratio']:.2f}x: {'adequado' if fast['vol_ratio'] >= 0.75 else 'fraco'} para a estratégia"]
    if trend_1h: reasons.append('timeframe de 1h confirma tendência positiva')
    if trend_4h: reasons.append('timeframe de 4h confirma tendência positiva')
    if breakout: reasons.append('rompimento da máxima dos 20 candles anteriores')
    reasons.extend(blockers)

    return {
        'asset': asset, 'fast': fast, 'slow': slow, 'four': four,
        'regime': regime, 'strategy': strategy, 'score': int(round(score)),
        'scores': scores, 'score_parts': parts, 'eligible': eligible,
        'reasons': list(dict.fromkeys(reasons)), 'blockers': blockers,
        'breakout': breakout, 'atr_pct': atr_pct,
        'score_gap': max(0, 75 - int(round(score))),
        'trend_15m': trend_15, 'trend_1h': trend_1h, 'trend_4h': trend_4h,
        'volume_ratio': fast['vol_ratio'],
    }
