"""PAPER execution engine. No exchange order endpoints are used here."""
import logging
from .config import RISK, MAX_POS, RR
from .store import balances, equity, open_position, close_position, open_positions, paused, FEE
from .analysis import indicators
from .market import market_snapshot, ASSETS
from .news import severe_news_alerts

logger = logging.getLogger(__name__)


def _finite_positive(value):
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


def cycle():
    frames, data_errors = market_snapshot(interval="15m", limit=250)
    notes = [f"{asset}: dados indisponíveis ({error})." for asset, error in data_errors.items()]
    marks = {asset: float(frame.iloc[-1].close) for asset, frame in frames.items()}

    # Monitoramento por máxima/mínima do último candle FECHADO. Se stop e alvo
    # ocorrerem no mesmo candle, adota-se o stop primeiro (premissa conservadora).
    for position in list(open_positions()):
        symbol = position["symbol"]
        frame = frames.get(symbol)
        if frame is None:
            continue
        candle = frame.iloc[-1]
        stop, target = float(position["stop"]), float(position["target"])
        low, high, opn = float(candle.low), float(candle.high), float(candle.open)
        stop_hit, target_hit = low <= stop, high >= target
        if stop_hit or target_hit:
            if stop_hit:
                execution = min(stop, opn)  # considera gap adverso na abertura
                reason = "stop-loss tocado no candle fechado"
            else:
                execution = max(target, opn)
                reason = "alvo tocado no candle fechado"
            qty = float(position["qty"])
            if close_position(int(position["id"]), qty, execution, "Saída PAPER: " + reason):
                notes.append(
                    f"FECHAMENTO PAPER #{position['id']} {symbol} {qty:.6f} @ ${execution:.4f}: {reason}."
                )

    # Não abre posições com valuation incompleto: todos os ativos da carteira
    # precisam ter cotação recente. O monitoramento individual acima continua.
    if set(marks) != set(ASSETS):
        return notes + ["Novas entradas bloqueadas: cotação recente indisponível para parte da carteira."]

    b = balances()
    eq = equity(marks)
    try:
        news_alerts = severe_news_alerts()
    except Exception as exc:
        news_alerts = {asset: [] for asset in ASSETS}
        logger.warning("Análise interna de notícias indisponível: %s", exc)

    if paused():
        return notes + ["Bot pausado: posições existentes monitoradas; novas entradas bloqueadas."]

    active_positions = list(open_positions())
    active_symbols = {position["symbol"] for position in active_positions}
    if len(active_positions) >= MAX_POS:
        return notes + ["Limite de posições simultâneas atingido."]

    for asset in ASSETS:
        if asset in active_symbols or len(active_positions) >= MAX_POS:
            continue
        try:
            signal = indicators(frames[asset])
        except Exception as exc:
            notes.append(f"{asset}: análise indisponível ({type(exc).__name__}: {exc}).")
            continue

        if news_alerts.get(asset):
            logger.warning("Nova entrada em %s bloqueada por alerta RSS: %s", asset, " | ".join(news_alerts[asset][:3]))
            continue

        px, atr = signal["close"], signal["atr"]
        if not (
            signal["ema9"] > signal["ema21"] and px > signal["sma20"]
            and signal["macd"] > signal["signal"] and 48 <= signal["rsi"] <= 68
            and signal["vol_ratio"] >= 1.1 and atr > 0
        ):
            continue

        stop = px - 1.8 * atr
        if not _finite_positive(stop) or stop >= px:
            continue
        # Inclui taxa simulada de compra e venda no dimensionamento de risco.
        risk_per_unit = (px - stop) + (px + stop) * FEE
        if not _finite_positive(risk_per_unit):
            continue
        target = (px * (1 + FEE) + RR * risk_per_unit) / (1 - FEE)
        risk_cash = eq * RISK
        qty_by_risk = risk_cash / risk_per_unit
        cash_room = max(0.0, b["USD"] / (1 + FEE))
        qty = min(qty_by_risk, cash_room / px)
        if not _finite_positive(qty) or qty * px < 10:
            continue

        rationale = (
            f"Entrada PAPER por tendência/momentum: EMA9>EMA21, preço>SMA20, MACD>linha de sinal, "
            f"RSI {signal['rsi']:.1f}, volume {signal['vol_ratio']:.2f}x. Risco planejado de até "
            f"{RISK:.1%} do patrimônio até o stop, incluindo taxas estimadas; stop ${stop:.6f}, "
            f"alvo ${target:.6f}, RR mínimo {RR:.2f}:1. Notícias RSS usadas somente como contexto interno."
        )
        position_id = open_position(asset, qty, px, stop, target, rationale)
        if position_id:
            notes.append(f"COMPRA PAPER #{position_id}: {qty:.6f} {asset} @ ${px:.4f}; stop ${stop:.4f}; alvo ${target:.4f}.")
            b = balances()
            active_positions = list(open_positions())
            active_symbols = {pos["symbol"] for pos in active_positions}
        else:
            notes.append(f"{asset}: sinal identificado, mas compra PAPER não executada (caixa insuficiente).")

    return notes or ["Nenhuma operação: filtros técnicos, risco por trade, caixa ou limite de posições não atendidos."]
