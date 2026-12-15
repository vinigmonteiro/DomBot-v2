"""Adaptive PAPER-only execution engine. No exchange order endpoints are used."""
import logging
from .config import RISK, MAX_POS, RR
from .store import (balances, equity, open_position, close_position, open_positions,
                    paused, FEE, update_position_management, record_score_snapshot, put)
from .market import market_snapshot, ASSETS
from .news import severe_news_alerts
from .macro import collect as collect_macro
from .strategy import evaluate, resample_4h, correlation_risk
from .analysis import indicators

logger = logging.getLogger(__name__)
MIN_SCORE = 75


def _positive(value):
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def cycle():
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

    # Closed-candle stop/target handling, conservatively assuming stop first.
    for pos in list(open_positions()):
        symbol = pos["symbol"]
        frame = frames.get(symbol)
        if frame is None:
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

        # Flexible winner management: realize 35% at +1R, then protect at least breakeven.
        entry, qty = float(pos["entry_price"]), float(pos["qty"])
        initial_risk = max(0.0, entry - float(pos["stop"]))
        # Reconstruct original risk from the initial target and configured RR.
        original_risk = max(initial_risk, (float(pos["target"]) - entry) / RR)
        if original_risk > 0 and high >= entry + original_risk and not int(pos["partial_taken"]):
            partial_qty = qty * 0.35
            if close_position(int(pos["id"]), partial_qty, max(entry + original_risk, opn),
                              "Realização parcial PAPER de 35% em +1R"):
                update_position_management(int(pos["id"]), stop=entry, partial_taken=1)
                notes.append(f"REALIZAÇÃO PARCIAL PAPER #{pos['id']} {symbol}: 35% em +1R; stop protegido no preço de entrada.")
        elif original_risk > 0 and high >= entry + 1.5 * original_risk:
            # ATR trailing only tightens; never widens the existing stop.
            try:
                atr = float(indicators(frames[symbol])["atr"])
                candidate = float(candle.close) - 1.8 * atr
                if candidate > float(pos["stop"]):
                    update_position_management(int(pos["id"]), stop=candidate)
                    notes.append(f"TRAILING STOP PAPER #{pos['id']} {symbol}: stop elevado para ${candidate:.4f}.")
            except Exception as exc:
                logger.warning("Trailing stop indisponível para posição %s: %s", pos["id"], exc)

    if set(marks) != set(ASSETS):
        return notes + ["Novas entradas bloqueadas: cotação recente indisponível para parte da carteira."]
    if set(frames_1h) != set(ASSETS) or set(frames_4h) != set(ASSETS):
        return notes + ["Novas entradas bloqueadas: confirmação de timeframes 1h/4h incompleta."]
    b, eq = balances(), equity(marks)
    try:
        news_alerts = severe_news_alerts()
    except Exception as exc:
        news_alerts = {a: [] for a in ASSETS}
        logger.warning("Contexto interno de notícias indisponível: %s", exc)
    try:
        macro = collect_macro()
        from .store import record_macro_events
        record_macro_events(macro.get("items", []))
        macro_multiplier = float(macro.get("risk_multiplier", 1.0))
        put("macro_last_checked_at", macro.get("checked_at", ""))
        put("macro_risk_state", macro.get("risk_state", "INDEFINIDO"))
        put("macro_risk_multiplier", macro_multiplier)
        put("macro_sources_status", f"{macro.get('sources_ok', 0)}/{macro.get('sources_total', 5)}")
        put("macro_status", macro.get("status", "INDEFINIDO"))
        if macro.get("status") != "OK":
            notes.append("Inteligência macroeconômica/geopolítica parcialmente indisponível; sem inferir cenário neutro.")
        if macro_multiplier < 1.0:
            notes.append(f"CONTEXTO MACRO {macro.get('risk_state')}: risco planejado reduzido para {RISK * macro_multiplier:.1%} do patrimônio (fator {macro_multiplier:.2f}x).")
    except Exception as exc:
        macro_multiplier = 0.0
        logger.warning("Inteligência macro indisponível; novas entradas bloqueadas por segurança: %s", exc)
        notes.append("Inteligência macro indisponível neste ciclo; novas entradas bloqueadas por segurança. Posições existentes continuam monitoradas.")
    # Score history is collected on every valid cycle, even while paused or fully invested.
    evaluations = {}
    for asset in ASSETS:
        try:
            result = evaluate(asset, frames[asset], frames_1h[asset], frames_4h[asset])
            record_score_snapshot(result)
            evaluations[asset] = result
        except Exception as exc:
            notes.append(f"{asset}: avaliação adaptativa indisponível ({type(exc).__name__}: {exc}).")

    if paused():
        return notes + ["Bot pausado: posições existentes monitoradas; novas entradas bloqueadas."]
    if macro_multiplier <= 0:
        return notes + ["Novas entradas bloqueadas: nenhuma fonte macroeconômica/geopolítica respondeu nesta coleta. Posições existentes continuam monitoradas."]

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
        score_line = f"{asset}: regime {result['regime']} | estratégia {result['strategy']} | score {result['score']}/100."
        if result["score"] >= 55:
            notes.append(score_line + " " + "; ".join(result["reasons"]) + ".")
        if news_alerts.get(asset):
            logger.warning("Entrada %s bloqueada por alerta interno: %s", asset, " | ".join(news_alerts[asset][:3]))
            continue
        if not result["eligible"] or result["score"] < MIN_SCORE:
            continue
        sig = result["fast"]
        px, atr = sig["close"], sig["atr"]
        stop = px - 2.0 * atr
        if not _positive(stop) or stop >= px:
            continue
        risk_per_unit = (px - stop) + (px + stop) * FEE
        if not _positive(risk_per_unit):
            continue
        target = (px * (1 + FEE) + RR * risk_per_unit) / (1 - FEE)
        active_symbols = {p["symbol"] for p in active}
        correlation_multiplier, correlation_values = correlation_risk(asset, frames, active_symbols)
        risk_cash = eq * RISK * correlation_multiplier * macro_multiplier
        qty_risk = risk_cash / risk_per_unit
        qty_cash = max(0.0, b["USD"] / ((1 + FEE) * px))
        qty = min(qty_risk, qty_cash)
        if not _positive(qty) or qty * px < 10:
            continue
        rationale = (f"PAPER adaptativo: {result['strategy']} | regime {result['regime']} | score "
                     f"{result['score']}/100 | 15m confirmado por 1h/4h. Motivos: {'; '.join(result['reasons'])}. "
                     f"Risco-base {RISK:.1%} do patrimônio; ajuste macro {macro_multiplier:.2f}x; ajuste por correlação {correlation_multiplier:.2f}x "
                     f"(pares: {correlation_values}); stop ${stop:.6f}; alvo ${target:.6f}; RR mínimo {RR:.2f}:1.")
        pid = open_position(asset, qty, px, stop, target, rationale)
        if pid:
            notes.append(f"COMPRA PAPER #{pid}: {qty:.6f} {asset} @ ${px:.4f}; score {result['score']}/100; {result['strategy']}; risco ajustado por correlação {correlation_multiplier:.2f}x; stop ${stop:.4f}; alvo ${target:.4f}.")
            b = balances(); active = list(open_positions()); active_symbols = {p["symbol"] for p in active}
        else:
            notes.append(f"{asset}: sinal aprovado, mas execução PAPER não realizada por caixa insuficiente.")
    return notes or ["Nenhuma operação: score adaptativo abaixo de 75, confirmação 1h, risco, caixa ou limites não atendidos."]
