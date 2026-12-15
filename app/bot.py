from telegram import Update
from telegram.ext import Application,CommandHandler,ContextTypes
from datetime import time, datetime, timedelta
import logging
from zoneinfo import ZoneInfo
from .config import TOKEN,ALLOWED,DAILY_HOUR,RISK,MAX_POS,RR
from .store import init,balances,paused,set_paused,history,open_positions,performance,equity,FEE
from .market import prices
from .engine import cycle
from .analysis import inspect
from .news import headlines,macro

logger = logging.getLogger(__name__)

def auth(u): return u.effective_user and u.effective_user.id in ALLOWED
async def guard(u):
    if not auth(u):
        if u.message: await u.message.reply_text("Acesso não autorizado. Configure seu Telegram ID no servidor.")
        return False
    return True

def _timezone():
    return ZoneInfo(__import__("os").getenv("TIMEZONE", "America/Sao_Paulo"))


def portfolio(prices_snapshot=None, balances_snapshot=None):
    p = prices_snapshot if prices_snapshot is not None else prices()
    b = balances_snapshot if balances_snapshot is not None else balances()
    total = b["USD"] + sum(b[a] * p[a] for a in ("SOL", "HYPE", "BTC"))
    lines = [f"Patrimônio estimado: US$ {total:,.2f}", f"Caixa disponível: US$ {b['USD']:,.2f} ({(b['USD']/total*100 if total else 0):.1f}%)"]
    for asset in ("SOL", "HYPE", "BTC"):
        value = b[asset] * p[asset]
        pct = value / total * 100 if total else 0
        lines.append(f"{asset}: {b[asset]:.6f} | US$ {value:,.2f} ({pct:.1f}%) | preço US$ {p[asset]:,.4f}")
    invested = total - b["USD"]
    lines.append(f"Exposição em ativos: US$ {invested:,.2f} ({(invested/total*100 if total else 0):.1f}%)")
    return "\n".join(lines)


def _split_telegram(text, limit=3800):
    """Split long reports safely below Telegram's 4096-character message limit."""
    chunks, current = [], ""
    for line in text.splitlines():
        candidate = line if not current else current + "\n" + line
        if len(candidate) > limit and current:
            chunks.append(current)
            current = line
        else:
            current = candidate
        while len(current) > limit:
            chunks.append(current[:limit])
            current = current[limit:]
    if current:
        chunks.append(current)
    return chunks


