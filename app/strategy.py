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


def evaluate(asset, frame_15m, frame_1h, frame_4h=None, mode="SWING"):
    """Evaluate a long-only horizon; 2.11.6 evaluates Swing and Position PAPER horizons."""
    mode = str(mode or "SWING").upper()
    if mode not in {"SWING", "POSITION"}:
        raise ValueError(f"Modo indisponível na versão 2.11.6: {mode}. Use SWING ou POSITION.")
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
            'volume': _volume_points(fast['vol_ratio'], [(1.1, 10), (0.9, 7), (0.75, 4)]),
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
            'volume': _volume_points(fast['vol_ratio'], [(1.1, 10), (0.9, 7), (0.75, 4)]),
            f'confirmação {confirm_fast_label}': 25 if trend_1h else (10 if not bearish_1h else 0),
        }
        breakout_confirm = {f'confirmação {confirm_fast_label}': 25 if trend_1h else 0}
        reversal_confirm = {f'confirmação {confirm_fast_label}': 10 if not bearish_1h else 0}

    breakout_parts = {
        'rompimento': 30 if breakout else 0,
        'volume': _volume_points(fast['vol_ratio'], [(1.5, 25), (1.3, 20), (1.1, 12), (0.9, 5)]),
        'MACD': 10 if fast['macd'] > fast['signal'] else 0,
        **breakout_confirm,
        'RSI': 10 if 52 <= fast['rsi'] <= 72 else (5 if 48 <= fast['rsi'] < 52 else 0),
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
        'volume': _volume_points(fast['vol_ratio'], [(1.1, 10), (0.9, 7), (0.7, 4)]),
        **reversal_confirm,
    }

    parts = {'TENDÊNCIA': trend_parts, 'ROMPIMENTO': breakout_parts, 'REVERSÃO': reversal_parts}
    scores = {name: _clamp(sum(values.values())) for name, values in parts.items()}

    # Evaluate each strategy's hard conditions independently. A high score in
    # one setup must not hide another setup that is both valid and above 75.
    common_confirmation_ok = not bearish_1h and not bearish_4h
    strategy_checks = {
        'TENDÊNCIA': fast['vol_ratio'] >= 0.75 and common_confirmation_ok,
        'ROMPIMENTO': breakout and fast['vol_ratio'] >= 1.2 and trend_1h and not bearish_4h,
        'REVERSÃO': (fast['rsi'] <= 45 and recovery and
                     (rsi_rising or momentum_improving) and common_confirmation_ok),
    }
    strategy_eligibility = {
        name: bool(scores[name] >= 75 and strategy_checks[name] and atr > 0 and fast['rsi'] < 75)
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
    if bearish_1h:
        blockers.append(f'tendência de {confirm_fast_label} contrária')
    if mode == "DAY" and bearish_4h:
        blockers.append("tendência de 4h contrária")
    if mode in {"SWING", "POSITION"} and bearish_4h:
        blockers.append("estrutura decisória contrária")
    if fast['rsi'] >= 75:
        blockers.append('RSI elevado: risco de entrada esticada')
    if strategy == 'TENDÊNCIA' and fast['vol_ratio'] < 0.75:
        blockers.append('volume muito fraco para tendência')
    if strategy == 'ROMPIMENTO':
        if not breakout: blockers.append('rompimento ainda não confirmado')
        if fast['vol_ratio'] < 1.2: blockers.append('rompimento exige volume mínimo de 1,20x')
        if not trend_1h: blockers.append(f'rompimento exige confirmação de {confirm_fast_label}')
    if strategy == 'REVERSÃO':
        if fast['rsi'] > 45: blockers.append('RSI ainda não indica sobrevenda suficiente')
        if not recovery: blockers.append('candle ainda não confirma recuperação compradora')
        if not rsi_rising and not momentum_improving: blockers.append('momentum ainda não confirma reversão')

    if score < 75:
        blockers.append(f'score abaixo do mínimo por {75 - int(round(score))} pontos')

    eligible = strategy_eligibility[strategy]
    pre_entry = 60 <= score < 75 and atr > 0 and fast['rsi'] < 75
    pre_entry_reasons = []
    if pre_entry:
        if not momentum['accelerating']:
            pre_entry_reasons.append('aguardando aceleração positiva do momentum')
        if strategy == 'TENDÊNCIA' and fast['macd'] <= fast['signal']:
            pre_entry_reasons.append('aguardando MACD acima da linha de sinal')
        if strategy == 'REVERSÃO' and not (recovery and (rsi_rising or momentum_improving or bullish_divergence)):
            pre_entry_reasons.append('aguardando confirmação de recuperação')
        if not trend_1h:
            pre_entry_reasons.append(f'aguardando confirmação positiva em {confirm_fast_label}')
        if mode == "DAY" and not trend_4h:
            pre_entry_reasons.append('aguardando confirmação positiva em 4h')
        if mode in {"SWING", "POSITION"} and not trend_4h:
            pre_entry_reasons.append('aguardando estrutura positiva no timeframe decisório')
        if not pre_entry_reasons:
            pre_entry_reasons.append('score próximo do mínimo; aguardando novo candle fechado')
    reasons = [f"volume {fast['vol_ratio']:.4f}x: {'adequado' if fast['vol_ratio'] >= 0.75 else 'fraco'} para a estratégia"]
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
        'score_gap': max(0, 75 - int(round(score))),
        'trend_15m': trend_15 if mode == 'DAY' else None, 'trend_1h': trend_1h if mode == 'DAY' else None,
        'trend_4h': trend_4h, 'trend_daily': trend_1h if mode == 'SWING' else None,
        'trend_weekly': trend_1h if mode == 'POSITION' else None, 'strategy_mode': mode,
        'volume_ratio': fast['vol_ratio'],
        'momentum': momentum,
        'bullish_divergence': bullish_divergence,
        'pre_entry': pre_entry,
        'pre_entry_reasons': pre_entry_reasons,
    }


