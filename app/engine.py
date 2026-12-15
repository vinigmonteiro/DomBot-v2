from .config import RISK, ASSET_CAP, TOTAL_CAP, MAX_POS, RR
from .store import balances, equity, open_position, close_position, open_positions, paused
from .analysis import inspect
from .market import prices

ASSETS = ("SOL", "HYPE", "BTC")


def cycle():
    p = prices()
    notes = []
    b = balances()
    eq = equity(p)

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

    # Exposição inclui a carteira-base e as posições do bot. Não liquida a base:
    # apenas impede novas compras que ultrapassem os limites definidos.
    for asset in ASSETS:
        if asset in active_symbols or len(active_positions) >= MAX_POS:
            continue
        try:
            signal = inspect(asset)
        except Exception as exc:
            notes.append(f"{asset}: análise indisponível ({type(exc).__name__}: {exc}).")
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

        current_asset_value = b[asset] * p[asset]
        current_total_exposure = sum(b[a] * p[a] for a in ASSETS)
        # A compra reduz o patrimônio pelo custo da taxa; calcula a folga já
        # considerando o denominador pós-compra para não exceder os tetos por arredondamento.
        room_asset = max(0.0, (eq * ASSET_CAP - current_asset_value) / (1 + ASSET_CAP * fee_rate))
        room_total = max(0.0, (eq * TOTAL_CAP - current_total_exposure) / (1 + TOTAL_CAP * fee_rate))
        cash_room = max(0.0, b["USD"] / (1 + fee_rate))
        qty = min(qty_by_risk, room_asset / px, room_total / px, cash_room / px)
        if qty * px < 10:
            continue

        rationale = (
            f"Entrada PAPER por tendência/momentum: EMA9>EMA21, preço>SMA20, "
            f"MACD>linha de sinal, RSI {signal['rsi']:.1f}, volume "
            f"{signal['vol_ratio']:.2f}x. Risco planejado máximo de {RISK:.1%} "
            f"do patrimônio até o stop (incluindo taxas estimadas); "
            f"stop ${stop:.6f}, alvo ${target:.6f}, RR mínimo {RR:.2f}:1. "
            "Limites de exposição calculados sobre a carteira total, sem vender a carteira-base."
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

    return notes or ["Nenhuma operação: filtros técnicos ou limites de risco não atendidos."]