def build_report(title="RELATÓRIO DOMBOT"):
    """Build an expanded PAPER report using only data actually available to this version."""
    tz = _timezone()
    now = datetime.now(tz)
    p = prices()
    b = balances()
    total = equity(p)
    realized, unrealized = performance(p)
    positions = list(open_positions())
    rows = history(10)
    lines = [
        f"{title} — {now.strftime('%d/%m/%Y %H:%M:%S')} (Brasília)",
        "MODO: PAPER — nenhuma ordem real é enviada.",
        "",
        "1) CARTEIRA E ALOCAÇÃO",
        portfolio(p, b),
        f"Patrimônio total: US$ {total:,.2f}",
        "",
        "2) RESULTADO DO BOT",
        f"P&L realizado acumulado: US$ {realized:,.2f}",
        f"P&L não realizado estimado (líquido de taxas estimadas): US$ {unrealized:,.2f}",
        f"P&L combinado estimado: US$ {realized + unrealized:,.2f}",
        f"Taxa simulada por execução: {FEE:.2%}",
        "",
        "3) RISCO E ESTADO OPERACIONAL",
        f"Estado: {'PAUSADO para novas entradas' if paused() else 'ATIVO para novas entradas'}",
        f"Risco planejado por operação: {RISK:.1%} do patrimônio até o stop (não é o valor investido).",
        f"Relação risco/retorno mínima configurada: {RR:.2f}:1",
        f"Posições simultâneas: {len(positions)}/{MAX_POS}",
        "Limites fixos de concentração por ativo e exposição total: removidos.",
        "Carteira inicial: patrimônio de referência, sem stops automáticos.",
    ]

    if positions:
        lines += ["", "4) POSIÇÕES ABERTAS DO BOT"]
        total_stop_risk = 0.0
        for pos in positions:
            symbol = pos["symbol"]
            qty = float(pos["qty"])
            entry = float(pos["entry_price"])
            stop = float(pos["stop"])
            target = float(pos["target"])
            mark = float(p[symbol])
            entry_fee_remaining = float(pos["entry_fee_remaining"])
            gross_unrealized = (mark - entry) * qty
            estimated_exit_fee = qty * mark * FEE
            net_unrealized = gross_unrealized - entry_fee_remaining - estimated_exit_fee
            stop_risk = max(0.0, (entry - stop) * qty + entry_fee_remaining + qty * stop * FEE)
            target_gain = (target - entry) * qty - entry_fee_remaining - qty * target * FEE
            total_stop_risk += stop_risk
            opened = str(pos["opened_at"])
            try:
                opened_dt = datetime.fromisoformat(opened.replace("Z", "+00:00")).astimezone(tz)
                age = str(now - opened_dt).split(".")[0]
            except Exception:
                age = "indisponível"
            lines += [
                f"#{pos['id']} {symbol} — {qty:.6f} unidades | aberta há {age}",
                f"Entrada: US$ {entry:,.4f} | preço atual: US$ {mark:,.4f}",
                f"Stop: US$ {stop:,.4f} | alvo: US$ {target:,.4f}",
                f"P&L não realizado estimado: US$ {net_unrealized:,.2f}",
                f"Perda estimada até o stop: US$ {stop_risk:,.2f} | ganho estimado até o alvo: US$ {target_gain:,.2f}",
                f"Racional de entrada: {pos['rationale']}",
            ]
        lines.append(f"Risco financeiro agregado estimado até os stops das posições abertas: US$ {total_stop_risk:,.2f}.")
    else:
        lines += ["", "4) POSIÇÕES ABERTAS DO BOT", "Nenhuma posição aberta pelo robô no momento."]

    lines += ["", "5) LEITURA TÉCNICA — CANDLES DE 15 MINUTOS"]
    for asset in ("SOL", "HYPE", "BTC"):
        try:
            sig = inspect(asset)
            trend = "ALTA" if sig["ema9"] > sig["ema21"] else "BAIXA/NEUTRA"
            macd_state = "positivo" if sig["macd"] > sig["signal"] else "negativo"
            filters = {
                "EMA9>EMA21": sig["ema9"] > sig["ema21"],
                "preço>SMA20": sig["close"] > sig["sma20"],
                "MACD>sinal": sig["macd"] > sig["signal"],
                "RSI 48–68": 48 <= sig["rsi"] <= 68,
                "volume>=1.10x": sig["vol_ratio"] >= 1.1,
                "ATR positivo": sig["atr"] > 0,
            }
            failed = [name for name, passed in filters.items() if not passed]
            filter_text = "todos os filtros técnicos aprovados" if not failed else "filtros pendentes: " + ", ".join(failed)
            if asset in {pos["symbol"] for pos in positions}:
                filter_text += "; já existe posição do bot neste ativo"
            elif paused():
                filter_text += "; novas entradas pausadas"
            elif len(positions) >= MAX_POS:
                filter_text += "; limite de posições simultâneas atingido"
            lines.append(
                f"{asset}: preço US$ {sig['close']:,.4f} | tendência EMA9/21: {trend} | "
                f"RSI(14): {sig['rsi']:.1f} | MACD: {macd_state} | "
                f"SMA20: US$ {sig['sma20']:,.4f} | SMA50: US$ {sig['sma50']:,.4f} | "
                f"ATR(14): US$ {sig['atr']:,.4f} | volume: {sig['vol_ratio']:.2f}x média\n"
                f"  Avaliação dos filtros de entrada: {filter_text}."
            )
        except Exception as exc:
            lines.append(f"{asset}: análise técnica indisponível ({type(exc).__name__}: {exc}).")

    lines += ["", "6) NOTÍCIAS E CONTEXTO MACRO"]
    try:
        items = headlines(5)
        if items:
            for headline, url in items:
                lines.append(f"• {headline} — {url}")
        else:
            lines.append("Nenhuma manchete elegível retornada pelos feeds RSS configurados.")
    except Exception as exc:
        lines.append(f"Consulta de notícias indisponível ({type(exc).__name__}: {exc}).")
    lines.append("Radar macro configurado: Fed, inflação, emprego, DXY, Treasuries e geopolítica.")
    lines.append("Nota: esta versão não apresenta séries quantitativas macro em tempo real; não interpretar o radar como leitura atual desses indicadores.")

    lines += ["", "7) ÚLTIMAS MOVIMENTAÇÕES"]
    if rows:
        for row in rows:
            stamp = str(row["ts"])
            try:
                stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(tz).strftime("%d/%m %H:%M:%S")
            except Exception:
                pass
            lines.append(
                f"#{row['id']} {stamp} | {row['side']} {float(row['qty']):.6f} {row['symbol']} "
                f"@ US$ {float(row['price']):,.4f} | taxa US$ {float(row['fee']):.4f} | {row['status']}"
            )
            if row["rationale"]:
                lines.append(f"  Motivo: {row['rationale']}")
    else:
        lines.append("Nenhuma operação registrada até o momento.")

    lines += [
        "",
        "8) OBSERVAÇÕES E LIMITAÇÕES",
        "Preços e indicadores refletem os dados consultados no momento da geração; podem variar entre consultas.",
        "Stops são verificados pelo ciclo do bot a cada 15 minutos e dependem da disponibilidade da fonte de preços.",
        "Este relatório é informativo e não garante execução no preço do stop/alvo nem limita perdas em gaps ou falhas de dados.",
    ]
    return "\n".join(lines)


