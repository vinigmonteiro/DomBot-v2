"""Adaptive long-only scoring for PAPER simulation; no exchange execution."""
import pandas as pd
from .analysis import indicators

MIN_SCORE = 70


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


def resample_1w(frame_1d):
    """Build complete UTC Monday-to-Monday weekly candles from closed daily candles only."""
    if frame_1d is None or len(frame_1d) < 420:
        raise ValueError("Histórico diário insuficiente para Position Trade: necessários ao menos 420 candles.")
    x = frame_1d.copy()
    x["time"] = pd.to_datetime(x["time"], utc=True)
    x = x.sort_values("time").drop_duplicates("time").set_index("time")
    grouped = x.resample("W-MON", origin="start_day", label="left", closed="left")
    rows = []
    for bucket, part in grouped:
        if len(part) != 7:
            continue
        expected = pd.date_range(bucket, periods=7, freq="1D", tz="UTC")
        if not part.index.equals(expected):
            continue
        rows.append({
            # Timestamp is the candle CLOSE (next Monday 00:00 UTC), not its
            # opening boundary. Backtests can then enforce no-look-ahead.
            "time": bucket + pd.Timedelta(days=7), "open": float(part.open.iloc[0]),
            "high": float(part.high.max()), "low": float(part.low.min()),
            "close": float(part.close.iloc[-1]), "volume": float(part.volume.sum()),
        })
    result = pd.DataFrame(rows)
    if len(result) < 60:
        raise ValueError(f"Histórico semanal insuficiente: {len(result)} candles completos; necessários 60.")
    return result.reset_index(drop=True)


def _volume_points(ratio, levels):
    for threshold, points in levels:
        if ratio >= threshold:
            return points
    return 0


def _rsi_series(close):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = gain / loss.replace(0, float("nan"))
    rsi = 100 - 100 / (1 + rs)
    rsi = rsi.mask((loss == 0) & (gain > 0), 100.0)
    rsi = rsi.mask((loss == 0) & (gain == 0), 50.0)
    return rsi


def _momentum_state(frame, atr):
    close = pd.to_numeric(frame.close, errors="coerce")
    macd = close.ewm(span=12, adjust=False, min_periods=26).mean() - close.ewm(
        span=26, adjust=False, min_periods=26
    ).mean()
    signal = macd.ewm(span=9, adjust=False, min_periods=9).mean()
    hist = (macd - signal).dropna()
    if len(hist) < 3 or atr <= 0:
        return {"histogram": 0.0, "acceleration": 0.0, "accelerating": False}
    acceleration = float((hist.iloc[-1] - hist.iloc[-2]) / atr)
    accelerating = bool(hist.iloc[-1] > hist.iloc[-2] > hist.iloc[-3])
    return {"histogram": float(hist.iloc[-1]), "acceleration": acceleration,
            "accelerating": accelerating}


def _bullish_rsi_divergence(frame):
    if frame is None or len(frame) < 35:
        return False
    x = frame.reset_index(drop=True)
    rsi = _rsi_series(pd.to_numeric(x.close, errors="coerce"))
    previous = x.iloc[-23:-3]
    recent = x.iloc[-3:]
    if previous.empty or recent.empty:
        return False
    prev_idx = int(previous.low.astype(float).idxmin())
    recent_idx = int(recent.low.astype(float).idxmin())
    prev_rsi, recent_rsi = rsi.iloc[prev_idx], rsi.iloc[recent_idx]
    if pd.isna(prev_rsi) or pd.isna(recent_rsi):
        return False
    return bool(float(x.loc[recent_idx, "low"]) < float(x.loc[prev_idx, "low"])
                and float(recent_rsi) >= float(prev_rsi) + 2.0)


def correlation_risk(asset, frames, active_symbols):
    """Return a conservative sizing multiplier from 15m return correlations."""
    correlations = {}
    if not active_symbols:
        return 1.0, correlations
    try:
        returns = {}
        for symbol in set(active_symbols) | {asset}:
            frame = frames.get(symbol)
            if frame is None or len(frame) < 30:
                continue
            returns[symbol] = frame.set_index("time").close.astype(float).pct_change()
        matrix = pd.concat(returns, axis=1).dropna().tail(96).corr()
        for symbol in active_symbols:
            if symbol in matrix.columns and asset in matrix.columns:
                value = float(matrix.loc[asset, symbol])
                if pd.notna(value):
                    correlations[symbol] = value
        max_corr = max(correlations.values(), default=0.0)
        if max_corr >= 0.85:
            return 0.50, correlations
        if max_corr >= 0.70:
            return 0.75, correlations
    except Exception:
        return 1.0, {}
    return 1.0, correlations



