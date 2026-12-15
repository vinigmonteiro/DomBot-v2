from .config import RISK, MAX_POS, RR
from .store import balances, equity, open_position, close_position, open_positions, paused
from .analysis import inspect
from .market import prices
from .news import severe_news_alerts
import logging

logger = logging.getLogger(__name__)

ASSETS = ("SOL", "HYPE", "BTC")


def cycle():
    p = prices()
    notes = []
    b = balances()
    eq = equity(p)
    try:
        news_alerts = severe_news_alerts()
    except Exception as exc:
        news_alerts = {asset: [] for asset in ASSETS}
        logger.warning("Análise interna de notícias indisponível: %s", exc)

    # Gerencia exclusivamente posições abertas pelo bot. A carteira-base não
    # possui registros em positions e, portanto, nunca recebe stop automático.
    for position in list(open_positions()):
        px = p[position["symbol"]]
        stop = float(position["stop"])
        target = float(position["target"])
        if px <= stop or px >= target:
            reason = "stop-loss atingido" if px <= stop else "alvo atingido"
            qty = float(position["qty"])
            if close_position(int(position["id"]), qty, px, "Saída automática: " + reason):
                notes.append(
                    f"FECHAMENTO PAPER #{position['id']} {position['symbol']} "
                    f"{qty:.6f} @ ${px:.4f}: {reason}."
                )

    # Recalcula saldos/exposição após eventuais fechamentos automáticos.
    b = balances()
    eq = equity(p)
    if paused():
        return notes + ["Bot pausado: posições existentes monitoradas; novas entradas bloqueadas."]

    active_positions = list(open_positions())
    active_symbols = {position["symbol"] for position in active_positions}
    if len(active_positions) >= MAX_POS:
        return notes + ["Limite de posições simultâneas atingido."]

    # A carteira-base compõe o patrimônio, mas não recebe stops automáticos.
    for asset in ASSETS:
        if asset in active_symbols or len(active_positions) >= MAX_POS:
            continue
        try:
            signal = inspect(asset)
        except Exception as exc:
            notes.append(f"{asset}: análise indisponível ({type(exc).__name__}: {exc}).")
            continue

        if news_alerts.get(asset):
            logger.warning("Nova entrada em %s bloqueada por alerta de risco em manchete RSS: %s", asset, " | ".join(news_alerts[asset][:3]))
            continue

        px = signal["close"]
        atr = signal["atr"]
        if not (
            signal["ema9"] > signal["ema21"]
            and px > signal["sma20"]
            and signal["macd"] > signal["signal"]
            and 48 <= signal["rsi"] <= 68
            and signal["vol_ratio"] >= 1.1
            and atr > 0
        ):
            continue

        stop = px - 1.8 * atr
        if stop <= 0 or stop >= px:
            continue
        # Inclui taxas simuladas de entrada e saída tanto no risco quanto no alvo,
        # para que o RR líquido estimado não fique abaixo do mínimo configurado.
        fee_rate = 0.001
        risk_per_unit = (px - stop) + (px + stop) * fee_rate
        target = (px * (1 + fee_rate) + RR * risk_per_unit) / (1 - fee_rate)
        risk_cash = eq * RISK
        qty_by_risk = risk_cash / risk_per_unit

        # Sem tetos fixos de concentração por ativo ou exposição total.
        # A autonomia continua limitada pelo risco monetário até o stop,
        # pelo caixa USD disponível (spot, sem empréstimo) e por MAX_POS.
        cash_room = max(0.0, b["USD"] / (1 + fee_rate))
        qty = min(qty_by_risk, cash_room / px)
        if qty * px < 10:
            continue

        rationale = (
            f"Entrada PAPER por tendência/momentum: EMA9>EMA21, preço>SMA20, "
            f"MACD>linha de sinal, RSI {signal['rsi']:.1f}, volume "
            f"{signal['vol_ratio']:.2f}x. Risco planejado máximo de {RISK:.1%} "
            f"do patrimônio até o stop (incluindo taxas estimadas); "
            f"stop ${stop:.6f}, alvo ${target:.6f}, RR mínimo {RR:.2f}:1. "
            "Notícias RSS avaliadas internamente como contexto de risco; manchetes severas relevantes podem bloquear novas entradas. Sem venda automática da carteira-base."
        )
        position_id = open_position(asset, qty, px, stop, target, rationale)
        if position_id:
            notes.append(
                f"COMPRA PAPER #{position_id}: {qty:.6f} {asset} @ ${px:.4f}; "
                f"stop ${stop:.4f}; alvo ${target:.4f}. Racional: {rationale}"
            )
            b = balances()
            active_positions = list(open_positions())
            active_symbols = {position["symbol"] for position in active_positions}
        else:
            notes.append(f"{asset}: sinal identificado, mas compra PAPER não executada (caixa insuficiente).")

    return notes or ["Nenhuma operação: filtros técnicos, risco por trade, caixa disponível ou limite de posições não atendidos."]
