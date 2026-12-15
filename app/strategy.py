"""Adaptive long-only strategy scoring. Analysis only; execution remains PAPER."""
from .analysis import indicators


def _clamp(value, low=0.0, high=100.0):
    return max(low, min(high, float(value)))


def evaluate(asset, frame_15m, frame_1h):
    fast = indicators(frame_15m)
    slow = indicators(frame_1h)
    px, atr = fast['close'], fast['atr']
    atr_pct = atr / px * 100.0
    trend_15 = fast['ema9'] > fast['ema21'] and fast['close'] > fast['sma20']
    trend_1h = slow['ema9'] > slow['ema21'] and slow['close'] > slow['sma20']
    bearish_1h = slow['ema9'] < slow['ema21'] and slow['close'] < slow['sma20']
    breakout = px > float(frame_15m.high.iloc[-21:-1].max())
    range_regime = abs(fast['sma20'] - fast['sma50']) / px < 0.0025 and 0.8 <= atr_pct <= 2.0
    high_vol = atr_pct > 2.0

    # Trend-following score (0-100).
    trend_score = 0
    trend_score += 25 if fast['ema9'] > fast['ema21'] else 0
    trend_score += 20 if px > fast['sma20'] else 0
    trend_score += 15 if fast['macd'] > fast['signal'] else 0
    trend_score += 10 if 50 <= fast['rsi'] <= 68 else (5 if 45 <= fast['rsi'] < 50 else 0)
    trend_score += 10 if fast['vol_ratio'] >= 1.1 else 0
    trend_score += 20 if trend_1h else (8 if not bearish_1h else 0)

    # Breakout score rewards a confirmed close above the prior 20-candle range.
    breakout_score = 0
    breakout_score += 35 if breakout else 0
    breakout_score += 20 if fast['vol_ratio'] >= 1.3 else (10 if fast['vol_ratio'] >= 1.1 else 0)
    breakout_score += 15 if fast['macd'] > fast['signal'] else 0
    breakout_score += 20 if trend_1h else 0
    breakout_score += 10 if 52 <= fast['rsi'] <= 72 else 0

    # Mean-reversion is deliberately conservative: oversold alone is not a buy.
    recovery = fast['close'] > fast['open']
    mean_score = 0
    mean_score += 25 if range_regime else 0
    mean_score += 20 if fast['rsi'] <= 35 else (10 if fast['rsi'] <= 40 else 0)
    mean_score += 20 if px > fast['ema9'] else 0
    mean_score += 15 if fast['macd'] > fast['signal'] else 0
    mean_score += 10 if fast['vol_ratio'] >= 1.1 else 0
    mean_score += 5 if not bearish_1h else 0
    mean_score += 10 if recovery else 0

    scores = {'TENDÊNCIA': _clamp(trend_score), 'ROMPIMENTO': _clamp(breakout_score), 'REVERSÃO': _clamp(mean_score)}
    strategy, score = max(scores.items(), key=lambda item: item[1])
    regime = 'ALTA' if trend_1h else ('BAIXA' if bearish_1h else ('LATERAL' if range_regime else 'TRANSIÇÃO'))
    if high_vol:
        regime += ' / VOLATILIDADE ELEVADA'
    reasons = []
    if trend_1h: reasons.append('timeframe de 1h confirma tendência positiva')
    else: reasons.append('timeframe de 1h ainda não confirma tendência positiva')
    if breakout: reasons.append('rompimento da máxima dos 20 candles anteriores')
    if fast['vol_ratio'] >= 1.1: reasons.append(f'volume {fast["vol_ratio"]:.2f}x a média')
    else: reasons.append('volume abaixo da confirmação mínima')
    if fast['rsi'] > 72: reasons.append('RSI elevado: risco de entrada esticada')
    if bearish_1h: reasons.append('tendência de 1h contrária; entrada bloqueada')
    eligible = score >= 75 and not bearish_1h and atr > 0 and fast['rsi'] < 75
    return {
        'asset': asset, 'fast': fast, 'slow': slow, 'regime': regime,
        'strategy': strategy, 'score': int(round(score)), 'scores': scores,
        'eligible': eligible, 'reasons': reasons, 'breakout': breakout,
        'atr_pct': atr_pct,
    }