def select_strategy_candidate(candidates):
    """Prefer any eligible setup over blocked setups; then maximize score."""
    candidates = list(candidates)
    if not candidates:
        raise ValueError("Nenhuma estratégia disponível para seleção.")
    return max(candidates, key=lambda item: (bool(item[1].get("eligible")), int(item[1].get("score", 0))))


def evaluate(asset, frame_15m, frame_1h, frame_4h=None, mode="SWING", signal_context="EXECUTION"):
    """Evaluate a long-only horizon; MONITOR context is alert-only, never an order signal."""
    mode = str(mode or "SWING").upper()
    if mode not in {"SWING", "POSITION"}:
        raise ValueError(f"Modo indisponível nesta versão: {mode}. Use SWING ou POSITION.")
    signal_context = str(signal_context or "EXECUTION").upper()
    if signal_context not in {"EXECUTION", "MONITOR"}:
        raise ValueError("signal_context deve ser EXECUTION ou MONITOR.")
    monitor_only = signal_context == "MONITOR" and mode == "SWING"
    fast = indicators(frame_15m)
    slow = indicators(frame_1h)
    four = indicators(frame_4h if frame_4h is not None else resample_4h(frame_1h))
    previous = indicators(frame_15m.iloc[:-1])
    confirm_fast_label = "1h" if mode == "DAY" else ("1d" if mode == "SWING" else "1w")
    confirm_slow_label = "4h"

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
    momentum = _momentum_state(frame_15m, atr)
    bullish_divergence = _bullish_rsi_divergence(frame_15m)
    # RSI extension is a score penalty, not an automatic veto. Only an extreme
    # reading accompanied by fading RSI and MACD momentum is a hard exhaustion block.
    rsi_penalty = (-15 if fast['rsi'] >= 85 else (-10 if fast['rsi'] > 80 else (-5 if fast['rsi'] > 72 else 0)))
    rsi_exhaustion = bool(fast['rsi'] >= 85 and not rsi_rising and not momentum_improving)
    # 1m volume is displayed as context only. Actual Swing execution is scored
    # on closed 4h candles, where the volume confirmation remains active.
    trend_volume_points = 0 if monitor_only else _volume_points(fast['vol_ratio'], [(1.1, 10), (0.9, 7), (0.75, 4)])
    breakout_volume_points = 0 if monitor_only else _volume_points(fast['vol_ratio'], [(1.5, 25), (1.3, 20), (1.1, 12), (0.9, 5)])
    reversal_volume_points = 0 if monitor_only else _volume_points(fast['vol_ratio'], [(1.1, 10), (0.9, 7), (0.7, 4)])

    # Confirmation horizons are independent: DAY = 15m + 1h + 4h;
    # SWING = 4h + 1d; POSITION = 1d + 1w. The third argument is the
    # decision frame itself for long horizons, not an extra confirmation.
    if mode == "DAY":
        trend_parts = {
            'estrutura EMA': 25 if fast['ema9'] > fast['ema21'] else (10 if fast['ema9'] >= fast['ema21'] * 0.999 else 0),
            'preço/SMA20': 15 if px > fast['sma20'] else (5 if px >= fast['sma20'] * 0.997 else 0),
            'MACD': 10 if fast['macd'] > fast['signal'] else (4 if fast['macd'] > previous['macd'] else 0),
            'aceleração momentum': 5 if momentum['accelerating'] else (2 if momentum['acceleration'] > 0 else 0),
            'RSI': 10 if 50 <= fast['rsi'] <= 68 else (5 if 45 <= fast['rsi'] < 50 else 0),
            'penalidade RSI esticado': rsi_penalty,
            'volume': trend_volume_points,
            'confirmação 1h': 10 if trend_1h else (4 if not bearish_1h else 0),
            'confirmação 4h': 15 if trend_4h else (7 if not bearish_4h else 0),
        }
        breakout_confirm = {'confirmação 1h': 15 if trend_1h else 0,
                            'confirmação 4h': 10 if trend_4h else 0}
        reversal_confirm = {'confirmação 1h': 5 if not bearish_1h else 0,
                            'confirmação 4h': 5 if not bearish_4h else 0}
    else:
        trend_parts = {
            'estrutura EMA': 25 if fast['ema9'] > fast['ema21'] else (10 if fast['ema9'] >= fast['ema21'] * 0.999 else 0),
            'preço/SMA20': 15 if px > fast['sma20'] else (5 if px >= fast['sma20'] * 0.997 else 0),
            'MACD': 10 if fast['macd'] > fast['signal'] else (4 if fast['macd'] > previous['macd'] else 0),
            'aceleração momentum': 5 if momentum['accelerating'] else (2 if momentum['acceleration'] > 0 else 0),
            'RSI': 10 if 50 <= fast['rsi'] <= 68 else (5 if 45 <= fast['rsi'] < 50 else 0),
            'penalidade RSI esticado': rsi_penalty,
            'volume': trend_volume_points,
            f'confirmação {confirm_fast_label}': 25 if trend_1h else (10 if not bearish_1h else 0),
        }
        breakout_confirm = {f'confirmação {confirm_fast_label}': 25 if trend_1h else 0}
        reversal_confirm = {f'confirmação {confirm_fast_label}': 10 if not bearish_1h else 0}

    breakout_parts = {
        'rompimento': 30 if breakout else 0,
        'volume': breakout_volume_points,
        'MACD': 10 if fast['macd'] > fast['signal'] else 0,
        **breakout_confirm,
        'RSI': 10 if 52 <= fast['rsi'] <= 72 else (5 if 48 <= fast['rsi'] < 52 else 0),
        'penalidade RSI esticado': rsi_penalty,
    }

    # Reversal uses its own confirmation logic; no breakout-style volume requirement.
    reversal_parts = {
        'regime lateral': 15 if range_regime else 0,
        'RSI/recuperação': 15 if fast['rsi'] <= 35 else (10 if fast['rsi'] <= 40 else (5 if fast['rsi'] <= 45 else 0)),
        'RSI ascendente': 10 if rsi_rising else 0,
        'recuperação do candle': 10 if recovery else 0,
        'preço acima EMA9': 10 if px > fast['ema9'] else 0,
        'MACD melhorando': 5 if momentum_improving else 0,
        'aceleração momentum': 5 if momentum['accelerating'] else (2 if momentum['acceleration'] > 0 else 0),
        'divergência altista RSI': 10 if bullish_divergence else 0,
        'volume': reversal_volume_points,
        **reversal_confirm,
    }

    parts = {'TENDÊNCIA': trend_parts, 'ROMPIMENTO': breakout_parts, 'REVERSÃO': reversal_parts}
    scores = {name: _clamp(sum(values.values())) for name, values in parts.items()}

    # Evaluate each strategy's hard conditions independently. A high score in
    # one setup must not hide another setup that is valid and above MIN_SCORE.
    # Swing: 4h is the principal structural filter; a bearish daily trend
    # reduces score but is not an automatic veto. Position retains daily
    # structure plus weekly confirmation. The 1m monitor is alert-only and
    # cannot veto Swing based on 1m volume.
    common_confirmation_ok = (not bearish_4h) if mode == "SWING" else (not bearish_1h and not bearish_4h)
    trend_volume_ok = monitor_only or fast['vol_ratio'] >= 0.75
    breakout_volume_ok = monitor_only or fast['vol_ratio'] >= 1.2
    breakout_confirmation_ok = (not bearish_4h) if mode == "SWING" else (trend_1h and not bearish_4h)
    strategy_checks = {
        'TENDÊNCIA': trend_volume_ok and common_confirmation_ok and not rsi_exhaustion,
        'ROMPIMENTO': breakout and breakout_volume_ok and breakout_confirmation_ok and not rsi_exhaustion,
        'REVERSÃO': (fast['rsi'] <= 45 and recovery and
                     (rsi_rising or momentum_improving) and common_confirmation_ok),
    }
    strategy_eligibility = {
        name: bool(scores[name] >= MIN_SCORE and strategy_checks[name] and atr > 0)
        for name in scores
    }
    # Prefer an actually eligible setup over a higher-scoring but blocked one.
    # If none is eligible, retain the highest-scoring strategy for diagnostics.
    strategy = max(scores, key=lambda name: (strategy_eligibility[name], scores[name]))
    score = scores[strategy]
    strategy_ok = strategy_checks[strategy]
    regime = 'ALTA' if trend_1h and trend_4h else ('BAIXA' if bearish_1h and bearish_4h else ('LATERAL' if range_regime else 'TRANSIÇÃO'))
    if high_vol:
        regime += ' / VOLATILIDADE ELEVADA'

    blockers = []
    if mode == "POSITION" and bearish_1h:
        blockers.append('tendência semanal contrária')
    if mode == "DAY" and bearish_4h:
        blockers.append("tendência de 4h contrária")
    if mode in {"SWING", "POSITION"} and bearish_4h:
        blockers.append("estrutura decisória contrária")
    if rsi_exhaustion:
        blockers.append('RSI extremo acompanhado de perda de momentum: possível exaustão')
    if strategy == 'TENDÊNCIA' and fast['vol_ratio'] < 0.75 and not monitor_only:
        blockers.append('volume insuficiente no timeframe decisório para tendência')
    if strategy == 'ROMPIMENTO':
        if not breakout: blockers.append('rompimento ainda não confirmado')
        if fast['vol_ratio'] < 1.2 and not monitor_only: blockers.append('rompimento exige volume mínimo de 1,20x no timeframe decisório')
        if mode == "POSITION" and not trend_1h: blockers.append(f'rompimento exige confirmação de {confirm_fast_label}')
    if strategy == 'REVERSÃO':
        if fast['rsi'] > 45: blockers.append('RSI ainda não indica sobrevenda suficiente')
        if not recovery: blockers.append('candle ainda não confirma recuperação compradora')
        if not rsi_rising and not momentum_improving: blockers.append('momentum ainda não confirma reversão')

    if score < MIN_SCORE:
        blockers.append(f'score abaixo do mínimo por {MIN_SCORE - int(round(score))} pontos')

    eligible = strategy_eligibility[strategy]
    pre_entry = 60 <= score < MIN_SCORE and atr > 0
    pre_entry_reasons = []
    if pre_entry:
        if not momentum['accelerating']:
            pre_entry_reasons.append('aguardando aceleração positiva do momentum')
        if strategy == 'TENDÊNCIA' and fast['macd'] <= fast['signal']:
            pre_entry_reasons.append('aguardando MACD acima da linha de sinal')
        if strategy == 'REVERSÃO' and not (recovery and (rsi_rising or momentum_improving or bullish_divergence)):
            pre_entry_reasons.append('aguardando confirmação de recuperação')
        if mode == "POSITION" and not trend_1h:
            pre_entry_reasons.append('aguardando confirmação positiva em 1w')
        if mode == "SWING" and bearish_1h:
            pre_entry_reasons.append('tendência diária contrária: contexto desfavorável, não veto isolado')
        if mode in {"SWING", "POSITION"} and not trend_4h:
            pre_entry_reasons.append('aguardando estrutura positiva no timeframe decisório')
        if not pre_entry_reasons:
            pre_entry_reasons.append('score próximo do mínimo; aguardando novo candle fechado')
    if monitor_only:
        volume_reason = f"volume 1m {fast['vol_ratio']:.4f}x: informativo; não bloqueia Swing isoladamente"
    else:
        volume_reason = f"volume {fast['vol_ratio']:.4f}x: {'adequado' if fast['vol_ratio'] >= 0.75 else 'fraco'} no timeframe decisório"
    reasons = [volume_reason]
    if rsi_penalty < 0:
        reasons.append(f'RSI esticado: penalidade de {abs(rsi_penalty)} pontos; não é bloqueio automático')
    if mode == "SWING" and bearish_1h:
        reasons.append('tendência diária contrária: fator de contexto/penalização, não veto isolado')
    if trend_1h: reasons.append(f'timeframe de {confirm_fast_label} confirma tendência positiva')
    if trend_4h:
        reasons.append(f'estrutura decisória {"4h" if mode == "SWING" else "1d"} positiva' if mode in {"SWING", "POSITION"}
                       else 'timeframe de 4h confirma tendência positiva')
    if breakout: reasons.append('rompimento da máxima dos 20 candles anteriores')
    reasons.extend(blockers)

    return {
        'asset': asset, 'fast': fast, 'slow': slow, 'four': four,
        'candle_time': str(frame_15m.iloc[-1].time) if 'time' in frame_15m.columns else None,
        'regime': regime, 'strategy': strategy, 'score': int(round(score)),
        'scores': scores, 'score_parts': parts, 'strategy_eligibility': strategy_eligibility, 'eligible': eligible,
        'reasons': list(dict.fromkeys(reasons)), 'blockers': blockers,
        'breakout': breakout, 'atr_pct': atr_pct,
        'score_gap': max(0, MIN_SCORE - int(round(score))),
        'trend_15m': trend_15 if mode == 'DAY' else None, 'trend_1h': trend_1h if mode == 'DAY' else None,
        'trend_4h': trend_4h, 'trend_daily': trend_1h if mode == 'SWING' else None,
        'trend_weekly': trend_1h if mode == 'POSITION' else None, 'strategy_mode': mode,
        'volume_ratio': fast['vol_ratio'],
        'momentum': momentum,
        'bullish_divergence': bullish_divergence,
        'rsi_penalty': rsi_penalty, 'rsi_exhaustion': rsi_exhaustion,
        'bearish_daily': bool(bearish_1h) if mode == 'SWING' else None,
        'bearish_4h': bool(bearish_4h), 'signal_context': signal_context,
        'pre_entry': pre_entry,
        'pre_entry_reasons': pre_entry_reasons,
    }
