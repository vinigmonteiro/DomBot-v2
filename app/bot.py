from telegram import Update
from telegram.ext import Application,CommandHandler,ContextTypes
from datetime import time
from zoneinfo import ZoneInfo
from .config import TOKEN,ALLOWED,DAILY_HOUR
from .store import init,balances,paused,set_paused,history,open_positions,performance
from .market import prices
from .engine import cycle
from .analysis import inspect
from .news import headlines,macro

def auth(u): return u.effective_user and u.effective_user.id in ALLOWED
async def guard(u):
    if not auth(u):
        if u.message: await u.message.reply_text("Acesso não autorizado. Configure seu Telegram ID no servidor.")
        return False
    return True

def portfolio():
    p=prices(); b=balances(); total=b["USD"]+sum(b[a]*p[a] for a in ("SOL","HYPE","BTC"))
    return f"Patrimônio estimado: US$ {total:,.2f}\nCaixa: US$ {b['USD']:.2f}\n"+ "\n".join(f"{a}: {b[a]:.6f} (US$ {b[a]*p[a]:.2f})" for a in ("SOL","HYPE","BTC"))

async def start(u,c):
    if not await guard(u): return
    from .store import put
    put("chat_id",u.effective_chat.id)
    await u.message.reply_text("DomBot Intelligence ativo em PAPER. Nenhuma ordem real é enviada. Use /status.")
async def status(u,c):
    if await guard(u): await u.message.reply_text(("PAUSADO\n" if paused() else "ATIVO\n")+portfolio())
async def carteira(u,c):
    if await guard(u): await u.message.reply_text(portfolio())
async def mercado(u,c):
    if not await guard(u): return
    lines=["MERCADO — candles 15m"]
    for a in ("SOL","HYPE","BTC"):
        try:
            s=inspect(a); lines.append(f"{a}: ${s['close']:.4f} | RSI {s['rsi']:.1f} | EMA9/21 {'alta' if s['ema9']>s['ema21'] else 'baixa'} | volume {s['vol_ratio']:.2f}x")
        except Exception as e: lines.append(f"{a}: dados indisponíveis ({e})")
    await u.message.reply_text("\n".join(lines))
async def noticias(u,c):
    if not await guard(u): return
    h=headlines(); await u.message.reply_text("\n\n".join(f"• {t}\n{url}" for t,url in h) if h else "Nenhuma manchete relevante localizada.")
async def macro_cmd(u,c):
    if await guard(u): await u.message.reply_text(macro())
async def operacoes(u,c):
    if not await guard(u): return
    rows=history(); await u.message.reply_text("\n\n".join(f"#{r['id']} {r['side']} {r['qty']:.5f} {r['symbol']} @ ${r['price']:.4f} [{r['status']}]\nRacional: {r['rationale']}" for r in rows) if rows else "Sem operações.")
async def resultado(u,c):
    if not await guard(u): return
    p = prices()
    realized, unrealized = performance(p)
    await u.message.reply_text(
        portfolio() + f"\nP&L realizado do bot: US$ {realized:,.2f}"
        + f"\nP&L não realizado estimado do bot: US$ {unrealized:,.2f}"
        + "\nRegistros recentes: " + str(len(history(500)))
    )
async def risco(u,c):
    if not await guard(u): return
    from .config import RISK, MAX_POS, RR
    positions = open_positions()
    await u.message.reply_text(
        f"Moderado-agressivo | risco planejado máximo {RISK:.1%} por trade | "
        f"sem teto fixo de exposição por ativo ou total | até {MAX_POS} posições | "
        f"RR mínimo {RR:.1f}:1 | spot sem alavancagem; compras limitadas ao caixa disponível.\n"
        f"Posições do bot abertas: {len(positions)}. Carteira inicial: referência patrimonial, sem stops automáticos."
    )
async def pausar(u,c):
    if await guard(u): set_paused(True); await u.message.reply_text("Novas entradas pausadas. O monitoramento permanece ativo.")
async def retomar(u,c):
    if await guard(u): set_paused(False); await u.message.reply_text("Bot retomado.")

async def monitor(c):
    """Executa a gestão de stops a cada 15 minutos, mesmo com novas entradas pausadas."""
    from .store import get
    chat = get("chat_id")
    if not chat:
        return
    try:
        msgs = cycle()
        # Evita mensagens repetitivas a cada ciclo sem evento operacional.
        if any(msg.startswith(("COMPRA", "FECHAMENTO")) for msg in msgs):
            await c.bot.send_message(int(chat), "\n".join(msgs))
    except Exception as e:
        await c.bot.send_message(int(chat), f"Falha no monitoramento PAPER: {type(e).__name__}: {e}")


async def hourly(c):
    from .store import get
    chat = get("chat_id")
    if not chat:
        return
    try:
        positions = open_positions()
        p = prices()
        realized, unrealized = performance(p)
        lines = ["RELATÓRIO HORÁRIO", portfolio(),
                 f"P&L realizado do bot: US$ {realized:,.2f} | não realizado estimado: US$ {unrealized:,.2f}",
                 f"Posições do bot abertas: {len(positions)}"]
        for pos in positions:
            lines.append(
                f"#{pos['id']} {pos['symbol']} | quantidade {float(pos['qty']):.6f} | "
                f"entrada ${float(pos['entry_price']):.4f} | stop ${float(pos['stop']):.4f} | "
                f"alvo ${float(pos['target']):.4f}"
            )
        await c.bot.send_message(int(chat), "\n".join(lines))
    except Exception as e:
        await c.bot.send_message(int(chat), f"Falha no relatório horário: {type(e).__name__}: {e}")
async def daily(c):
    from .store import get
    chat=get("chat_id")
    if chat:
        rows=history(500)
        p=prices()
        realized, unrealized=performance(p)
        await c.bot.send_message(
            int(chat), "FECHAMENTO DIÁRIO\n" + portfolio()
            + f"\nP&L realizado do bot: US$ {realized:,.2f}"
            + f"\nP&L não realizado estimado do bot: US$ {unrealized:,.2f}"
            + f"\nOperações registradas: {len(rows)}\n" + macro()
        )

def build():
    if not TOKEN or not ALLOWED: raise RuntimeError("Configure TELEGRAM_BOT_TOKEN e TELEGRAM_ALLOWED_USER_IDS.")
    init(); app=Application.builder().token(TOKEN).build()
    handlers={"start":start,"status":status,"carteira":carteira,"mercado":mercado,"noticias":noticias,
              "macro":macro_cmd,"operacoes":operacoes,"resultado":resultado,"risco":risco,"pausar":pausar,"retomar":retomar}
    for name,fn in handlers.items(): app.add_handler(CommandHandler(name,fn))
    timezone = ZoneInfo(__import__("os").getenv("TIMEZONE", "America/Sao_Paulo"))
    app.job_queue.run_repeating(monitor, interval=900, first=60)
    app.job_queue.run_repeating(hourly, interval=3600, first=120)
    app.job_queue.run_daily(daily, time=time(hour=DAILY_HOUR, minute=0, tzinfo=timezone), days=tuple(range(7)))
    return app
