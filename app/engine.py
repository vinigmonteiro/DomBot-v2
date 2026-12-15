from .config import RISK,ASSET_CAP,TOTAL_CAP,MAX_POS,RR
from .store import balances,equity,trade,open_trades,paused
from .analysis import inspect
from .market import prices

ASSETS=("SOL","HYPE","BTC")

def cycle():
    if paused(): return ["Bot pausado: sem novas entradas."]
    p=prices(); eq=equity(p); b=balances(); notes=[]
    # Manage open simulated positions first.
    for t in open_trades():
        px=p[t["symbol"]]
        if px<=t["stop"] or px>=t["target"]:
            qty=min(float(t["qty"]),balances()[t["symbol"]])
            side_reason="stop atingido" if px<=t["stop"] else "alvo atingido"
            if qty and trade(t["symbol"],"SELL",qty,px,None,None,"Saída automática: "+side_reason):
                notes.append(f"FECHAMENTO {t['symbol']} @ ${px:.4f}: {side_reason}.")
    active={t["symbol"] for t in open_trades()}
    for a in ASSETS:
        if a in active or len(active)>=MAX_POS: continue
        s=inspect(a); px=s["close"]; atr=s["atr"]
        if not (s["ema9"]>s["ema21"] and px>s["sma20"] and s["macd"]>s["signal"]
                and 48<=s["rsi"]<=68 and s["vol_ratio"]>=1.1 and atr>0): continue
        stop=px-1.8*atr; target=px+RR*(px-stop)
        risk_cash=eq*RISK; qty=risk_cash/(px-stop)
        asset_value=b[a]*px
        qty=min(qty,max(0,eq*ASSET_CAP-asset_value)/px,b["USD"]/(px*1.001))
        current_invested=sum(b[x]*p[x] for x in ASSETS)
        qty=min(qty,max(0,(eq*TOTAL_CAP-current_invested)/px))
        if qty*px<10: continue
        why=(f"Compra por tendência e momentum: EMA9>EMA21, preço>SMA20, MACD positivo, "
             f"RSI {s['rsi']:.1f}, volume {s['vol_ratio']:.2f}x. Stop ATR em ${stop:.4f}, "
             f"alvo ${target:.4f}, risco planejado até 10% do patrimônio.")
        if trade(a,"BUY",qty,px,stop,target,why):
            notes.append(f"COMPRA PAPER {qty:.5f} {a} @ ${px:.4f}. Racional: {why}")
            b=balances(); active.add(a)
    return notes or ["Nenhuma operação: filtros técnicos ou limites de risco não atendidos."]