async def send_report_chunks(send, text):
    for chunk in _split_telegram(text):
        await send(chunk)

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


async def relatorio(u, c):
    """Envia imediatamente o relatório completo quando o usuário digita /relatorio."""
    if not await guard(u):
        return
    try:
        report = build_report("RELATÓRIO COMPLETO SOLICITADO")
        chunks = _split_telegram(report)
        for index, chunk in enumerate(chunks):
            if index == 0:
                await u.message.reply_text(chunk)
            else:
                await c.bot.send_message(chat_id=u.effective_chat.id, text=chunk)
        logger.info("Relatório completo sob demanda enviado em %s partes para user_id=%s.", len(chunks), u.effective_user.id)
    except Exception as e:
        logger.exception("Falha ao gerar/enviar relatório sob demanda.")
        await u.message.reply_text(f"Não foi possível gerar o relatório: {type(e).__name__}: {e}")


async def hourly(c):
    from .store import get
    logger.info("Relatório horário iniciado.")
    chat = get("chat_id")
    if not chat:
        logger.warning("Relatório horário não enviado: chat_id ainda não foi registrado. Envie /start no Telegram.")
        return
    try:
        chunks = _split_telegram(build_report("RELATÓRIO HORÁRIO"))
        for chunk in chunks:
            await c.bot.send_message(int(chat), chunk)
        logger.info("Relatório horário enviado com sucesso em %s partes para chat_id=%s.", len(chunks), chat)
    except Exception as e:
        logger.exception("Falha ao gerar/enviar relatório horário.")
        try:
            await c.bot.send_message(int(chat), f"Falha no relatório horário: {type(e).__name__}: {e}")
        except Exception:
            logger.exception("Também falhou o envio da notificação de erro do relatório horário.")
async def daily(c):
    from .store import get
    chat = get("chat_id")
    if not chat:
        logger.warning("Fechamento diário não enviado: chat_id não registrado.")
        return
    try:
        chunks = _split_telegram(build_report("FECHAMENTO DIÁRIO COMPLETO"))
        for chunk in chunks:
            await c.bot.send_message(int(chat), chunk)
        logger.info("Fechamento diário enviado em %s partes para chat_id=%s.", len(chunks), chat)
    except Exception:
        logger.exception("Falha ao gerar/enviar fechamento diário.")


def build():
    if not TOKEN or not ALLOWED: raise RuntimeError("Configure TELEGRAM_BOT_TOKEN e TELEGRAM_ALLOWED_USER_IDS.")
    init(); app=Application.builder().token(TOKEN).build()
    handlers={"start":start,"status":status,"carteira":carteira,"mercado":mercado,"noticias":noticias,
              "macro":macro_cmd,"operacoes":operacoes,"resultado":resultado,"relatorio":relatorio,
              "risco":risco,"pausar":pausar,"retomar":retomar}
    for name,fn in handlers.items(): app.add_handler(CommandHandler(name,fn))
    timezone = ZoneInfo(__import__("os").getenv("TIMEZONE", "America/Sao_Paulo"))
    if app.job_queue is None:
        raise RuntimeError("JobQueue indisponível. Verifique a dependência python-telegram-bot[job-queue].")
    app.job_queue.run_repeating(monitor, interval=900, first=60, name="paper_stop_monitor")
    now = datetime.now(timezone)
    next_hour = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    seconds_until_next_hour = max(1.0, (next_hour - now).total_seconds())
    app.job_queue.run_repeating(hourly, interval=3600, first=seconds_until_next_hour, name="hourly_report")
    logger.info("Relatório horário agendado para a próxima hora cheia: %s; repetição a cada 60 minutos.", next_hour.isoformat())
    app.job_queue.run_daily(daily, time=time(hour=DAILY_HOUR, minute=0, tzinfo=timezone), days=tuple(range(7)), name="daily_report")
    return app