def _median_indicator_payload(results, key):
    """Aggregate comparable numeric indicators without merging source candles."""
    fields = set.intersection(*(set(item[key]) for item in results))
    return {field: float(pd.Series([item[key][field] for item in results]).median())
            for field in fields}


def evaluate_equal_consensus(asset, decision_interval, confirm_interval, structure_interval, mode="SWING"):
    """Score each exchange independently, then combine scores with equal votes.

    Strong consensus: all three venues mark the selected setup eligible.
    Moderate consensus: two venues mark it eligible, the average score is at
    least 80, and the third venue does not show a bearish regime. The normal
    strategy minimum remains 75. Fewer than two eligible votes never qualifies.
    """
    from collections import Counter
    from .market import source_frames

    venues = ("hyperliquid", "binance", "coinbase")

    def get_interval_frames(interval):
        if interval == "1w":
            daily = source_frames(asset, "1d")
            if set(daily) != set(venues):
                raise ValueError(f"Fontes diárias independentes incompletas para {asset}; Position indisponível.")
            return {name: resample_1w(daily[name]) for name in venues}
        data = source_frames(asset, interval)
        if set(data) != set(venues):
            raise ValueError(f"Fontes independentes incompletas para {asset} {interval}; consenso bloqueado.")
        return data

    decision = get_interval_frames(decision_interval)
    confirm = get_interval_frames(confirm_interval)
    structure = get_interval_frames(structure_interval)
    independent = {}
    for venue in venues:
        independent[venue] = evaluate(
            asset, decision[venue], confirm[venue], structure[venue], mode=mode
        )

    strategy_names = ("TENDÊNCIA", "ROMPIMENTO", "REVERSÃO")
    average_scores = {
        name: float(pd.Series([independent[v]["scores"][name] for v in venues]).mean())
        for name in strategy_names
    }
    eligible_votes = {
        name: sum(bool(independent[v]["strategy_eligibility"].get(name)) for v in venues)
        for name in strategy_names
    }
    bearish_dissent_by_strategy = {
        name: any(
            independent[v].get("regime", "").startswith("BAIXA")
            and not independent[v]["strategy_eligibility"].get(name, False)
            for v in venues
        ) for name in strategy_names
    }
    strategy_qualified = {
        name: bool(
            eligible_votes[name] == 3 and average_scores[name] >= 75
            or eligible_votes[name] == 2 and average_scores[name] >= 80
            and not bearish_dissent_by_strategy[name]
        ) for name in strategy_names
    }
    chosen = max(strategy_names, key=lambda name: (strategy_qualified[name],
                                                    eligible_votes[name], average_scores[name]))
    score = average_scores[chosen]
    votes = eligible_votes[chosen]
    bearish_dissent = bearish_dissent_by_strategy[chosen]
    if votes == 3:
        consensus_level = "FORTE"
        additional_confirmation = score >= 75
    elif votes == 2:
        consensus_level = "MODERADO"
        additional_confirmation = score >= 80 and not bearish_dissent
    else:
        consensus_level = "SEM_CONSENSO"
        additional_confirmation = False
    eligible = bool(votes >= 2 and score >= 75 and additional_confirmation)

    score_parts = {}
    for part_name in independent[venues[0]]["score_parts"]:
        component_names = set.intersection(*[
            set(independent[v]["score_parts"].get(part_name, {})) for v in venues
        ])
        score_parts[part_name] = {
            component: float(pd.Series([
                independent[v]["score_parts"][part_name][component] for v in venues
            ]).mean()) for component in component_names
        }

    regimes = Counter(independent[v]["regime"].split(" / ")[0] for v in venues)
    regime, regime_count = regimes.most_common(1)[0]
    if regime_count < 2:
        regime = "MISTA"
    if any("VOLATILIDADE ELEVADA" in independent[v]["regime"] for v in venues):
        regime += " / VOLATILIDADE ELEVADA"

    def majority(field):
        return sum(bool(independent[v].get(field)) for v in venues) >= 2

    momentum = {
        "histogram": float(pd.Series([independent[v]["momentum"]["histogram"] for v in venues]).median()),
        "acceleration": float(pd.Series([independent[v]["momentum"]["acceleration"] for v in venues]).median()),
        "accelerating": sum(bool(independent[v]["momentum"]["accelerating"]) for v in venues) >= 2,
    }
    fast = _median_indicator_payload([independent[v] for v in venues], "fast")
    slow = _median_indicator_payload([independent[v] for v in venues], "slow")
    four = _median_indicator_payload([independent[v] for v in venues], "four")

    blockers = []
    for venue in venues:
        for reason in independent[venue].get("blockers", []):
            if reason not in blockers:
                blockers.append(reason)
    if votes < 2:
        blockers.append(f"consenso insuficiente: apenas {votes}/3 fontes elegíveis para {chosen}")
    elif votes == 2 and score < 80:
        blockers.append("consenso moderado exige score médio mínimo de 80")
    elif votes == 2 and bearish_dissent:
        blockers.append("consenso moderado bloqueado por divergência baixista da terceira fonte")

    source_summary = {}
    for venue in venues:
        item = independent[venue]
        source_summary[venue] = {
            "weight": 1.0 / 3.0,
            "score": int(round(item["scores"][chosen])),
            "strategy": chosen,
            "preferred_strategy": item["strategy"],
            "regime": item["regime"],
            "eligible": bool(item["strategy_eligibility"].get(chosen, False)),
            "rsi": float(item["fast"]["rsi"]),
            "volume_ratio": float(item["volume_ratio"]),
        }

    reasons = [f"consenso {consensus_level.lower()}: {votes}/3 fontes elegíveis para {chosen}",
               f"score médio igualitário {score:.1f}/100"]
    if bearish_dissent:
        reasons.append("uma fonte apresenta regime baixista; confirmação adicional exigida")
    for venue in venues:
        for reason in independent[venue].get("reasons", []):
            if reason not in reasons:
                reasons.append(f"{venue}: {reason}")

    candle_times = [independent[v].get("candle_time") for v in venues]
    if len(set(candle_times)) != 1:
        raise ValueError(f"Candles de decisão desalinhados entre fontes para {asset} {mode}.")

    return {
        "asset": asset, "fast": fast, "slow": slow, "four": four,
        "candle_time": candle_times[0], "regime": regime,
        "strategy": chosen, "score": int(round(score)), "scores": average_scores,
        "score_parts": score_parts,
        "strategy_eligibility": strategy_qualified,
        "eligible": eligible, "reasons": list(dict.fromkeys(reasons)),
        "blockers": list(dict.fromkeys(blockers)), "breakout": majority("breakout"),
        "atr_pct": float(pd.Series([independent[v]["atr_pct"] for v in venues]).median()),
        "score_gap": max(0, 75 - int(round(score))),
        "trend_4h": majority("trend_4h"),
        "trend_daily": majority("trend_daily"), "trend_weekly": majority("trend_weekly"),
        "strategy_mode": str(mode).upper(), "volume_ratio": float(pd.Series([independent[v]["volume_ratio"] for v in venues]).median()),
        "momentum": momentum, "bullish_divergence": majority("bullish_divergence"),
        "pre_entry": bool(60 <= score < 75 and votes >= 2),
        "pre_entry_reasons": ["aguardando score mínimo de 75 e confirmação entre as fontes"],
        "consensus_level": consensus_level, "consensus_votes": votes,
        "consensus_source_weights": {venue: 1.0 / 3.0 for venue in venues},
        "consensus_additional_confirmation": additional_confirmation,
        "consensus_bearish_dissent": bearish_dissent,
        "source_evaluations": source_summary,
        "consensus_method": "independent_signal_equal_weight_vote",
    }
