"""Adaptive PAPER-only execution engine. No exchange order endpoints are used."""
import logging
import time
from datetime import datetime, timezone
from .config import RISK, MAX_POS, RR, MAX_ALLOCATION, MAX_AGGREGATE_RISK
from .store import (balances, equity, open_position, close_position, open_positions,
                    paused, FEE, update_position_management, record_score_snapshot, put, get, sell_wallet_inventory)
from .market import market_snapshot, ASSETS, execution_quality
from .news import severe_news_alerts
from .macro import collect as collect_macro
from .strategy import evaluate, resample_4h, correlation_risk, select_strategy_candidate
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
    """Close Day Trades at/after 23:45 Brasilia, or immediately after a missed day boundary."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Sao_Paulo")
    current = now or datetime.now(tz)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc).astimezone(tz)
    else:
        current = current.astimezone(tz)
    opened = datetime.fromisoformat(str(opened_at).replace("Z", "+00:00"))
    if opened.tzinfo is None:
        opened = opened.replace(tzinfo=timezone.utc)
    opened = opened.astimezone(tz)
    return current.date() > opened.date() or (current.date() == opened.date() and current.hour * 60 + current.minute >= 23 * 60 + 45)


def cycle():
    """Run independently per asset: one bad feed must not abort healthy assets."""
    frames, errors = market_snapshot(interval="15m", limit=250)
    frames_1h, errors_1h = market_snapshot(interval="1h", limit=250)
    frames_4h, errors_4h = {}, {}
    for asset, frame in frames_1h.items():
        try:
            frames_4h[asset] = resample_4h(frame)
        except Exception as exc:
            errors_4h[asset] = f"{type(exc).__name__}: {exc}"
    notes = [f"{a}: dados 15m indisponíveis ({e})." for a, e in errors.items()]
    notes += [f"{a}: dados 1h indisponíveis ({e})." for a, e in errors_1h.items()]
    notes += [f"{a}: confirmação 4h indisponível ({e})." for a, e in errors_4h.items()]
    marks = {a: float(f.iloc[-1].close) for a, f in frames.items()}

    # Manage positions on their own horizon: 15m for day trades, 4h for swing.
    for pos in list(open_positions()):
        symbol = pos["symbol"]
        pos_keys = set(pos.keys()) if hasattr(pos, "keys") else set()
        mode = str(pos["strategy_mode"] if "strategy_mode" in pos_keys else "DAY").upper()
        opened_at = pos["opened_at"] if "opened_at" in pos_keys else None
        frame = frames.get(symbol) if mode == "DAY" else frames_4h.get(symbol)
        # Day trades are closed at the first observed new Brasília calendar day.
        if mode == "DAY" and opened_at:
            try:
                if _day_trade_close_due(opened_at):
                    if frame is None:
                        notes.append(f"Posição Day Trade #{pos['id']} {symbol}: virada do dia detectada, mas sem candle validado para precificar o encerramento; posição mantida em segurança e novas entradas do ativo bloqueadas.")
                        continue
                    px_exit = float(frame.iloc[-1].close)
                    if close_position(int(pos["id"]), float(pos["qty"]), px_exit, "Encerramento obrigatório Day Trade na virada do dia"):
                        notes.append(f"DAY TRADE #{pos['id']} {symbol}: encerrado na virada do dia.")
                    continue
            except Exception as exc:
                notes.append(f"Posição Day Trade #{pos['id']}: validação de virada indisponível ({exc}); sem nova entrada até revisão.")
                continue
        if frame is None:
            notes.append(f"Posição #{pos['id']} {symbol}: gestão de stop/alvo aguardando feed {'15m' if mode == 'DAY' else '4h'} validado.")
            continue
        candle = frame.iloc[-1]
        stop, target = float(pos["stop"]), float(pos["target"])
        low, high, opn = float(candle.low), float(candle.high), float(candle.open)
        stop_hit, target_hit = low <= stop, high >= target
        if stop_hit or target_hit:
            if stop_hit:
                execution, reason = min(stop, opn), "stop-loss tocado no candle fechado"
            else:
                execution, reason = max(target, opn), "alvo final tocado no candle fechado"
            if close_position(int(pos["id"]), float(pos["qty"]), execution, "Saída PAPER: " + reason):
                notes.append(f"FECHAMENTO PAPER #{pos['id']} {symbol} @ ${execution:.4f}: {reason}.")
            continue
        entry, qty = float(pos["entry_price"]), float(pos["qty"])
        initial_risk = max(0.0, entry - float(pos["stop"]))
        original_risk = max(initial_risk, (float(pos["target"]) - entry) / RR)
        if original_risk > 0 and high >= entry + original_risk and not int(pos["partial_taken"]):
            partial_qty = qty * 0.35
            if close_position(int(pos["id"]), partial_qty, max(entry + original_risk, opn),
                              "Realização parcial PAPER de 35% em +1R"):
                update_position_management(int(pos["id"]), stop=entry, partial_taken=1)
                notes.append(f"REALIZAÇÃO PARCIAL PAPER #{pos['id']} {symbol}: 35% em +1R; stop protegido no preço de entrada.")
        elif original_risk > 0 and high >= entry + 1.5 * original_risk:
            try:
                atr = float(indicators(frame)["atr"])
                candidate = float(candle.close) - 1.8 * atr
                if candidate > float(pos["stop"]):
                    update_position_management(int(pos["id"]), stop=candidate)
                    notes.append(f"TRAILING STOP PAPER #{pos['id']} {symbol}: stop elevado para ${candidate:.4f}.")
            except Exception as exc:
                logger.warning("Trailing stop indisponível para posição %s: %s", pos["id"], exc)

    if paused():
        return notes + ["Bot pausado: posições existentes monitoradas; novas entradas bloqueadas."]

    frames_1d, errors_1d = market_snapshot(interval="1d", limit=250)
    notes += [f"{a}: confirmação diária indisponível ({e})." for a, e in errors_1d.items()]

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

    # Evaluate each asset independently. A failed SOL timeframe cannot suppress HYPE/BTC snapshots.
    evaluations = {}
    for asset in ASSETS:
        if asset not in frames or asset not in frames_1h or asset not in frames_4h:
            continue
        try:
            day_result = evaluate(asset, frames[asset], frames_1h[asset], frames_4h[asset], mode="DAY")
            day_result["strategy_mode"] = "DAY"; day_result["timeframe"] = "15m/1h/4h"
            candidates = [("DAY", day_result)]
            swing_result = None
            if asset in frames_1d:
                # Swing: 4h is the decision timeframe, 1d confirms the trend.
                swing_result = evaluate(asset, frames_4h[asset], frames_1d[asset], frames_4h[asset], mode="SWING")
                swing_result["strategy_mode"] = "SWING"; swing_result["timeframe"] = "4h/1d"
                candidates.append(("SWING", swing_result))
            else:
                notes.append(f"{asset}: Swing Trade indisponível neste ciclo; Day Trade continua avaliável sem confirmação diária.")
            # A valid setup always outranks a higher-scoring but blocked setup.
            mode, result = select_strategy_candidate(candidates)
            # Persist all available horizons independently; only the selected setup
            # drives the single per-symbol opportunity lifecycle.
            record_score_snapshot(day_result, update_lifecycle=(mode == "DAY"))
            if swing_result is not None:
                record_score_snapshot(swing_result, update_lifecycle=(mode == "SWING"))
            result["strategy_mode"] = mode
            result["timeframe"] = "15m/1h/4h" if mode == "DAY" else "4h/1d"
            evaluations[asset] = result
        except Exception as exc:
            notes.append(f"{asset}: avaliação híbrida indisponível ({type(exc).__name__}: {exc}).")

    if len(evaluations) < len(ASSETS):
        notes.append(f"Ciclo parcial: {len(evaluations)}/{len(ASSETS)} ativos com análise híbrida 15m/1h/4h + 4h/1d validada.")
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
        stop_multiple = 2.0 if mode == "DAY" else 2.8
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
                            equity_value=eq, risk_per_unit=risk_per_unit)
        if pid:
            notes.append(f"COMPRA PAPER #{pid}: {qty:.6f} {asset} @ ${px:.4f}; {mode}; score {result['score']}/100; {result['strategy']}; alocação máxima {MAX_ALLOCATION:.0%}; risco ajustado por correlação {correlation_multiplier:.2f}x; stop ${stop:.4f}; alvo ${target:.4f}.")
            b = balances(); active = list(open_positions()); active_symbols = {p["symbol"] for p in active}
        else:
            notes.append(f"{asset}: sinal aprovado, mas execução PAPER não realizada por caixa insuficiente.")
    return notes or ["Nenhuma operação: score adaptativo abaixo de 75, confirmação 1h, risco, caixa ou limites não atendidos."]
