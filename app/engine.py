"""Adaptive PAPER-only execution engine. No exchange order endpoints are used."""
import logging
import time
import json
from datetime import datetime, timezone
from .config import RISK, MAX_POS, RR, MAX_ALLOCATION, MAX_AGGREGATE_RISK
from .store import (balances, equity, open_position, close_position, open_positions,
                    paused, FEE, update_position_management, record_score_snapshot, put, get, sell_wallet_inventory)
from .market import market_snapshot, ASSETS, execution_quality, source_health
from .news import severe_news_alerts
from .macro import collect as collect_macro
from .strategy import evaluate, resample_4h, resample_1w, correlation_risk, select_strategy_candidate
from .analysis import indicators

logger = logging.getLogger(__name__)
MIN_SCORE = 75


def _positive(value):
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def _aggregate_stop_risk(positions):
    """Conservative remaining stop risk, including estimated exit and entry fees."""
    total = 0.0
    for pos in positions:
        qty = float(pos["qty"])
        entry = float(pos["entry_price"])
        stop = float(pos["stop"])
        fee_remaining = float(pos["entry_fee_remaining"])
        total += max(0.0, (entry - stop) * qty + fee_remaining + qty * stop * FEE)
    return total



def _day_trade_close_due(opened_at, now=None):
    """Legacy compatibility helper only; 2.10.1 no longer creates Day Trades."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Sao_Paulo")
    current = now or datetime.now(tz)
    current = current.replace(tzinfo=timezone.utc).astimezone(tz) if current.tzinfo is None else current.astimezone(tz)
    opened = datetime.fromisoformat(str(opened_at).replace("Z", "+00:00"))
    opened = opened.replace(tzinfo=timezone.utc) if opened.tzinfo is None else opened
    opened = opened.astimezone(tz)
    return current.date() > opened.date() or (current.date() == opened.date() and current.hour * 60 + current.minute >= 1425)



def minute_monitor():
    """Refresh validated 1m market readings and manage PAPER stops/targets.

    This monitor never evaluates or opens a strategy position. Swing/Position
    decisions remain on their configured 4h/1d/1w closed-candle horizons.
    """
    import pandas as pd
    from datetime import datetime, timezone

    read_at = datetime.now(timezone.utc)
    frames, errors = market_snapshot(interval="1m", limit=100)
    statuses = source_health()
    notes = []

    # Persist the last validated one-minute reading for /mercado and /saude.
    for asset in ASSETS:
        frame = frames.get(asset)
        if frame is None or frame.empty:
            error = errors.get(asset, "sem candle validado")
            put(f"minute_market_{asset}", json.dumps({
                "status": "FAIL", "error": str(error), "read_at": read_at.isoformat()
            }))
            notes.append(f"{asset}: leitura de 1m indisponível ({error}).")
            continue
        latest = frame.iloc[-1]
        previous = frame.iloc[-2] if len(frame) > 1 else None
        price = float(latest.close)
        change_pct = ((price / float(previous.close)) - 1.0) * 100.0 if previous is not None and float(previous.close) > 0 else 0.0
        source = statuses.get(f"{asset}_1m", {})
        payload = {
            "status": source.get("status", "OK"),
            "price": price, "change_1m_pct": change_pct,
            "high": float(latest.high), "low": float(latest.low),
            "candle_at": pd.Timestamp(latest.time).tz_convert("UTC").isoformat(),
            "read_at": read_at.isoformat(),
            "analysis_source": source.get("analysis_source", "desconhecida"),
            "validation_source": source.get("validation_source", "desconhecida"),
            "failed_source": source.get("failed_source", ""),
            "fallback_source": source.get("fallback_source", ""),
        }
        put(f"minute_market_{asset}", json.dumps(payload, ensure_ascii=False))

    # Backfill up to the last 100 closed 1m candles after each position's own
    # checkpoint, so a delayed scheduler/restart does not silently skip touches.
    for original in list(open_positions()):
        pos = dict(original)
        asset = str(pos["symbol"]).upper()
        frame = frames.get(asset)
        if frame is None or frame.empty:
            continue
        position_id = int(pos["id"])
        checkpoint_key = f"minute_stop_checkpoint_{position_id}"
        checkpoint = pd.to_datetime(get(checkpoint_key, ""), utc=True, errors="coerce")
        candle_times = pd.to_datetime(frame["time"], utc=True, errors="coerce")
        if pd.isna(checkpoint):
            opened = pd.to_datetime(pos.get("opened_at", ""), utc=True, errors="coerce")
            if pd.notna(opened):
                # Only use full minute candles that start at/after the first
                # minute boundary following entry; avoid pre-entry OHLC ranges.
                first_full_minute = opened.ceil("min")
                pending = frame.loc[candle_times >= first_full_minute].copy()
            else:
                pending = frame.tail(1).copy()
        else:
            pending = frame.loc[candle_times > checkpoint].copy()
        if pending.empty:
            continue

        for _, candle in pending.iterrows():
            stop, target = float(pos["stop"]), float(pos["target"])
            low, high, opn = float(candle.low), float(candle.high), float(candle.open)
            candle_ts = pd.Timestamp(candle.time).tz_convert("UTC").isoformat()
            stop_hit, target_hit = low <= stop, high >= target
            if stop_hit or target_hit:
                if stop_hit:  # conservative priority if both levels trade in one minute
                    execution, reason = min(stop, opn), "stop-loss tocado no candle de 1m"
                else:
                    execution, reason = max(target, opn), "alvo final tocado no candle de 1m"
                if close_position(position_id, float(pos["qty"]), execution, "Saída PAPER: " + reason):
                    notes.append(f"FECHAMENTO PAPER #{position_id} {asset} @ ${execution:.4f}: {reason}.")
                put(checkpoint_key, candle_ts)
                break

            entry, qty = float(pos["entry_price"]), float(pos["qty"])
            original_risk = max(0.0, (target - entry) / RR)
            if original_risk > 0 and high >= entry + original_risk and not int(pos.get("partial_taken", 0)):
                partial_qty = qty * 0.35
                partial_price = max(entry + original_risk, opn)
                if close_position(position_id, partial_qty, partial_price,
                                  "Realização parcial PAPER de 35% em +1R (monitor 1m)"):
                    pos["qty"] = qty - partial_qty
                    pos["stop"] = entry
                    pos["partial_taken"] = 1
                    update_position_management(position_id, stop=entry, partial_taken=1)
                    notes.append(f"REALIZAÇÃO PARCIAL PAPER #{position_id} {asset}: 35% em +1R; stop protegido no preço de entrada.")
            put(checkpoint_key, candle_ts)

    put("minute_monitor_last_at", read_at.isoformat())
    put("minute_monitor_status", "OK" if not errors else "DEGRADADO")
    put("minute_monitor_errors", " | ".join(f"{a}: {e}" for a, e in errors.items())[:1500])
    return notes

def cycle():
    """Run independently per asset: one bad feed must not abort healthy assets."""
    frames_4h, errors_4h = market_snapshot(interval="4h", limit=250)
    frames_1d, errors_1d = market_snapshot(interval="1d", limit=600)
    frames_1w, errors_1w = {}, {}
    for asset, frame in frames_1d.items():
        try:
            frames_1w[asset] = resample_1w(frame)
        except Exception as exc:
            errors_1w[asset] = f"{type(exc).__name__}: {exc}"
    notes = [f"{a}: dados 4h indisponíveis ({e})." for a, e in errors_4h.items()]
    notes += [f"{a}: dados 1d indisponíveis ({e})." for a, e in errors_1d.items()]
    notes += [f"{a}: confirmação semanal indisponível ({e})." for a, e in errors_1w.items()]
    frames = frames_4h  # correlation and marks use the slowest operational decision feed
    marks = {a: float(f.iloc[-1].close) for a, f in frames_4h.items()}

    # Manage each position on its own decision horizon. Legacy DAY positions,
    # if any, are protected and managed on 4h; no new DAY entries are generated.
    for pos in list(open_positions()):
        symbol = pos["symbol"]
        pos_keys = set(pos.keys()) if hasattr(pos, "keys") else set()
        mode = str(pos["strategy_mode"] if "strategy_mode" in pos_keys else "SWING").upper()
        if mode == "DAY":
            mode = "SWING"
        frame = frames_1d.get(symbol) if mode == "POSITION" else frames_4h.get(symbol)
        if frame is None:
            notes.append(f"Posição #{pos['id']} {symbol}: gestão de stop/alvo aguardando feed {'1d' if mode == 'POSITION' else '4h'} validado.")
            continue
        # Process every newly closed candle in chronological order. A service restart
        # or delayed cycle must not skip an intrabar stop/target touch in an older bar.
        import pandas as pd
        checkpoint_value = pos["last_managed_candle_at"] if "last_managed_candle_at" in pos_keys else ""
        checkpoint = str(checkpoint_value or "")
        candle_times = pd.to_datetime(frame["time"], utc=True, errors="coerce")
        checkpoint_ts = pd.to_datetime(checkpoint, utc=True, errors="coerce")
        if pd.isna(checkpoint_ts) and "opened_at" in pos_keys:
            # For pre-2.10.2 rows, anchor to the last candle strictly before the open
            # timestamp. This includes the first full decision-horizon candle after entry.
            opened_ts = pd.to_datetime(pos["opened_at"], utc=True, errors="coerce")
            prior = candle_times[candle_times < opened_ts]
            checkpoint_ts = prior.max() if not prior.empty else pd.NaT
        if pd.notna(checkpoint_ts):
            pending = frame.loc[candle_times > checkpoint_ts].copy()
        else:
            # Compatibility for lightweight legacy/test records lacking timestamps.
            pending = frame.tail(1).copy()
        if pending.empty:
            continue
        position_closed = False
        for candle_index, candle in pending.iterrows():
            stop, target = float(pos["stop"]), float(pos["target"])
            low, high, opn = float(candle.low), float(candle.high), float(candle.open)
            candle_ts = pd.Timestamp(candle.time).tz_convert("UTC").isoformat()
            stop_hit, target_hit = low <= stop, high >= target
            if stop_hit or target_hit:
                if stop_hit:
                    execution, reason = min(stop, opn), "stop-loss tocado no candle fechado"
                else:
                    execution, reason = max(target, opn), "alvo final tocado no candle fechado"
                if close_position(int(pos["id"]), float(pos["qty"]), execution, "Saída PAPER: " + reason):
                    notes.append(f"FECHAMENTO PAPER #{pos['id']} {symbol} @ ${execution:.4f}: {reason}.")
                position_closed = True
                break
            entry, qty = float(pos["entry_price"]), float(pos["qty"])
            original_risk = max(0.0, (float(pos["target"]) - entry) / RR)
            checkpoint_saved = False
            if original_risk > 0 and high >= entry + original_risk and not int(pos["partial_taken"]):
                partial_qty = qty * 0.35
                if close_position(int(pos["id"]), partial_qty, max(entry + original_risk, opn),
                                  "Realização parcial PAPER de 35% em +1R"):
                    pos = dict(pos)
                    pos["qty"] = qty - partial_qty
                    pos["stop"] = entry
                    pos["partial_taken"] = 1
                    update_position_management(int(pos["id"]), stop=entry, partial_taken=1,
                                               last_managed_candle_at=candle_ts)
                    checkpoint_saved = True
                    notes.append(f"REALIZAÇÃO PARCIAL PAPER #{pos['id']} {symbol}: 35% em +1R; stop protegido no preço de entrada.")
            elif original_risk > 0 and high >= entry + 1.5 * original_risk:
                try:
                    atr = float(indicators(frame.loc[:candle_index])["atr"])
                    candidate = float(candle.close) - 1.8 * atr
                    if candidate > float(pos["stop"]):
                        pos = dict(pos)
                        pos["stop"] = candidate
                        update_position_management(int(pos["id"]), stop=candidate, last_managed_candle_at=candle_ts)
                        checkpoint_saved = True
                        notes.append(f"TRAILING STOP PAPER #{pos['id']} {symbol}: stop elevado para ${candidate:.4f}.")
                except Exception as exc:
                    logger.warning("Trailing stop indisponível para posição %s: %s", pos["id"], exc)
            # Persist checkpoint even when no stop/target/management event occurred.
            if not checkpoint_saved:
                update_position_management(int(pos["id"]), last_managed_candle_at=candle_ts)
        if position_closed:
            continue

    if paused():
        return notes + ["Bot pausado: posições existentes monitoradas; novas entradas bloqueadas."]

    # Macro context is collected once per cycle and remains a conservative veto.
    try:
        macro_data = collect_macro()
        from .store import record_macro_events
        try:
            record_macro_events(macro_data.get("items", []))
        except Exception as exc:
            logger.warning("Não foi possível persistir eventos macro: %s", exc)
        macro_multiplier = float(macro_data.get("risk_multiplier", 0.0))
        state_values = {
            "macro_last_checked_at": macro_data.get("checked_at", ""),
            "macro_risk_state": macro_data.get("risk_state", "INDEFINIDO"),
            "macro_risk_multiplier": macro_multiplier,
            "macro_sources_status": f"{macro_data.get('sources_ok', 0)}/{macro_data.get('sources_total', 5)}",
            "macro_status": macro_data.get("status", "INDEFINIDO"),
            "macro_last_error": " | ".join(macro_data.get("errors", []))[:1000],
        }
        for key, value in state_values.items():
            try:
                put(key, value)
            except Exception as exc:
                logger.warning("Não foi possível persistir estado %s: %s", key, exc)
        if macro_data.get("status") != "OK":
            notes.append("Inteligência macroeconômica/geopolítica parcialmente indisponível; sem inferir cenário neutro.")
        if macro_multiplier < 1.0:
            notes.append(f"CONTEXTO MACRO {macro_data.get('risk_state')}: risco planejado reduzido para {RISK * macro_multiplier:.1%} do patrimônio (fator {macro_multiplier:.2f}x).")
    except Exception as exc:
        macro_multiplier = 0.0
        logger.warning("Inteligência macro indisponível; novas entradas bloqueadas: %s", exc)
        try:
            put("macro_last_error", f"{type(exc).__name__}: {exc}")
        except Exception:
            logger.warning("Não foi possível persistir o erro macro no SQLite.")
        notes.append("Inteligência macro indisponível neste ciclo; novas entradas bloqueadas. Posições existentes continuam monitoradas.")

    # Evaluate only Swing (4h/1d) and Position (1d/1w); Day Trade is retired.
    evaluations = {}
    for asset in ASSETS:
        if asset not in frames_4h or asset not in frames_1d:
            continue
        try:
            candidates = []
            swing_result = evaluate(asset, frames_4h[asset], frames_1d[asset], frames_4h[asset], mode="SWING")
            swing_result["strategy_mode"] = "SWING"; swing_result["timeframe"] = "4h/1d"
            candidates.append(("SWING", swing_result))
            position_result = None
            if asset in frames_1w:
                position_result = evaluate(asset, frames_1d[asset], frames_1w[asset], frames_1d[asset], mode="POSITION")
                position_result["strategy_mode"] = "POSITION"; position_result["timeframe"] = "1d/1w"
                candidates.append(("POSITION", position_result))
            else:
                notes.append(f"{asset}: Position Trade indisponível; confirmação semanal incompleta. Swing Trade permanece avaliável.")
            mode, result = select_strategy_candidate(candidates)
            record_score_snapshot(swing_result, update_lifecycle=(mode == "SWING"))
            if position_result is not None:
                record_score_snapshot(position_result, update_lifecycle=(mode == "POSITION"))
            result["strategy_mode"] = mode
            result["timeframe"] = "4h/1d" if mode == "SWING" else "1d/1w"
            evaluations[asset] = result
        except Exception as exc:
            notes.append(f"{asset}: avaliação Swing/Position indisponível ({type(exc).__name__}: {exc}).")

    if len(evaluations) < len(ASSETS):
        notes.append(f"Ciclo parcial: {len(evaluations)}/{len(ASSETS)} ativos com avaliação Swing/Position validada.")
    if paused():
        return notes + ["Bot pausado: posições existentes monitoradas; novas entradas bloqueadas."]
    if macro_multiplier <= 0:
        return notes + ["Novas entradas bloqueadas: nenhuma cobertura macroeconômica/geopolítica válida nesta coleta."]

    # Keep last validated marks for short feed interruptions. Stale marks are never
    # used for sizing; this lets healthy assets continue while preserving portfolio equity.
    valuation_marks = dict(marks)
    now_ts = time.time()
    for asset, price in marks.items():
        stamp = datetime.now(timezone.utc).isoformat()
        for key, value in ((f"last_valid_price_{asset}", price), (f"last_valid_price_{asset}_at", stamp)):
            try:
                put(key, value)
            except Exception as exc:
                logger.warning("Não foi possível persistir referência de preço %s: %s", asset, exc)
    for asset in ASSETS:
        if asset in valuation_marks:
            continue
        try:
            previous_price = float(get(f"last_valid_price_{asset}"))
            previous_stamp = datetime.fromisoformat(str(get(f"last_valid_price_{asset}_at")).replace("Z", "+00:00"))
            age = now_ts - previous_stamp.timestamp()
            if previous_price > 0 and 0 <= age <= 3600:
                valuation_marks[asset] = previous_price
                notes.append(f"{asset}: avaliação patrimonial usando última cotação validada há {int(age)}s; sem entrada nova neste ativo.")
        except Exception:
            continue
    if set(valuation_marks) != set(ASSETS):
        return notes + ["Novas entradas bloqueadas: não há cotação atual ou referência validada recente para calcular o patrimônio com segurança."]

    b = balances()
    eq = b["USD"] + sum(b[asset] * valuation_marks[asset] for asset in ASSETS)
    try:
        news_alerts = severe_news_alerts()
    except Exception as exc:
        news_alerts = {a: [] for a in ASSETS}
        logger.warning("Contexto interno de notícias indisponível: %s", exc)
    # Wallet holdings are tradable, but quantities reserved by open positions are protected.
    for asset in ASSETS:
        daily_frame = frames_1d.get(asset)
        result = evaluations.get(asset)
        if daily_frame is None or result is None or asset not in marks:
            continue
        try:
            daily_ind = indicators(daily_frame)
            daily_bearish = daily_ind["ema9"] < daily_ind["ema21"] and daily_ind["close"] < daily_ind["sma20"]
            if daily_bearish and int(result.get("score", 100)) < 35:
                wallet = balances()
                open_qty = sum(float(pos["qty"]) for pos in open_positions() if pos["symbol"] == asset)
                free_qty = max(0.0, wallet[asset] - open_qty)
                if free_qty > 1e-10 and sell_wallet_inventory(asset, free_qty, marks[asset],
                    "Venda discricionária PAPER: tendência diária baixista e score inferior a 35"):
                    notes.append(f"VENDA CARTEIRA PAPER: {free_qty:.6f} {asset} por deterioração da tendência diária.")
        except Exception as exc:
            notes.append(f"{asset}: avaliação de venda da carteira indisponível ({type(exc).__name__}: {exc}).")

    active = list(open_positions())
    active_symbols = {p["symbol"] for p in active}
    if len(active) >= MAX_POS:
        return notes + ["Limite de posições simultâneas atingido."]

    for asset in ASSETS:
        if asset in active_symbols or len(active) >= MAX_POS:
            continue
        result = evaluations.get(asset)
        if result is None:
            continue
        if result["score"] >= 55:
            notes.append(f"{asset}: regime {result['regime']} | estratégia {result['strategy']} | score {result['score']}/100. " + "; ".join(result["reasons"]) + ".")
        if news_alerts.get(asset) or not result["eligible"] or result["score"] < MIN_SCORE:
            continue
        sig = result["fast"]
        mode = result.get("strategy_mode", "SWING")
        px, atr = sig["close"], sig["atr"]
        stop_multiple = 2.8
        stop = px - stop_multiple * atr
        if not _positive(stop) or stop >= px:
            continue
        risk_per_unit = (px - stop) + (px + stop) * FEE
        if not _positive(risk_per_unit):
            continue
        target = (px * (1 + FEE) + RR * risk_per_unit) / (1 - FEE)
        active_symbols = {p["symbol"] for p in active}
        if active_symbols - set(frames):
            notes.append(f"{asset}: entrada bloqueada; correlação não pode ser calculada porque falta candle validado de posição aberta ({', '.join(sorted(active_symbols - set(frames)))}).")
            continue
        correlation_multiplier, correlation_values = correlation_risk(asset, frames, active_symbols)
        risk_cash = eq * RISK * correlation_multiplier * macro_multiplier
        aggregate_used = _aggregate_stop_risk(active)
        aggregate_budget = max(0.0, eq * MAX_AGGREGATE_RISK - aggregate_used)
        risk_cash = min(risk_cash, aggregate_budget)
        if risk_cash <= 0:
            notes.append(f"{asset}: entrada bloqueada pelo teto agregado de risco de {MAX_AGGREGATE_RISK:.1%}; risco já comprometido US$ {aggregate_used:.2f}.")
            continue
        qty_risk = risk_cash / risk_per_unit
        qty_cash = max(0.0, b["USD"] / ((1 + FEE) * px))
        qty_allocation = max(0.0, (eq * MAX_ALLOCATION) / ((1 + FEE) * px))
        qty = min(qty_risk, qty_cash, qty_allocation)
        if not _positive(qty) or qty * px < 10:
            continue
        try:
            quality = execution_quality(asset, qty * px)
        except Exception as exc:
            notes.append(f"{asset}: entrada PAPER bloqueada por qualidade de execução não validada (spread/profundidade/divergência): {type(exc).__name__}: {exc}.")
            continue
        # Simulated buy uses a conservative top-of-book adjusted price, never candle mid.
        px = float(quality["paper_buy_price"])
        stop = px - stop_multiple * atr
        risk_per_unit = (px - stop) + (px + stop) * FEE
        target = (px * (1 + FEE) + RR * risk_per_unit) / (1 - FEE)
        if not _positive(risk_per_unit):
            continue
        qty_risk = risk_cash / risk_per_unit
        qty_cash = max(0.0, b["USD"] / ((1 + FEE) * px))
        qty_allocation = max(0.0, (eq * MAX_ALLOCATION) / ((1 + FEE) * px))
        qty = min(qty, qty_risk, qty_cash, qty_allocation)
        if not _positive(qty) or qty * px < 10:
            continue
        rationale = (f"PAPER híbrido {mode}: {result['strategy']} | horizonte {result.get('timeframe')} | regime {result['regime']} | score {result['score']}/100. "
                     f"Motivos: {'; '.join(result['reasons'])}. Risco-base {RISK:.1%}; ajuste macro {macro_multiplier:.2f}x; "
                     f"ajuste por correlação {correlation_multiplier:.2f}x (pares: {correlation_values}); spread {quality['spread_bps']:.1f} bps; slippage estimado {quality['estimated_slippage_bps']:.1f} bps; profundidade topo US$ {quality['top_level_depth_usd']:.2f}; stop ${stop:.6f}; alvo ${target:.6f}; RR mínimo {RR:.2f}:1.")
        pid = open_position(asset, qty, px, stop, target, rationale,
                            strategy_mode=mode, timeframe=result.get("timeframe", "4h"),
                            equity_value=eq, risk_per_unit=risk_per_unit,
                            decision_candle_at=result.get("candle_time"))
        if pid:
            notes.append(f"COMPRA PAPER #{pid}: {qty:.6f} {asset} @ ${px:.4f}; {mode}; score {result['score']}/100; {result['strategy']}; alocação máxima {MAX_ALLOCATION:.0%}; risco ajustado por correlação {correlation_multiplier:.2f}x; stop ${stop:.4f}; alvo ${target:.4f}.")
            b = balances(); active = list(open_positions()); active_symbols = {p["symbol"] for p in active}
        else:
            notes.append(f"{asset}: sinal aprovado, mas execução PAPER não realizada por caixa insuficiente.")
    return notes or ["Nenhuma operação: score adaptativo abaixo de 75, confirmação diária/semanal, risco, caixa ou limites não atendidos."]
