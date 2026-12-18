from telegram import Update
import asyncio
from telegram.ext import Application,CommandHandler,ContextTypes
from datetime import time, datetime, timedelta
import logging
import json
import threading
from zoneinfo import ZoneInfo
from .config import TOKEN,ALLOWED,DAILY_HOUR,RISK,MAX_POS,RR,MAX_ALLOCATION
from .store import (init,balances,paused,set_paused,history,open_positions,performance,
                    equity,FEE,get,score_history,score_statistics,opportunity_status,opportunity_events,strategy_performance,wallet_liquidation_summary,wallet_realized_pnl_summary,latest_opportunity_scan)
from .market import prices, market_snapshot, MARKET_PROVIDER, spot_market_map, binance_market_map, source_health, COINBASE_PRODUCTS
from .engine import cycle, minute_monitor
from .strategy import evaluate, resample_4h, resample_1w, select_strategy_candidate, MIN_SCORE
from .version import APP_VERSION, BUILD_COMMIT, PROCESS_ID

logger = logging.getLogger(__name__)
_ENGINE_MONITOR_LOCK = threading.Lock()
ENGINE_CYCLE_INTERVAL_SECONDS = 900
PRICE_SNAPSHOT_MAX_AGE_SECONDS = 180

def auth(u): return u.effective_user and u.effective_user.id in ALLOWED
async def guard(u):
    if not auth(u):
        if u.message: await u.message.reply_text("Acesso não autorizado. Configure seu Telegram ID no servidor.")
        return False
    return True

def _momentum_description(momentum):
    histogram = float(momentum.get("histogram", 0.0))
    accelerating = bool(momentum.get("accelerating"))
    if histogram < 0 and accelerating:
        return "pressão negativa perdendo força (ainda abaixo de zero)"
    if histogram < 0:
        return "momentum vendedor (histograma negativo)"
    if accelerating:
        return "momentum comprador acelerando"
    return "momentum positivo, mas sem aceleração"


def _timezone():
    return ZoneInfo(__import__("os").getenv("TIMEZONE", "America/Sao_Paulo"))


def _format_brasilia(value, fmt="%d/%m/%Y %H:%M:%S"):
    """Format an ISO timestamp in the configured local timezone (Brasília by default)."""
    if not value:
        return "indisponível"
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=ZoneInfo("UTC"))
        return stamp.astimezone(ZoneInfo("America/Sao_Paulo")).strftime(fmt)
    except (TypeError, ValueError, OverflowError):
        return str(value)


def _age_label(value):
    """Return elapsed age for a source snapshot without assuming server timezone."""
    try:
        from datetime import timezone
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        seconds = max(0, int((datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()))
        if seconds < 60:
            return f"há {seconds}s"
        if seconds < 3600:
            return f"há {seconds // 60} min"
        return f"há {seconds // 3600}h {(seconds % 3600) // 60}min"
    except Exception:
        return "idade indisponível"


def _entry_state(result):
    """Return a transparent state without changing any strategy eligibility rule."""
    if result.get("signal_context") == "MONITOR":
        if result.get("eligible"):
            return "🔵 ALERTA MONITOR — NÃO AUTORIZA ORDEM"
        if int(result.get("score", 0)) >= MIN_SCORE:
            return "🟠 SCORE ATINGIDO — VALIDAR PRÉVIA 4h/1d"
        if result.get("pre_entry"):
            return "🔵 PRÉ-ENTRADA MONITOR"
        return "🟡 MONITORAMENTO 1m"
    if result.get("eligible") and int(result.get("score", 0)) >= MIN_SCORE:
        return "🟢 ELEGÍVEL"
    if int(result.get("score", 0)) >= MIN_SCORE:
        return "🟠 SCORE ATINGIDO — BLOQUEADO"
    if result.get("pre_entry"):
        return "🔵 PRÉ-ENTRADA"
    return "🟡 EM OBSERVAÇÃO"


def _volume_validation_line(label, audit):
    audit = audit or {}
    status = audit.get("status", "NOT_CHECKED")
    profiles = []
    for key, short in (("hyperliquid", "HL"), ("binance", "BN"), ("coinbase", "CB")):
        profile = audit.get(key, {})
        ratio = profile.get("ratio")
        if ratio is not None:
            base_volume = profile.get("current")
            quote_volume = profile.get("current_quote_notional_estimate")
            detail = f"{short} {ratio:.3f}x"
            if base_volume is not None:
                detail += f" (base {base_volume:,.4g}"
                if quote_volume is not None:
                    detail += f"; notional ~{quote_volume:,.4g}"
                detail += ")"
            profiles.append(detail)
    deltas = []
    for key, short in (("hyperliquid_vs_binance_delta_pct", "HL/BN"),
                       ("hyperliquid_vs_coinbase_delta_pct", "HL/CB"),
                       ("binance_vs_coinbase_delta_pct", "BN/CB")):
        value = audit.get(key)
        if value is not None:
            deltas.append(f"{short} {value:.1f}%")
    if not profiles:
        detail = audit.get("errors") or audit.get("common_candles")
        return f"Volume HL/Binance/Coinbase {label}: {status}" + (f" ({detail})" if detail else "")
    suffix = " | divergências: " + ", ".join(deltas) if deltas else ""
    explanation = ""
    if status == "DIVERGENCE":
        explanation = " | divergência simétrica de atividade relativa (não é comparação de volume absoluto)"
    elif status == "MISALIGNED":
        explanation = " | timestamps dos candles não alinhados"
    return f"Volume HL/Binance/Coinbase {label}: " + " | ".join(profiles) + f" | {status}{suffix}{explanation}"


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


def build_report(title="📊 DOMBOT INTELLIGENCE"):
    """Build a professional, emoji-coded PAPER report. News is intentionally excluded."""
    tz = _timezone()
    now = datetime.now(tz)
    p = prices()
    b = balances()
    total = equity(p)
    realized, unrealized = performance(p)
    positions = list(open_positions())
    rows = history(10)
    state = "⏸️ PAUSADO" if paused() else "🟢 ATIVO"
    pnl_total = realized + unrealized
    pnl_icon = "🟢" if pnl_total >= 0 else "🔴"
    lines = [
        f"{title}",
        f"🕒 {now.strftime('%d/%m/%Y às %H:%M:%S')} | 🇧🇷 Brasília",
        "🧪 Ambiente: PAPER — nenhuma ordem real é enviada.",
        "━━━━━━━━━━━━━━━━━━━━",
        "💼 1. CARTEIRA E PATRIMÔNIO",
        f"💰 Patrimônio estimado: US$ {total:,.2f}",
        f"💵 Caixa disponível: US$ {b['USD']:,.2f} ({(b['USD']/total*100 if total else 0):.1f}%)",
    ]
    for asset in ("SOL", "HYPE", "BTC"):
        value = b[asset] * p[asset]
        pct = value / total * 100 if total else 0
        lines.append(f"🪙 {asset}: {b[asset]:.6f} | US$ {value:,.2f} ({pct:.1f}%) | cotação US$ {p[asset]:,.4f}")
    hype_basis_qty = float(get("wallet_cost_qty_HYPE", 0) or 0)
    hype_basis_total = float(get("wallet_cost_total_HYPE", 0) or 0)
    if hype_basis_qty > 1e-10:
        hype_avg = hype_basis_total / hype_basis_qty
        hype_unrealized = (p["HYPE"] - hype_avg) * hype_basis_qty
        lines.append(f"📒 HYPE inicial remanescente: {hype_basis_qty:.6f} | custo médio US$ {hype_avg:,.4f} | custo total US$ {hype_basis_total:,.2f} | P&L não realizado US$ {hype_unrealized:,.2f}")
    invested = total - b["USD"]
    lines += [
        f"📈 Exposição em ativos: US$ {invested:,.2f} ({(invested/total*100 if total else 0):.1f}%)",
        "━━━━━━━━━━━━━━━━━━━━",
        "📊 2. DESEMPENHO DO BOT",
        f"🟢 P&L realizado: US$ {realized:,.2f}" if realized >= 0 else f"🔴 P&L realizado: US$ {realized:,.2f}",
        f"🟢 P&L não realizado estimado: US$ {unrealized:,.2f}" if unrealized >= 0 else f"🔴 P&L não realizado estimado: US$ {unrealized:,.2f}",
        f"{pnl_icon} Resultado combinado estimado: US$ {pnl_total:,.2f}",
        f"🧾 Taxa simulada por execução: {FEE:.2%}",
        f"ℹ️ Liquidações da carteira inicial (fora do P&L das estratégias): US$ {wallet_liquidation_summary()[0]:,.2f} líquidos | P&L realizado pelo custo médio: US$ {wallet_realized_pnl_summary()[0]:,.2f}.",
        "━━━━━━━━━━━━━━━━━━━━━━━━",
        "🛡️ 3. RISCO E ESTADO OPERACIONAL",
        f"🤖 Estado: {state}",
        f"🎯 Risco planejado por operação: {RISK:.1%} do patrimônio até o stop (não é o valor investido).",
        f"⚖️ Relação risco/retorno mínima: {RR:.2f}:1",
        f"📌 Posições simultâneas: {len(positions)}/{MAX_POS}",
        "📏 Limite de alocação por operação: aplicado conforme configuração (máximo 15%).",
        f"💼 Alocação máxima por operação: {MAX_ALLOCATION:.0%} do patrimônio.",
        "🔓 Carteira inicial negociável: SOL, HYPE e BTC podem ser vendidos pela estratégia.",
        "━━━━━━━━━━━━━━━━━━━━",
    ]

    if positions:
        lines.append("📂 4. POSIÇÕES ABERTAS PELO BOT")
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
            pnl_mark = "🟢" if net_unrealized >= 0 else "🔴"
            lines += [
                f"\n🔹 Operação #{pos['id']} — {symbol} | {qty:.6f} unidades | duração: {age}",
                f"🎬 Entrada: US$ {entry:,.4f} | 📍 Atual: US$ {mark:,.4f}",
                f"🛑 Stop-loss: US$ {stop:,.4f} | 🎯 Take-profit: US$ {target:,.4f}",
                f"{pnl_mark} P&L não realizado estimado: US$ {net_unrealized:,.2f}",
                f"⚠️ Perda estimada no stop: US$ {stop_risk:,.2f} | 💎 Ganho estimado no alvo: US$ {target_gain:,.2f}",
                f"🧠 Tese da entrada: {pos['rationale']}",
            ]
        lines.append(f"📉 Risco financeiro agregado estimado até os stops: US$ {total_stop_risk:,.2f}.")
    else:
        lines += ["📂 4. POSIÇÕES ABERTAS PELO BOT", "ℹ️ Nenhuma posição aberta pelo robô neste momento."]

    lines += ["━━━━━━━━━━━━━━━━━━━━", "📈 5. ANÁLISE TÉCNICA — SWING TRADE + POSITION TRADE"]
    scan = latest_opportunity_scan()
    scan_results = scan.get("results", {})
    complete_scan = len(scan_results) == 3 and all({"SWING", "POSITION"}.issubset(modes) for modes in scan_results.values())
    lines.append(f"⏱️ Snapshot técnico compartilhado: {_format_brasilia(scan.get('ts')) if scan.get('ts') else 'indisponível'}")
    adaptive = {}
    if complete_scan:
        for symbol, modes in scan_results.items():
            try:
                mode, selected = select_strategy_candidate([("SWING", modes["SWING"]), ("POSITION", modes["POSITION"])])
                selected["strategy_mode"] = mode
                selected["timeframe"] = "1m/4h/1d" if mode == "SWING" else "1d/1w"
                adaptive[symbol] = selected
            except Exception as exc:
                adaptive[symbol] = {"error": f"snapshot inválido: {type(exc).__name__}: {exc}"}
    else:
        adaptive = {symbol: {"error": "snapshot automático incompleto; aguardando próximo ciclo"} for symbol in ("SOL", "HYPE", "BTC")}
    for asset in ("SOL", "HYPE", "BTC"):
        result = adaptive.get(asset, {"error": "sem resultado"})
        if "error" in result:
            lines.append(f"\n🔸 {asset}: 🔴 análise adaptativa indisponível ({result['error']}).")
            continue
        sig, slow, decision = result["fast"], result["slow"], result["four"]
        trend = result["regime"]
        mode = result.get("strategy_mode", "SWING")
        fast_tf = "1m" if mode == "SWING" else "1d"
        decision_tf = "4h" if mode == "SWING" else "1d"
        confirm_tf = "1d" if mode == "SWING" else "1w"
        macd_state = "🟢 positivo" if sig["macd"] > sig["signal"] else "🔴 negativo"
        lines += [
            f"\n🔸 {asset} | Cotação: US$ {sig['close']:,.4f} | Regime: {trend}",
            f"🎯 Horizonte: {mode} ({result.get('timeframe')}) | Score: {result['score']}/100 | Estratégia: {result['strategy']} | Entrada: {_entry_state(result)}",
            *([f"⛔ Bloqueios: {'; '.join(result.get('blockers', []))}"] if result['score'] >= MIN_SCORE and not result['eligible'] else []),
            f"{fast_tf} — RSI: {sig['rsi']:.1f} | EMA9: US$ {sig['ema9']:,.4f} | EMA21: US$ {sig['ema21']:,.4f}",
            f"{fast_tf} — SMA20: US$ {sig['sma20']:,.4f} | SMA50: US$ {sig['sma50']:,.4f} | MACD: {macd_state}",
            f"{fast_tf} — ATR: US$ {sig['atr']:,.4f} ({result['atr_pct']:.2f}%) | Volume: {sig['vol_ratio']:.4f}x média",
            f"{confirm_tf} — EMA9 {'acima' if slow['ema9'] > slow['ema21'] else 'abaixo'} da EMA21 | preço {'acima' if slow['close'] > slow['sma20'] else 'abaixo'} da SMA20",
            f"{decision_tf} — estrutura decisória: {'POSITIVA' if result['trend_4h'] else ('NEGATIVA' if decision['ema9'] < decision['ema21'] and decision['close'] < decision['sma20'] else 'NEUTRA')}",
            "🔎 Diagnóstico: " + "; ".join(result["reasons"]),
            "📊 Scores: " + " | ".join(f"{name} {value:.0f}" for name, value in result["scores"].items()),
        ]

    lines += ["━━━━━━━━━━━━━━━━━━━━", "🧾 6. HISTÓRICO — ÚLTIMAS MOVIMENTAÇÕES"]
    if rows:
        for row in rows:
            stamp = str(row["ts"])
            try:
                stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(tz).strftime("%d/%m %H:%M:%S")
            except Exception:
                pass
            side_icon = "🟢" if str(row["side"]).upper() == "BUY" else "🔴"
            lines.append(
                f"{side_icon} #{row['id']} | {stamp} | {row['side']} {float(row['qty']):.6f} {row['symbol']} "
                f"@ US$ {float(row['price']):,.4f} | taxa US$ {float(row['fee']):.4f} | {row['status']}"
            )
            if row["rationale"]:
                lines.append(f"   🧠 Motivo: {row['rationale']}")
    else:
        lines.append("ℹ️ Nenhuma operação registrada até o momento.")

    lines += [
        "━━━━━━━━━━━━━━━━━━━━",
        "ℹ️ 7. OBSERVAÇÕES",
        "• Notícias e eventos macroeconômicos são utilizados exclusivamente como contexto interno de análise do bot; não são exibidos neste relatório.",
        "• Preços e indicadores refletem os dados consultados no momento da geração e podem variar.",
        "• O ciclo verifica stops/alvos usando candles fechados de 4h (Swing) ou 1d (Position); a frequência do monitor não transforma essas modalidades em Day Trade.",
        "• PAPER é simulação: preços, taxas e execuções não garantem resultados equivalentes no mercado real.",
        "━━━━━━━━━━━━━━━━━━━━",
        "✅ Fim do relatório | DomBot Intelligence",
    ]
    return "\n".join(lines)



def _adaptive_snapshot():
    """Return Swing (1m momentum + 4h/1d structure) and Position (1d/1w) scores."""
    frames1m, errors1m = market_snapshot(interval="1m", limit=100)
    frames4h, errors4h = market_snapshot(interval="4h", limit=250)
    frames1d, errors1d = market_snapshot(interval="1d", limit=600)
    results = {}
    for asset in ("SOL", "HYPE", "BTC"):
        if asset not in frames1m or asset not in frames4h or asset not in frames1d:
            results[asset] = {"error": errors1m.get(asset) or errors4h.get(asset) or errors1d.get(asset) or "dados 1m/4h/1d indisponíveis"}
            continue
        try:
            frame1w = resample_1w(frames1d[asset])
            swing = evaluate(asset, frames1m[asset], frames1d[asset], frames4h[asset], mode="SWING", signal_context="MONITOR")
            swing["strategy_mode"] = "SWING"; swing["timeframe"] = "1m/4h/1d"
            position = evaluate(asset, frames1d[asset], frame1w, frames1d[asset], mode="POSITION")
            position["strategy_mode"] = "POSITION"; position["timeframe"] = "1d/1w"
            mode, selected = select_strategy_candidate([("SWING", swing), ("POSITION", position)])
            selected["strategy_mode"] = mode
            selected["timeframe"] = "1m/4h/1d" if mode == "SWING" else "1d/1w"
            selected["alternatives"] = {"SWING": swing, "POSITION": position}
            results[asset] = selected
        except Exception as exc:
            results[asset] = {"error": f"{type(exc).__name__}: {exc}"}
    return results

def _opportunity_age(state):
    if not state: return "sem histórico"
    try:
        start = datetime.fromisoformat(state["since_ts"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(state["last_ts"].replace("Z", "+00:00"))
        seconds = max(0, int((end - start).total_seconds()))
        return f"{seconds // 3600}h {(seconds % 3600) // 60}min"
    except Exception:
        return "duração indisponível"


async def oportunidades(u, c):
    if not await guard(u): return
    scan = latest_opportunity_scan()
    scan_at = scan.get("ts")
    snapshots = scan.get("results", {})
    lines = ["🎯 OPORTUNIDADES — DOMBOT", f"🧪 PAPER | Swing (1m momentum + 4h/1d confirmação) + Position (1d/1w) | Day Trade desativado | Score mínimo: {MIN_SCORE}/100",
             f"⏱️ Snapshot compartilhado do monitor: {_format_brasilia(scan_at) if scan_at else 'ainda não disponível'} | idade: {_age_label(scan_at) if scan_at else 'N/D'} | intervalo configurado: 60s"]
    if not scan_at:
        lines.append("Aguardando o primeiro ciclo automático completo. Os comandos não farão uma consulta independente para evitar scores divergentes.")
        await u.message.reply_text("\n".join(lines))
        return
    if scan_at and _age_label(scan_at).startswith("há"):
        try:
            stamp = datetime.fromisoformat(str(scan_at).replace("Z", "+00:00"))
            if stamp.tzinfo is None: stamp = stamp.replace(tzinfo=__import__("datetime").timezone.utc)
            if (datetime.now(stamp.tzinfo) - stamp).total_seconds() > 180:
                lines.append("⚠️ Snapshot desatualizado há mais de 3 minutos; os dados serão identificados como antigos e não serão recalculados por este comando.")
        except (TypeError, ValueError):
            pass
    if len(snapshots) != 3 or any(not {"SWING", "POSITION"}.issubset(modes) for modes in snapshots.values()):
        lines.append("⚠️ Snapshot incompleto: aguardando o próximo ciclo completo; não serão misturados dados de horários diferentes.")
        await u.message.reply_text("\n".join(lines))
        return
    results = {}
    for asset, modes in snapshots.items():
        try:
            mode, selected = select_strategy_candidate([("SWING", modes["SWING"]), ("POSITION", modes["POSITION"])])
            selected["strategy_mode"] = mode
            selected["timeframe"] = "1m/4h/1d" if mode == "SWING" else "1d/1w"
            selected["alternatives"] = modes
            results[asset] = selected
        except Exception as exc:
            results[asset] = {"error": f"snapshot inválido: {type(exc).__name__}: {exc}"}
    for asset, r in results.items():
        if "error" in r:
            lines.append(f"\n🔴 {asset}: {r['error']}"); continue
        state = _entry_state(r)
        h4 = "ALTA" if r["trend_4h"] else ("BAIXA" if r["four"]["ema9"] < r["four"]["ema21"] and r["four"]["close"] < r["four"]["sma20"] else "NEUTRA")
        score_gap_label = "mínimo atingido" if r["score"] >= MIN_SCORE else f"faltam {r['score_gap']} pontos"
        alternatives = r.get("alternatives", {})
        swing_score = alternatives.get("SWING", {}).get("score", r["score"] if r.get("strategy_mode") == "SWING" else "N/D")
        position_score = alternatives.get("POSITION", {}).get("score", r["score"] if r.get("strategy_mode") == "POSITION" else "N/D")
        lines += [f"\n{state} {asset} | Score selecionado {r['score']}/100 | {score_gap_label} | Regime: {r['regime']}",
                  f"Scores por horizonte: SWING {swing_score}/100 | POSITION {position_score}/100",
                  f"Horizonte: {r['strategy_mode']} ({r['timeframe']}) | Estratégia: {r['strategy']} | RSI: {r['fast']['rsi']:.1f} | Volume: {r['fast']['vol_ratio']:.4f}x",
                  f"Confirmação: {'1d' if r['strategy_mode']=='SWING' else '1w'} {'ALTA' if (r.get('trend_daily') if r['strategy_mode']=='SWING' else r.get('trend_weekly')) else 'BAIXA/NEUTRA'} | estrutura decisória {'4h' if r['strategy_mode']=='SWING' else '1d'} {h4}",
                  "Motivos: " + "; ".join(r["reasons"]),
                  "Scores: " + " | ".join(f"{k} {v:.0f}" for k,v in r["scores"].items()),
                  "Detalhamento: " + " | ".join(f"{name} {value:.0f}" for name,value in r["score_parts"][r["strategy"]].items()),
                  f"Momentum: {_momentum_description(r['momentum'])} | aceleração normalizada: {r['momentum']['acceleration']:+.3f} ATR",
                  f"MACD: {'acima' if r['fast']['macd'] > r['fast']['signal'] else 'abaixo'} da linha de sinal | histograma: {'positivo' if r['momentum'].get('histogram', 0) > 0 else 'negativo'}",
                  (f"Volume 1m: {r['fast']['vol_ratio']:.4f}x | informativo; não pontua nem bloqueia Swing" if r.get("signal_context") == "MONITOR" else
                   f"Volume exigido: {'0,75x' if r['strategy'] == 'TENDÊNCIA' else ('1,20x' if r['strategy'] == 'ROMPIMENTO' else 'ponderado; reversão não usa corte fixo de elegibilidade')} | atual: {r['fast']['vol_ratio']:.4f}x"),
                  f"Divergência altista RSI: {'SIM' if r['bullish_divergence'] else 'não detectada'}"]
        swing_alt = alternatives.get("SWING", {})
        execution_preview = swing_alt.get("execution_preview", {}) if isinstance(swing_alt, dict) else {}
        if execution_preview:
            lines.append(
                f"Swing EXECUÇÃO (4h/1d): {execution_preview['score']}/100 | "
                f"{_entry_state(execution_preview)} | estratégia {execution_preview['strategy']}"
            )
            if execution_preview.get("blockers"):
                lines.append("Bloqueios da execução Swing: " + "; ".join(execution_preview["blockers"]))
        volume_audits = swing_alt.get("volume_validation", {}) if isinstance(swing_alt, dict) else {}
        for label, key in (("1m", "momentum_1m"), ("4h", "structure_4h"), ("1d", "confirmation_1d")):
            if key in volume_audits:
                lines.append(_volume_validation_line(label, volume_audits[key]))
        lifecycle = opportunity_status(asset)
        if lifecycle:
            lines.append(f"Ciclo da oportunidade: {lifecycle['status']} há {_opportunity_age(lifecycle)} | última amostra: {_format_brasilia(lifecycle['last_ts'])}")
        else:
            lines.append("Ciclo da oportunidade: aguardando primeiro registro automático")
        if r["score"] >= MIN_SCORE and not r["eligible"]:
            lines.append("⛔ BLOQUEIOS DE ENTRADA: " + "; ".join(r.get("blockers", []) or ["condição técnica adicional não satisfeita"]))
        if r.get("pre_entry"):
            lines.append("Pré-entrada: " + "; ".join(r["pre_entry_reasons"]))
    lines.append("\nℹ️ Score é classificação heurística, não probabilidade de lucro. Swing 1m é alerta; a prévia de execução usa 4h/1d. Volumes Hyperliquid, Binance e Coinbase são normalizados e comparados separadamente; nunca somados e não alteram score/entrada. Nenhuma ordem real é enviada.")
    await send_report_chunks(u.message.reply_text, "\n".join(lines))


async def estrategia(u, c):
    if not await guard(u): return
    await u.message.reply_text(
        "🧠 ESTRATÉGIA ADAPTATIVA — DOMBOT\n"
        "• Tendência: acompanha alinhamento EMA9/EMA21, preço/SMA20 e MACD.\n"
        "• Rompimento: verifica máxima dos 20 candles anteriores, volume e confirmação do horizonte superior.\n"
        "• Reversão: procura sobrevenda em regime lateral com sinal de recuperação; RSI baixo isolado não compra.\n"
        "• Momentum: acompanha a aceleração do histograma MACD normalizada pelo ATR; histograma negativo subindo significa pressão vendedora perdendo força, não momentum comprador confirmado.\n"
        "• Divergência: procura fundos descendentes no preço acompanhados por fundos ascendentes no RSI; é um alerta, não um sinal isolado.\n"
        "• Pré-entrada: identifica scores de 60 a 69 e lista as confirmações pendentes; não autoriza ordem.\n"
        "• Correlação: reduz o risco dimensionado quando uma nova posição tem alta correlação com posições abertas.\n"
        "• Monitor de oportunidades: reavalia scores a cada 60 segundos; Swing usa momentum 1m com estrutura 4h e confirmação 1d.\n"
        "• Scanner Swing 1m é alerta de momentum; o motor de execução decide em 4h com confirmação 1d. O relatório mostra os dois scores separadamente.\n"
        "• Position Trade: reavalia em 1d com confirmação semanal (1w), usando somente semanas completas.\n"
        "• Day Trade foi desativado: não gera sinais nem novas posições.\n"
        "• Seleção automática somente entre Swing Trade e Position Trade conforme score e elegibilidade.\n"
        "• Entrada: score mínimo 70/100, filtros específicos e confirmação dos respectivos horizontes.\n"
        "• RSI esticado penaliza a pontuação; só bloqueia com RSI extremo e perda simultânea de momentum.\n"
        "• No Swing, volume de 1m é informativo; volume de 4h e estrutura de 4h são considerados pelo motor de execução. Tendência diária é contexto, não veto isolado.\n"
        "• Gestão: parcial de 35% em +1R; stop protegido no preço de entrada; trailing ATR após +1,5R.\n"
        "• Stop nunca é alargado. Carteira inicial é negociável; quantidades reservadas em posições abertas são protegidas.\n"
        "• PAPER exclusivo; sem short, alavancagem ou ordens reais."
    )


async def diagnostico(u, c):
    if not await guard(u): return
    scan = latest_opportunity_scan()
    scan_at = scan.get("ts")
    snapshots = scan.get("results", {})
    lines = ["🔎 DIAGNÓSTICO DE ENTRADAS — SNAPSHOT COMPARTILHADO",
             f"⏱️ Avaliação: {_format_brasilia(scan_at) if scan_at else 'indisponível'} (Brasília) | idade: {_age_label(scan_at) if scan_at else 'N/D'}"]
    if not scan_at:
        lines.append("Aguardando o primeiro ciclo automático completo. Nenhuma nova consulta independente foi feita.")
        await u.message.reply_text("\n".join(lines)); return
    if scan_at:
        try:
            stamp = datetime.fromisoformat(str(scan_at).replace("Z", "+00:00"))
            if stamp.tzinfo is None: stamp = stamp.replace(tzinfo=__import__("datetime").timezone.utc)
            if (datetime.now(stamp.tzinfo) - stamp).total_seconds() > 180:
                lines.append("⚠️ Snapshot desatualizado há mais de 3 minutos; nenhum recálculo independente foi feito.")
        except (TypeError, ValueError):
            pass
    if len(snapshots) != 3 or any(not {"SWING", "POSITION"}.issubset(modes) for modes in snapshots.values()):
        lines.append("⚠️ Snapshot incompleto. Aguardando o próximo ciclo para evitar comparar horários diferentes.")
        await u.message.reply_text("\n".join(lines)); return
    for asset in ("SOL", "HYPE", "BTC"):
        modes = snapshots.get(asset, {})
        if not modes:
            lines.append(f"\n🔴 {asset}: sem dados no snapshot."); continue
        for mode in ("SWING", "POSITION"):
            r = modes[mode]
            fast = r["fast"]
            fast_tf = "1m" if mode == "SWING" else "1d"
            decision_tf = "4h" if mode == "SWING" else "1d"
            confirm_tf = "1d" if mode == "SWING" else "1w"
            confirm_ok = (not bool(r.get("bearish_daily"))) if mode == "SWING" else bool(r.get("trend_weekly"))
            decision_ok = not bool(r.get("bearish_4h"))
            checks = [
                (f"EMA9 > EMA21 ({fast_tf})", fast["ema9"] > fast["ema21"]),
                (f"Preço > SMA20 ({fast_tf})", fast["close"] > fast["sma20"]),
                (f"MACD > sinal ({fast_tf})", fast["macd"] > fast["signal"]),
                ((f"Contexto {confirm_tf} não fortemente contrário" if mode == "SWING" else f"Confirmação {confirm_tf} positiva"), confirm_ok),
                (f"Estrutura decisória {decision_tf} não negativa", decision_ok),
                (f"Sem exaustão confirmada ({fast_tf})", not r.get("rsi_exhaustion", False)),
            ]
            lines.append(f"\n{asset} | {mode} ({'1m/4h/1d' if mode == 'SWING' else '1d/1w'}) | {r['score']}/100 | {r['regime']} | {r['strategy']}")
            lines.extend(("🟢 " if ok else "🟡 ") + label for label, ok in checks)
            min_volume = ("informativo; não bloqueia Swing isoladamente" if mode == "SWING" else ("0,75x" if r["strategy"] == "TENDÊNCIA" else ("1,20x" if r["strategy"] == "ROMPIMENTO" else "critério próprio de reversão")))
            lines.append(f"Volume relativo ({fast_tf}): {fast['vol_ratio']:.4f}x | referência: {min_volume}")
            lines.append(f"MACD: {'acima' if fast['macd'] > fast['signal'] else 'abaixo'} do sinal | histograma: {'positivo' if r['momentum'].get('histogram', 0) > 0 else 'negativo'}")
            lines.append("Pontuação por fator: " + " | ".join(f"{k} {v}" for k,v in r["score_parts"][r["strategy"]].items()))
            lines.append("Scores das estratégias: " + " | ".join(f"{k} {v}" for k,v in r["scores"].items()))
            lines.append("Estado da entrada: " + _entry_state(r))
            if r.get("blockers"):
                lines.append("Bloqueios/pendências: " + "; ".join(r["blockers"]))
            elif r.get("eligible") and r.get("score", 0) >= MIN_SCORE:
                lines.append("Bloqueios/pendências: nenhum — setup elegível no scanner; ciclo de execução ainda aplica risco e validações finais.")
            else:
                lines.append("Bloqueios/pendências: score ou condições técnicas insuficientes.")
            if r.get("pre_entry"):
                lines.append("Pré-entrada: " + "; ".join(r.get("pre_entry_reasons", [])))
            if mode == "SWING":
                execution_preview = r.get("execution_preview", {})
                if execution_preview:
                    lines.append(
                        f"Prévia do motor Swing (4h/1d): {execution_preview['score']}/100 | "
                        f"{_entry_state(execution_preview)} | {execution_preview['strategy']}"
                    )
                    if execution_preview.get("blockers"):
                        lines.append("Bloqueios da prévia 4h/1d: " + "; ".join(execution_preview["blockers"]))
                audits = r.get("volume_validation", {})
                for label, key in (("1m", "momentum_1m"), ("4h", "structure_4h"), ("1d", "confirmation_1d")):
                    if key in audits:
                        lines.append(_volume_validation_line(label, audits[key]))
            else:
                audits = r.get("volume_validation", {})
                if "decision_1d" in audits:
                    lines.append(_volume_validation_line("1d Position", audits["decision_1d"]))
    lines.append("\nℹ️ O scanner Swing 1m é alerta de momentum. A prévia 4h/1d reproduz a avaliação técnica usada pelo ciclo de execução; o ciclo ainda aplica risco, saldo, macro e qualidade de execução. Hyperliquid, Binance e Coinbase validam volume separadamente, sem somar volumes ou alterar critérios de entrada.")
    await send_report_chunks(u.message.reply_text, "\n".join(lines))


async def macro(u, c):
    if not await guard(u):
        return
    from .macro import collect, last_snapshot
    from .store import record_macro_events, put
    try:
        previous_snapshot = last_snapshot()
        data = collect(force=False)
        reused_snapshot = previous_snapshot is data
        record_macro_events(data.get("items", []))
        # Mantém o resumo persistido nas chaves já existentes, sem alterar o esquema do banco.
        for key, value in {
            "macro_last_checked_at": data.get("checked_at", ""),
            "macro_risk_state": data.get("risk_state", "INDEFINIDO"),
            "macro_risk_multiplier": data.get("risk_multiplier", 0.0),
            "macro_sources_status": f"{data.get('sources_ok', 0)}/{data.get('sources_total', 5)}",
            "macro_status": data.get("status", "INDEFINIDO"),
            "macro_last_error": " | ".join(data.get("errors", []))[:1000],
        }.items():
            put(key, value)
        lines = [
            "🌐 INTELIGÊNCIA MACROECONÔMICA E GEOPOLÍTICA",
            f"Estado: {data.get('risk_state', 'INDEFINIDO')} | snapshot: {_format_brasilia(data.get('checked_at'))} (Brasília)",
            f"Fontes disponíveis: {data.get('sources_ok', 0)}/{data.get('sources_total', 5)} | status: {data.get('status', 'INDEFINIDO')} | {'snapshot reutilizado' if reused_snapshot else 'nova coleta'}",
            f"Eventos de risco alto: {data.get('high_count', 0)} | moderado: {data.get('moderate_count', 0)}",
            f"Multiplicador de risco: {float(data.get('risk_multiplier', 1.0)):.2f}x (somente reduz o risco-base; nunca aumenta)",
            "\nEstado individual das fontes:",
            *[f"• {name}: {info.get('status', 'INDEFINIDO')} | consulta {_format_brasilia(info.get('checked_at'))} ({_age_label(info.get('checked_at'))}) | itens {info.get('items', 0)}"
              + (f" | timeout connect/read {info['timeout_seconds'].get('connect')}/{info['timeout_seconds'].get('read')}s" if info.get('timeout_seconds') else "")
              + (f" | tentativas {info.get('attempts')}" if info.get('attempts') is not None else "")
              + (f" | circuit breaker {info.get('circuit_breaker')}" if info.get('circuit_breaker') else "")
              + (f" | cooldown restante {info.get('cooldown_remaining_seconds')}s" if info.get('cooldown_remaining_seconds') else "")
              + (f" | timeout transporte connect/read {info['transport_timeout_seconds'].get('connect')}/{info['transport_timeout_seconds'].get('read')}s" if info.get('transport_timeout_seconds') else "")
              + (f" | requests/urllib3 {info['transport_runtime'].get('requests')}/{info['transport_runtime'].get('urllib3')}" if info.get('transport_runtime') else "")
              + (f" | duração tentativa/total {info.get('attempt_duration_seconds')}/{info.get('total_duration_seconds')}s" if info.get('attempt_duration_seconds') is not None else "")
              + (f" | proxy {('sim' if info.get('proxy_configured') else 'não')}" + (f" ({', '.join(info.get('proxy_hosts', []))})" if info.get('proxy_hosts') else "") if info.get('proxy_configured') is not None else "")
              + (f" | cadeia { ' > '.join(x.get('type', '?') for x in info.get('exception_chain', []))}" if info.get('exception_chain') else "")
              + (" | probe DNS/TCP/TLS/HTTP: " + ", ".join(f"{stage}={detail.get('status')}" + (f"/{detail.get('status_code')}" if detail.get('status_code') is not None else "") + (f" ({detail.get('exception_type')}: {detail.get('message')})" if detail.get('status') == 'ERROR' else "") for stage, detail in info.get('connectivity_probe', {}).get('stages', {}).items()) if info.get('connectivity_probe') else "")
              + (f" | exceção transporte {info.get('transport_exception_type')}: {info.get('transport_exception')}" if info.get('transport_exception') else "")
              + (f" | cache da última consulta há {info.get('cache_age_seconds')}s" if info.get('cache_age_seconds') is not None else "")
              + (" | filtro BBC feed/geo/ação/datadas/recentes/selecionadas " + "/".join(str(info.get('filter_counts', {}).get(k, 0)) for k in ("feed_items", "geopolitical_matches", "action_matches", "dated_action_matches", "recent_matches", "selected")) if info.get('filter_counts') else "")
              for name, info in data.get('source_status', {}).items()],
            "\nFontes: Federal Reserve, BLS, BEA e GDELT (primária); BBC World RSS pode aparecer como fallback de contexto, sem substituir a cobertura primária.",
            "ℹ️ Notícias e indicadores são contexto; não comprovam causalidade nem geram sinais de compra.",
        ]
        if data.get("errors"):
            lines.append("\nFontes com falha: " + " | ".join(data["errors"][:4]))
        for item in data.get("items", [])[:12]:
            detail = f"\n[{item['severity']}] RELEVANTE AO MERCADO | {item['category']} — {item['title']}"
            if item.get("summary"):
                detail += f"\nDetalhe: {item['summary']}"
            detail += f"\nFonte: {item['source']} | {item['url']}"
            lines.append(detail)
        if not data.get("items"):
            lines.append("\nNenhum evento relevante retornado nesta coleta.")
        await send_report_chunks(u.message.reply_text, "\n".join(lines))
    except Exception as exc:
        logger.exception("Falha no relatório macroeconômico.")
        await u.message.reply_text(f"Inteligência macro indisponível: {type(exc).__name__}: {exc}")


async def noticias(u, c):
    if not await guard(u):
        return
    from .store import recent_macro_events
    rows = recent_macro_events(15)
    if not rows:
        await u.message.reply_text("📰 HISTÓRICO MACRO — ainda não há eventos registrados. Execute /macro para consultar as fontes.")
        return
    lines = ["📰 HISTÓRICO DE NOTÍCIAS MACRO E GEOPOLÍTICAS", "Eventos únicos registrados pelo DomBot:"]
    for row in rows:
        lines.append(f"\n[{row['severity']}] {row['category']} — {row['title']}\nFonte: {row['source']} | detectado: {_format_brasilia(row['first_seen_at'])}\n{row['url']}")
    await send_report_chunks(u.message.reply_text, "\n".join(lines))


async def desempenho(u, c):
    if not await guard(u): return
    try:
        p = prices()
        realized, unrealized = performance(p)
        rows = history(500)
        sells = [r for r in rows if str(r["side"]).upper() == "SELL"]
        stats = score_statistics()
        mode_pnl = strategy_performance(p)
        wallet_net_proceeds, wallet_fees = wallet_liquidation_summary()
        wallet_realized_pnl, wallet_cost_basis = wallet_realized_pnl_summary()
        lines = ["📊 DESEMPENHO PAPER", portfolio(p),
                 f"P&L realizado: US$ {realized:,.2f}",
                 f"P&L não realizado estimado: US$ {unrealized:,.2f}",
                 f"Execuções de saída: {len(sells)} | posições abertas: {len(open_positions())}",
                 "📈 RESULTADO POR ESTRATÉGIA",
                 f"SWING TRADE — realizado US$ {mode_pnl['SWING']['realized']:,.2f} | não realizado US$ {mode_pnl['SWING']['unrealized']:,.2f}",
                 f"POSITION TRADE — realizado US$ {mode_pnl['POSITION']['realized']:,.2f} | não realizado US$ {mode_pnl['POSITION']['unrealized']:,.2f}",
                 f"CARTEIRA INICIAL — custo médio HYPE US$ 37.89 | P&L realizado de liquidações US$ {wallet_realized_pnl:,.2f} | custo baixado US$ {wallet_cost_basis:,.2f}",
                 f"LIQUIDAÇÕES DA CARTEIRA INICIAL (fora do P&L das estratégias) — líquido US$ {wallet_net_proceeds:,.2f} | taxas US$ {wallet_fees:,.2f}",
                 "📈 EVOLUÇÃO DAS OPORTUNIDADES — amostras registradas por estratégia"]
        for asset in ("SOL", "HYPE", "BTC"):
            item = stats.get(asset)
            if item:
                lines.append(f"{asset}: {item['samples']} amostras totais | pico {item['peak']}/100 | >=60: {item['near_entry']} | >={MIN_SCORE}: {item['threshold_hits']} | elegíveis: {item['eligible_samples']}")
                for mode in ("SWING", "POSITION"):
                    detail = item.get("by_mode", {}).get(mode)
                    if detail:
                        label = "SWING TRADE" if mode == "SWING" else "POSITION TRADE"
                        lines.append(f"  {label}: {detail['samples']} amostras | pico {detail['peak']}/100 | >={MIN_SCORE}: {detail['threshold_hits']} | elegíveis: {detail['eligible_samples']}")
            else:
                lines.append(f"{asset}: aguardando primeiras amostras do ciclo automático.")
        if len(sells) < 10:
            lines.append("Amostra de operações ainda insuficiente para métricas estatísticas confiáveis.")
        await u.message.reply_text("\n".join(lines))
    except Exception as exc:
        await u.message.reply_text(f"Não foi possível calcular desempenho: {type(exc).__name__}: {exc}")


async def evolucao(u, c):
    if not await guard(u): return
    lines = ["📉 EVOLUÇÃO DOS SCORES — DOMBOT", "Histórico de avaliações por candles fechados de 4h e 1d."]
    for asset in ("SOL", "HYPE", "BTC"):
        rows = list(reversed(score_history(asset, 8)))
        if not rows:
            lines.append(f"\n{asset}: aguardando registros automáticos.")
            continue
        scores = [int(row["score"]) for row in rows]
        delta = scores[-1] - scores[0] if len(scores) > 1 else 0
        direction = "↗️" if delta > 0 else ("↘️" if delta < 0 else "➡️")
        lines.append(f"\n{asset} {direction} variação {delta:+d} pontos | pico {max(scores)}")
        lines.append(" → ".join(str(value) for value in scores))
        last = rows[-1]
        lines.append(f"Atual: {last['score']}/100 | {last['strategy']} | {last['regime']} | {'pré-entrada' if last['pre_entry'] else ('elegível' if last['eligible'] else 'observação')}")
    lines.append("\n🧭 TRANSIÇÕES DO CICLO DE VIDA")
    for asset in ("SOL", "HYPE", "BTC"):
        events = list(reversed(opportunity_events(asset, 5)))
        if events:
            lines.append(asset + ": " + " → ".join(f"{row['status']} ({row['score']})" for row in events))
        else:
            lines.append(asset + ": aguardando transições registradas.")
    lines.append("\nℹ️ Os registros são gravados pelo ciclo automático. Scores são heurísticos, não probabilidades de lucro.")
    await u.message.reply_text("\n".join(lines))


async def correlacao(u, c):
    if not await guard(u): return
    frames, errors = market_snapshot(interval="15m", limit=100)
    if errors or len(frames) != 3:
        await u.message.reply_text("Correlação indisponível: " + "; ".join(f"{a}: {e}" for a,e in errors.items())); return
    import pandas as pd
    returns = pd.DataFrame({a: frames[a].close.pct_change() for a in ("SOL", "HYPE", "BTC")}).dropna()
    corr = returns.tail(96).corr()
    lines = ["🔗 CORRELAÇÃO — RETORNOS 15m", "Janela: até 96 intervalos recentes"]
    for a,b in (("SOL","HYPE"),("SOL","BTC"),("HYPE","BTC")):
        lines.append(f"{a}/{b}: {corr.loc[a,b]:+.3f}")
    lines.append("ℹ️ Correlação é variável e não representa proteção garantida. Use como alerta de risco conjunto.")
    await u.message.reply_text("\n".join(lines))


async def backtest(u, c):
    if not await guard(u):
        return
    await u.message.reply_text(
        "🧪 BACKTEST WALK-FORWARD iniciado.\n"
        "Validando candles e simulando operações PAPER; isso pode levar alguns minutos."
    )
    try:
        import asyncio
        from .market import candles, ASSETS, source_health
        from .strategy import resample_1w
        from .backtest import walk_forward

        def run():
            f4h, f1d, f1w = {}, {}, {}
            for asset in ASSETS:
                f4h[asset] = candles(asset, "4h", 500, backtest_consensus=True)
                f1d[asset] = candles(asset, "1d", 600, backtest_consensus=True)
                f1w[asset] = resample_1w(f1d[asset])
            return walk_forward(f4h, f1d, f1w), source_health()

        report, validation_health = await asyncio.to_thread(run)
        lines = [
            "🧪 DOMBOT — BACKTEST WALK-FORWARD",
            "🧪 Ambiente: PAPER | Sem look-ahead | Entradas no candle seguinte",
            "🛡️ Swing (4h/1d) + Position (1d/1w) | Day Trade desativado | Stop prioritário | Taxa: 10 bps + slippage: 10 bps por lado",
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "1. INTEGRIDADE HISTÓRICA",
            "━━━━━━━━━━━━━━━━━━━━",
        ]
        for key, state in sorted(validation_health.items()):
            quarantined = state.get("quarantined_count", len(state.get("quarantined_candles", [])))
            coverage = state.get("historical_coverage_pct")
            coverage_text = f"{float(coverage):.2f}%" if coverage is not None else "N/D"
            latest = float(state.get("latest_divergence_pct", 0))
            if state.get("status") == "OK":
                lines.append(
                    f"🟢 {key} — OK | cobertura {coverage_text} | quarentena {quarantined} | "
                    f"divergência atual {latest:.3f}%"
                )
            elif state.get("status") == "OK_WITH_THIRD_SOURCE_REPAIR":
                repairs = state.get("repaired_candles", [])
                lines.append(
                    f"🟡 {key} — CONSENSO 3 FONTES | {len(repairs)} candles reparados "
                    f"somente no backtest | cobertura {coverage_text}"
                )
                for item in repairs:
                    lines.append(
                        f"   • {_format_brasilia(item.get('time'), '%d/%m %H:%M')} BRT | "
                        f"HL/Binance {item['hyperliquid_vs_binance_ohlc_pct']:.3f}% | "
                        f"Binance/Coinbase {item['binance_vs_coinbase_ohlc_pct']:.3f}%"
                    )
            else:
                lines.append(f"🔴 {key} — {state.get('status', 'BLOQUEADO')}")

        def pf_text(value):
            return "∞" if value == float("inf") else f"{value:.2f}"

        def append_group_section(lines, title, groups, min_groups=1):
            populated = [item for item in groups if item.get("trades", 0)]
            if not populated:
                lines.append(f"   • {title}: amostra insuficiente")
                return
            lines.append(f"   • {title}:")
            for item in populated:
                lines.append(
                    f"      {item['group']}: {item['trades']} op. | "
                    f"acerto {item['win_rate_pct']:.0f}% | PF {pf_text(item['profit_factor'])} | "
                    f"P&L/un. ${item['net_pnl_per_unit']:.4f}"
                )

        portfolio_stats = report.get("_PORTFOLIO", {})
        parity = report.get("_PARITY", {})
        lines += [
            "", "━━━━━━━━━━━━━━━━━━━━", "2. PARIDADE DOS PARÂMETROS", "━━━━━━━━━━━━━━━━━━━━",
            f"Score mínimo: {parity.get('score_minimum', 'N/D')} | stop inicial: {parity.get('stop_atr_multiple', 'N/D')} ATR",
            f"Parcial: {parity.get('partial_fraction', 0):.0%} em +{parity.get('partial_at_r', 0)}R | trailing: {parity.get('trailing_atr_multiple', 0)} ATR após +{parity.get('trailing_start_r', 0)}R",
            f"Taxa: {parity.get('fee_bps_per_side', 0):.0f} bps/lado | slippage: {parity.get('slippage_bps_per_side', 0):.0f} bps/lado",
            "Macro histórico: não reaplicado sem snapshots históricos (o macro atual não é projetado para o passado).",
        ]
        for asset, timeframes in parity.get("latest_candles", {}).items():
            lines.append(f"Últimos candles {asset}: 4h {timeframes.get('4h', 'N/D')} | 1d {timeframes.get('1d', 'N/D')} | 1w {timeframes.get('1w', 'N/D')}")

        for asset, modes in report.items():
            if asset.startswith("_"):
                continue
            lines += ["", "━━━━━━━━━━━━━━━━━━━━", f"3. RESULTADOS — {asset}", "━━━━━━━━━━━━━━━━━━━━"]
            for mode, label in (("SWING", "SWING TRADE"), ("POSITION", "POSITION TRADE")):
                stats = modes[mode]
                lines.append(f"📌 {label}")
                if not stats["trades"] and not stats.get("open_trades", 0):
                    lines.append("   Sem operações no período.")
                else:
                    lines.append(
                        f"   Operações encerradas: {stats['trades']} | acerto: {stats['win_rate_pct']:.1f}% | "
                        f"PF: {pf_text(stats['profit_factor'])}"
                    )
                    if stats.get("open_trades", 0):
                        lines.append(
                            f"   Posições abertas ao fim da amostra: {stats['open_trades']} | "
                            f"P&L não realizado/un.: ${stats.get('open_unrealized_pnl_per_unit', 0.0):.4f} "
                            "(excluídas das métricas de trades encerrados)"
                        )
                    lines.append(
                        f"   P&L/unidade: ${stats['net_pnl_per_unit']:.4f} | "
                        f"DD máx./unidade: ${stats['max_drawdown_per_unit']:.4f}"
                    )
                    lines.append(
                        f"   Resultado normalizado: {stats['net_r']:.2f}R | "
                        f"média {stats['avg_r']:.2f}R/op. | DD máx. {stats['max_drawdown_r']:.2f}R"
                    )
                    lines.append(
                        f"   Excursões médias: MFE {stats['avg_mfe_r']:.2f}R | "
                        f"MAE {stats['avg_mae_r']:.2f}R | stop inicial {stats['avg_stop_distance_atr']:.2f} ATR"
                    )
                    lines.append(
                        f"   Tempo médio até MFE/MAE: {stats['avg_bars_to_mfe']:.1f}/{stats['avg_bars_to_mae']:.1f} candles | "
                        f"MFE capturado: {stats['avg_profit_capture_pct_of_mfe']:.1f}% | "
                        f"giveback médio: {stats.get('avg_mfe_giveback_pct', 0.0):.1f}%"
                    )
                    audit_rows = stats.get("trades_detail", [])[-3:]
                    if audit_rows:
                        lines.append("   🔬 AUDITORIA DAS 3 OPERAÇÕES MAIS RECENTES:")
                        for trade in audit_rows:
                            lines.append(
                                f"      {trade.get('entry_time', 'N/D')} → {trade.get('exit_time', 'N/D')} | "
                                f"entrada ${trade.get('entry', 0.0):.4f} | saída ${trade.get('exit', 0.0):.4f} | "
                                f"MFE ${trade.get('mfe_price', 0.0):.4f} ({trade.get('mfe_r', 0.0):.2f}R) | "
                                f"MAE ${trade.get('mae_price', 0.0):.4f} ({trade.get('mae_r', 0.0):.2f}R) | "
                                f"P&L/un. ${trade.get('pnl_per_unit', 0.0):.4f} | "
                                f"captura {trade.get('profit_capture_pct_of_mfe', 0.0):.1f}% | "
                                f"giveback {trade.get('mfe_giveback_pct', 0.0):.1f}% | {trade.get('reason', 'N/D')}"
                            )
                    scenarios = stats.get("exit_scenarios", {})
                    if scenarios:
                        lines.append("   🧪 Saídas alternativas (contrafactuais, posição integral, stop inicial): " +
                            " | ".join(f"{k}: P&L/un. ${v['net_pnl_per_unit']:.4f}, PF {pf_text(v['profit_factor'])}"
                                       for k, v in scenarios.items()))
                    lines.append(
                        f"   Parciais: {stats['partial_trades']} | "
                        f"atualizações trailing: {stats['trailing_updates']}"
                    )
                diagnostics = modes.get("trade_diagnostics", {}).get(mode, {})
                if stats["trades"] and diagnostics:
                    lines.append("   🔎 DIAGNÓSTICO DAS ENTRADAS")
                    append_group_section(lines, "Faixa de score", diagnostics.get("score", []))
                    append_group_section(lines, "RSI", diagnostics.get("rsi", []))
                    append_group_section(lines, "Regime", diagnostics.get("regime", []))
                    append_group_section(lines, "Tipo de setup", diagnostics.get("setup", []))
                    append_group_section(lines, "Motivo de saída", diagnostics.get("exit_reason", []))
                    append_group_section(lines, "Horário BRT", diagnostics.get("entry_hour_brt", []))
                    append_group_section(lines, "ATR %", diagnostics.get("atr_pct", []))
                    append_group_section(lines, "Volume", diagnostics.get("volume_ratio", []))
                    append_group_section(lines, "Distância inicial do stop", diagnostics.get("stop_distance_atr", []))
                    append_group_section(lines, "MFE — excursão favorável", diagnostics.get("mfe_r", []))
                    append_group_section(lines, "MAE — excursão adversa", diagnostics.get("mae_r", []))
                    rsi_test = diagnostics.get("rsi_penalty_test", {})
                    if rsi_test:
                        kept, excluded = rsi_test.get("retained", {}), rsi_test.get("excluded", {})
                        lines.append(
                            "   🧪 TESTE CONTRAFACTUAL RSI >= 70 (não aplicado): "
                            f"mantidas {kept.get('trades', 0)} op. | "
                            f"P&L/un. ${kept.get('net_pnl_per_unit', 0.0):.4f} | "
                            f"PF {pf_text(kept.get('profit_factor', 0.0))} | "
                            f"excluídas {excluded.get('trades', 0)} op. | "
                            f"P&L/un. ${excluded.get('net_pnl_per_unit', 0.0):.4f}"
                        )
                diag = modes.get("diagnostics", {}).get(mode, {})
                if diag.get("evaluation_errors") or diag.get("management_errors"):
                    lines.append(
                        f"   ⚠️ Erros: avaliação {diag.get('evaluation_errors', 0)} | "
                        f"gestão {diag.get('management_errors', 0)} | "
                        f"último: {diag.get('last_evaluation_error') or diag.get('last_management_error', 'N/D')}"
                    )

        lines += [
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "4. SIMULAÇÃO DE CARTEIRA COMPARTILHADA",
            "━━━━━━━━━━━━━━━━━━━━",
            f"Patrimônio inicial a mercado: ${portfolio_stats.get('starting_equity', 0.0):,.2f}",
            f"Patrimônio final a mercado: ${portfolio_stats.get('ending_equity', 0.0):,.2f}",
            f"P&L realizado das operações: ${portfolio_stats.get('realized_pnl', 0.0):,.2f} | "
            f"P&L não realizado das posições: ${portfolio_stats.get('unrealized_pnl', 0.0):,.2f}",
            f"Variação a mercado do inventário inicial: ${portfolio_stats.get('inventory_market_change', 0.0):,.2f}",
            f"Variação patrimonial total: {portfolio_stats.get('return_pct', 0.0):+.2f}% | "
            f"resíduo de reconciliação: ${portfolio_stats.get('reconciliation_residual', 0.0):,.6f}",
            "Inventário inicial (quantidade × primeiro candle cronológico): " + "; ".join(
                f"{asset}: {item.get('quantity', 0):g} × ${item.get('price', 0):,.4f} "
                f"= ${item.get('market_value', 0):,.2f} ({item.get('time') or 'sem timestamp'})"
                for asset, item in portfolio_stats.get('initial_inventory_marks', {}).items()
                if item.get('quantity', 0)
            ),
            "Custo histórico conhecido do HYPE inicial: " + (
                f"${portfolio_stats.get('initial_inventory_cost_basis', {}).get('HYPE'):,.4f}"
                if portfolio_stats.get('initial_inventory_cost_basis', {}).get('HYPE') is not None else "N/D"
            ),
            f"Patrimônio inicial pelo custo histórico conhecido: ${portfolio_stats.get('initial_cash', 0.0) + sum(v for v in portfolio_stats.get('initial_inventory_cost_basis', {}).values() if v is not None):,.2f}",
            f"Operações aceitas: {portfolio_stats.get('accepted_trades', 0)} | "
            f"rejeitadas por caixa/limites: {portfolio_stats.get('rejected_trades', 0)} | "
            f"abertas no fim: {portfolio_stats.get('open_at_end', 0)}",
            f"⚙️ Parâmetros replay: risco {portfolio_stats.get('risk_fraction', 0):.1%} | alocação {portfolio_stats.get('allocation_fraction', 0):.1%} | posições máx. {portfolio_stats.get('max_positions', 0)} | limite agregado {portfolio_stats.get('aggregate_risk_limit', 'N/D')}",
            f"🌐 Macro histórico: {portfolio_stats.get('macro_replay', 'N/D')}.",
            "⚠️ " + portfolio_stats.get("assumptions", "Premissas indisponíveis."),
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "5. MÉTRICAS DE EXCURSÃO E RISCO",
            "━━━━━━━━━━━━━━━━━━━━",
            "• MFE/MAE medidos em preço, percentual e múltiplos do risco inicial (R).",
            "• Resultado em R usa P&L líquido por unidade dividido pelo risco inicial por unidade.",
            "• Distância do stop expressa em ATR no momento da entrada.",
            "• Teste RSI >= 70 é contrafactual e não altera sinais nem operações.",
            "",
            "━━━━━━━━━━━━━━━━━━━━",
            "6. REGRAS DA SIMULAÇÃO",
            "━━━━━━━━━━━━━━━━━━━━",
            "• Parcial: 35% em +1R; stop no breakeven após parcial.",
            "• Trailing ATR após +1,5R; stop tem prioridade no candle.",
            "• Swing Trade: decisão em 4h com confirmação diária (1d).",
            "• Position Trade: decisão em 1d com confirmação semanal (1w) de semanas completas.",
            "• Day Trade não participa do backtest nem da execução operacional.",
            "• Captura do MFE limitada a 0–100% do MFE positivo retido; operações negativas registram captura zero e giveback separado.",
            "",
            "⚠️ Métricas em R são normalizadas por operação, não retorno da carteira.",
            "P&L/unidade permanece informativo e não deve ser comparado diretamente entre ativos.",
            "A carteira compartilhada é uma aproximação: sinais de cada ativo/estratégia são gerados "
            "independentemente; inventário inicial é marcado a mercado e mantido como reserva, "
            "sem vendas discricionárias simuladas. Patrimônio marcado a mercado nos eventos do replay. "
            "Amostras pequenas não permitem conclusões estatísticas.",
        ]
        await send_report_chunks(u.message.reply_text, "\n".join(lines))
    except Exception as exc:
        logger.exception("Backtest walk-forward falhou")
        diagnostic = (
            f"⚠️ BACKTEST NÃO CONCLUÍDO\n{type(exc).__name__}: {exc}\n\n"
            "Nenhuma métrica foi inventada; verifique a integridade dos dados."
        )
        await send_report_chunks(u.message.reply_text, diagnostic)


async def send_report_chunks(send, text):
    for chunk in _split_telegram(text):
        await send(chunk)

async def start(u,c):
    if not await guard(u): return
    from .store import put
    put("chat_id",u.effective_chat.id)
    await u.message.reply_text("🤖 DOMBOT INTELLIGENCE\n🧪 Modo PAPER ativo — nenhuma ordem real é enviada.\nDigite /status para consultar a carteira ou /relatorio para receber o relatório completo.")
async def status(u,c):
    if await guard(u): await u.message.reply_text(("⏸️ DOMBOT PAUSADO\n" if paused() else "🟢 DOMBOT ATIVO\n")+"\n"+portfolio())
async def carteira(u,c):
    if await guard(u): await u.message.reply_text("💼 CARTEIRA — DOMBOT\n"+portfolio())
async def mercado(u,c):
    if not await guard(u): return
    import json
    from .store import get
    lines = ["📈 MERCADO — ÚLTIMA LEITURA VALIDADA (INTERVALO DE 1 MINUTO)"]
    last_read = get("minute_monitor_last_at", "")
    lines.append(f"🕒 Última consulta do monitor: {_format_brasilia(last_read)}" if last_read else "🕒 Monitor de 1 minuto ainda não realizou a primeira leitura.")
    for asset in ("SOL", "HYPE", "BTC"):
        try:
            data = json.loads(get(f"minute_market_{asset}", "{}"))
            if data.get("status") not in {"OK", "OK_WITH_FALLBACK"} or not data.get("price"):
                lines.append(f"🔴 {asset}: leitura indisponível — {data.get('error', 'aguardando próxima consulta')}.")
                continue
            stamp = datetime.fromisoformat(str(data.get("read_at", "")).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=__import__('datetime').timezone.utc)
            age_seconds = max(0, int((datetime.now(__import__('datetime').timezone.utc) - stamp.astimezone(__import__('datetime').timezone.utc)).total_seconds()))
            if age_seconds > PRICE_SNAPSHOT_MAX_AGE_SECONDS:
                lines.append(f"🟠 {asset}: cotação vencida ({age_seconds}s); aguardando nova validação 1m.")
                continue
            change = float(data.get("change_1m_pct", 0.0))
            icon = "🟢" if change > 0 else ("🔴" if change < 0 else "⚪")
            source = f"{data.get('analysis_source', 'fonte?')} + {data.get('validation_source', 'validação?')}"
            if data.get("failed_source"):
                source += f" | contingência: {data.get('fallback_source') or 'não informada'} (falha {data.get('failed_source')})"
            lines.append(
                f"{icon} {asset}: US$ {float(data['price']):,.6f} | variação 1m {change:+.3f}%\n"
                f"   Máx./mín. candle: US$ {float(data.get('high', data['price'])):,.6f} / US$ {float(data.get('low', data['price'])):,.6f}\n"
                f"   Candle fechado: {_format_brasilia(data.get('candle_at'))} | leitura: {_format_brasilia(data.get('read_at'))}\n"
                f"   Fontes: {source} | status: {data.get('status', 'OK')} | idade: {age_seconds}s"
            )
        except Exception as exc:
            lines.append(f"🔴 {asset}: leitura indisponível ({type(exc).__name__}: {exc}).")
    lines.append("ℹ️ Preços baseados no último candle de 1 minuto fechado e validado. Estratégias e novas entradas continuam condicionadas aos candles Swing/Position fechados; PAPER somente.")
    await u.message.reply_text("\n".join(lines))
async def operacoes(u,c):
    if not await guard(u): return
    rows=history(); await u.message.reply_text("🧾 HISTÓRICO DE OPERAÇÕES\n\n"+"\n\n".join(f"{'🟢' if r['side']=='BUY' else '🔴'} #{r['id']} {r['side']} {r['qty']:.5f} {r['symbol']} @ US$ {r['price']:.4f} [{r['status']}]\n🧠 Racional: {r['rationale']}" for r in rows) if rows else "🧾 HISTÓRICO DE OPERAÇÕES\nℹ️ Nenhuma operação registrada.")
async def resultado(u,c):
    if not await guard(u): return
    p = prices()
    realized, unrealized = performance(p)
    await u.message.reply_text(
        "📊 RESULTADO DO DOMBOT\n" + portfolio(prices_snapshot=p) + f"\n{'🟢' if realized >= 0 else '🔴'} P&L realizado: US$ {realized:,.2f}"
        + f"\n{'🟢' if unrealized >= 0 else '🔴'} P&L não realizado estimado: US$ {unrealized:,.2f}"
        + "\n🧾 Registros históricos: " + str(len(history(500)))
    )
async def risco(u,c):
    if not await guard(u): return
    from .config import RISK, RISK_SOURCE, MAX_POS, RR, MAX_ALLOCATION
    positions = open_positions()
    marks = prices()
    total_equity = equity(marks)
    aggregate_stop_risk = 0.0
    for pos in positions:
        qty = float(pos["qty"])
        entry = float(pos["entry_price"])
        stop = float(pos["stop"])
        fee_remaining = float(pos["entry_fee_remaining"])
        aggregate_stop_risk += max(0.0, (entry - stop) * qty + fee_remaining + qty * stop * FEE)
    aggregate_pct = aggregate_stop_risk / total_equity * 100 if total_equity > 0 else 0.0
    await u.message.reply_text(
        f"🛡️ PERFIL DE RISCO — MODERADO-AGRESSIVO\n🎯 Risco planejado máximo: {RISK:.1%} por operação | origem: {RISK_SOURCE} | "
        f"alocação máxima {MAX_ALLOCATION:.0%} do patrimônio por operação | até {MAX_POS} posições | "
        f"RR mínimo {RR:.1f}:1 | spot sem alavancagem; PAPER somente Swing (decisão 4h/confirmação 1d; alerta 1m) + Position (1d/1w). Day Trade desativado.\n"
        f"\n📌 Posições abertas: {len(positions)}.\n📉 Risco agregado estimado até os stops (informativo): US$ {aggregate_stop_risk:,.2f} ({aggregate_pct:.2f}% do patrimônio). Limite agregado: DESATIVADO. O dimensionamento continua limitado pelo risco individual, alocação por operação, caixa disponível, correlação, ajuste macro e máximo de posições.\n"
        f"💵 Carteira inicial PAPER 2.11.0: US$ 500 + 19,08 HYPE (custo médio US$ 37,89); SOL e BTC iniciam zerados.\n🔓 SOL, HYPE e BTC podem ser comprados e vendidos pela estratégia."
    )
async def pausar(u,c):
    if await guard(u): set_paused(True); await u.message.reply_text("⏸️ Novas entradas pausadas. O monitoramento de stops permanece ativo.")
async def retomar(u,c):
    if await guard(u): set_paused(False); await u.message.reply_text("🟢 DomBot retomado. Novas entradas liberadas conforme os critérios da estratégia.")

async def monitor(c):
    """Serialize scheduled engine runs and always release the in-process lock."""
    from .store import put
    if not _ENGINE_MONITOR_LOCK.acquire(blocking=False):
        put("last_cycle_status", "SKIPPED_OVERLAP")
        put("last_cycle_skipped_at", datetime.now(_timezone()).isoformat())
        logger.warning("Ciclo estratégico ignorado: execução anterior ainda está ativa.")
        return
    try:
        await _monitor_locked(c)
    finally:
        _ENGINE_MONITOR_LOCK.release()


async def _monitor_locked(c):
    """Executa o ciclo PAPER sem depender do chat e registra saúde real do ciclo."""
    from .store import put, score_history, score_statistics
    chat = ""
    started = datetime.now(_timezone())
    started_at = started.isoformat()
    try:
        put("last_cycle_started_at", started_at)
        put("last_cycle_status", "EM_EXECUCAO")
        put("last_cycle_count", int(get("last_cycle_count", "0") or 0) + 1)
        chat = get("chat_id")
        before_stats = score_statistics()
        before_samples = sum(int(item.get("samples") or 0) for item in before_stats.values())
        msgs = cycle()
        after_stats = score_statistics()
        after_samples = sum(int(item.get("samples") or 0) for item in after_stats.values())
        snapshots_added = max(0, after_samples - before_samples)
        latest = score_history(None, 1)
        finished = datetime.now(_timezone())
        degraded_markers = (
            "dados 4h indisponíveis", "dados 1d indisponíveis",
            "confirmação semanal indisponível", "avaliação swing/position indisponível",
            "dados defasados", "dados inválidos",
        )
        degraded = any(any(marker in str(msg).lower() for marker in degraded_markers) for msg in msgs)
        status = "DEGRADADO" if degraded else ("SEM SNAPSHOT" if not latest else "OK")
        put("last_cycle_at", finished.isoformat())
        put("last_cycle_started_at", started_at)
        put("last_cycle_duration_seconds", f"{(finished-started).total_seconds():.2f}")
        put("last_cycle_status", status)
        put("last_cycle_snapshot_count", snapshots_added)
        put("last_snapshot_at", str(latest[0]["ts"]) if latest else "")
        logger.info(
            "Ciclo automático PAPER concluído: status=%s duração=%.2fs snapshots_novos=%s chat_registrado=%s.",
            status, (finished-started).total_seconds(), snapshots_added, bool(chat)
        )
        if degraded:
            logger.warning("Ciclo PAPER concluído com dados/avaliações incompletos: %s", " | ".join(msgs))
    except Exception as e:
        finished = datetime.now(_timezone())
        put("last_cycle_at", finished.isoformat())
        put("last_cycle_started_at", started_at)
        put("last_cycle_duration_seconds", f"{(finished-started).total_seconds():.2f}")
        put("last_cycle_status", f"ERRO: {type(e).__name__}: {e}")
        put("last_cycle_snapshot_count", 0)
        logger.exception("Falha no ciclo automático PAPER.")
        if chat:
            try:
                await c.bot.send_message(chat_id=int(chat), text=f"Falha no monitoramento PAPER: {type(e).__name__}: {e}")
            except Exception:
                logger.exception("Falha também ao notificar erro no Telegram.")
        return

    # Falha de entrega no Telegram não invalida um ciclo de mercado concluído.
    if chat and any(str(msg).startswith(("COMPRA", "FECHAMENTO", "REALIZAÇÃO PARCIAL", "TRAILING STOP")) for msg in msgs):
        try:
            await c.bot.send_message(chat_id=int(chat), text="\n".join(msgs))
        except Exception:
            logger.exception("Ciclo PAPER concluído, mas falhou o envio da notificação Telegram.")


async def global_market(u, c):
    """Read-only CoinGecko/CoinMarketCap audit; never feeds strategy decisions."""
    if not await guard(u):
        return
    from .global_market import collect_global_market, format_global_market
    try:
        snapshot = await asyncio.to_thread(collect_global_market, force=True)
        await send_report_chunks(u.message.reply_text, format_global_market(snapshot))
    except Exception as exc:
        logger.exception("Falha no comando de auditoria global")
        await u.message.reply_text(f"⚠️ Auditoria global não concluída: {type(exc).__name__}: {exc}")


async def global_market_monitor(c):
    """Scheduled read-only market-data audit, isolated from the strategy engine."""
    try:
        from .global_market import collect_global_market
        snapshot = await asyncio.to_thread(collect_global_market, force=False)
        logger.info("Auditoria global concluída: status=%s fontes=%s/2.", snapshot.get("status"), snapshot.get("providers_ok"))
    except Exception:
        logger.exception("Falha no agendamento da auditoria global; motor estratégico não afetado.")


async def saude(u, c):
    """Diagnóstico operacional, incluindo execução do motor e snapshots."""
    if not await guard(u):
        return
    four_hour, four_errors = market_snapshot(interval="4h", limit=250)
    daily, daily_errors = market_snapshot(interval="1d", limit=600)
    from .strategy import resample_1w
    lines = ["🩺 SAÚDE OPERACIONAL — DOMBOT", f"🧩 Versão: {APP_VERSION} | build: {BUILD_COMMIT[:12] if BUILD_COMMIT != 'unknown' else 'não informado'} | processo: {PROCESS_ID}", "🧪 Ambiente: PAPER | Swing + Position | Day Trade desativado", f"📡 Fontes paralelas: {MARKET_PROVIDER}"]
    try:
        hl_pairs = spot_market_map()
        bn_pairs = binance_market_map()
        lines.append("🔎 Hyperliquid: " + " | ".join(f"{a}: {hl_pairs[a]}" for a in ("SOL", "HYPE", "BTC")))
        lines.append("🔎 Binance: " + " | ".join(f"{a}: {bn_pairs[a]}" for a in ("SOL", "HYPE", "BTC")))
        lines.append("🔎 Coinbase (contingência automática): " + " | ".join(
            f"{a}: {COINBASE_PRODUCTS[a]}" for a in ("SOL", "HYPE", "BTC")))
    except Exception as exc:
        lines.append(f"⚠️ Metadata de uma das fontes indisponível: {type(exc).__name__}: {exc}")
    for asset in ("SOL", "HYPE", "BTC"):
        if asset not in four_hour:
            lines.append(f"🔴 {asset}: 4h FALHA | {four_errors.get(asset, 'sem informação')}")
            continue
        if asset not in daily:
            lines.append(f"🟠 {asset}: 4h OK | 1d FALHA | {daily_errors.get(asset, 'sem informação')}")
            continue
        try:
            weekly = resample_1w(daily[asset])
            w1_status = f"1w OK ({len(weekly)} semanas completas)"
        except Exception as exc:
            w1_status = f"1w FALHA ({type(exc).__name__}: {exc})"
        stamp4 = four_hour[asset].iloc[-1].time
        icon = "🟢" if "FALHA" not in w1_status else "🟠"
        lines.append(
            f"{icon} {asset}: 4h OK ({len(four_hour[asset])} candles) | "
            f"1d OK ({len(daily[asset])} candles) | {w1_status} | "
            f"último candle 4h: {_format_brasilia(stamp4, '%d/%m %H:%M Brasília')} | "
            f"US$ {float(four_hour[asset].iloc[-1].close):,.4f}"
        )
    health = source_health()
    for asset in ("SOL", "HYPE", "BTC"):
        checks = []
        for interval in ("1m", "4h", "1d"):
            item = health.get(f"{asset}_{interval}", {})
            if item.get("status") in {"OK", "OK_WITH_FALLBACK"}:
                source_label = (f" | contingência: {item.get('analysis_source')} + {item.get('validation_source')} "
                                f"(falha em {item.get('failed_source')}: {item.get('failed_source_error', 'erro não detalhado')})"
                                if item.get("status") == "OK_WITH_FALLBACK" else "")
                detail = f"{interval}: máx. {item.get('max_divergence_pct', 0):.3f}% | último {item.get('latest_divergence_pct', 0):.3f}%{source_label}"
                quarantined = item.get("quarantined_candles", [])
                if quarantined:
                    anomaly = quarantined[0]
                    detail += (f" | ⚠️ outlier histórico {anomaly['divergence_pct']:.3f}% em "
                               f"{_format_brasilia(anomaly['time'])}; candle removido da análise")
                checks.append(detail)
            elif item:
                checks.append(f"{interval}: FALHA ({item.get('error', 'sem detalhe')})")
        if checks:
            lines.append(f"🔁 {asset} validação cruzada: " + " | ".join(checks))
    lines.append("ℹ️ Hyperliquid é a fonte primária e Binance valida a série operacional. Se uma delas falhar na consulta, Coinbase é acionada automaticamente; a fonte remanescente e Coinbase precisam concordar dentro de 1,00%. Se ambas as fontes principais falharem, a análise é bloqueada. Toda contingência fica registrada por ativo e intervalo.")
    try:
        from .macro import last_snapshot
        macro_snapshot = last_snapshot()
    except Exception:
        macro_snapshot = None
    if macro_snapshot:
        macro_stamp = macro_snapshot.get("checked_at")
        macro_state = macro_snapshot.get("risk_state", "INDEFINIDO")
        macro_sources = f"{macro_snapshot.get('sources_ok', 0)}/{macro_snapshot.get('sources_total', 5)}"
        macro_status = macro_snapshot.get("status", "INDEFINIDO")
        macro_error = " | ".join(macro_snapshot.get("errors", []))
        lines.append(
            f"🌐 Macro/geopolítica: {macro_state} | fontes {macro_sources} | status {macro_status} | "
            f"snapshot: {_format_brasilia(macro_stamp)} (mesmo snapshot em memória usado por /macro)"
        )
        if macro_error:
            lines.append(f"⚠️ Detalhes de falha macro deste snapshot: {macro_error}")
        source_snapshot = macro_snapshot.get("source_status", {})
        lines.append("📡 Estado individual das fontes macro (mesmo snapshot):")
        for source_name, info in source_snapshot.items():
            detail = (f"• {source_name}: {info.get('status', 'INDEFINIDO')} | consulta "
                      f"{_format_brasilia(info.get('checked_at'))} ({_age_label(info.get('checked_at'))}) | itens {info.get('items', 0)}")
            if info.get("timeout_seconds"):
                detail += f" | timeout connect/read {info['timeout_seconds'].get('connect')}/{info['timeout_seconds'].get('read')}s"
            if info.get("attempts") is not None:
                detail += f" | tentativas {info.get('attempts')}"
            if info.get("transport_timeout_seconds"):
                actual = info["transport_timeout_seconds"]
                detail += f" | timeout transporte connect/read {actual.get('connect')}/{actual.get('read')}s"
            if info.get("transport_runtime"):
                runtime = info["transport_runtime"]
                detail += f" | requests/urllib3 {runtime.get('requests')}/{runtime.get('urllib3')}"
            if info.get("attempt_duration_seconds") is not None:
                detail += f" | duração tentativa/total {info.get('attempt_duration_seconds')}/{info.get('total_duration_seconds')}s"
            if info.get("proxy_configured") is not None:
                detail += f" | proxy {'sim' if info.get('proxy_configured') else 'não'}"
                if info.get("proxy_hosts"):
                    detail += f" ({', '.join(info.get('proxy_hosts', []))})"
            if info.get("exception_chain"):
                detail += " | cadeia " + " > ".join(x.get("type", "?") for x in info.get("exception_chain", []))
            if info.get("connectivity_probe"):
                probe = info["connectivity_probe"]
                stages = ", ".join(f"{stage}={stage_info.get('status')}" + (f"/{stage_info.get('status_code')}" if stage_info.get("status_code") is not None else "") for stage, stage_info in probe.get("stages", {}).items())
                detail += f" | probe independente {probe.get('overall', 'INDEFINIDO')}: {stages}"
            if info.get("filter_counts"):
                counts = info["filter_counts"]
                detail += " | filtro BBC feed/geo/ação/datadas/recentes/selecionadas " + "/".join(str(counts.get(k, 0)) for k in ("feed_items", "geopolitical_matches", "action_matches", "dated_action_matches", "recent_matches", "selected"))
            if info.get("role"):
                detail += f" | função {info.get('role')}"
            if info.get("transport_exception_type"):
                detail += f" | exceção transporte {info.get('transport_exception_type')}: {info.get('transport_exception')}"
            if info.get("cache_age_seconds") is not None:
                detail += f" | última consulta válida há {info.get('cache_age_seconds')}s"
            lines.append(detail)
    else:
        macro_stamp = get("macro_last_checked_at")
        lines.append(
            f"🌐 Macro/geopolítica: {get('macro_risk_state', 'ainda não consultado')} | "
            f"fontes {get('macro_sources_status', '0/5')} | status {get('macro_status', 'não executado')} | "
            f"último estado persistido: {_format_brasilia(macro_stamp) if macro_stamp else 'ainda não consultado'}; "
            "detalhes por fonte aparecerão após a primeira coleta desta sessão."
        )
        macro_error = get("macro_last_error")
        if macro_error:
            lines.append(f"⚠️ Último detalhe de falha macro persistido: {macro_error}")
    try:
        from .global_market import last_global_market_snapshot
        global_snapshot = last_global_market_snapshot()
        if global_snapshot:
            global_age = _age_label(global_snapshot.get("checked_at"))
            lines.append(
                f"🌍 Auditoria global CoinGecko/CMC: {global_snapshot.get('status', 'N/D')} | "
                f"fontes {global_snapshot.get('providers_ok', 0)}/2 | última coleta {global_age} "
                f"(somente informativa; não altera sinais ou risco)"
            )
        else:
            lines.append("🌍 Auditoria global CoinGecko/CMC: ainda sem coleta; monitor independente agendado.")
    except Exception as exc:
        lines.append(f"🌍 Auditoria global CoinGecko/CMC: indisponível ({type(exc).__name__}).")
    latest_snapshot = score_history(None, 1)
    snapshot_stamp = _format_brasilia(latest_snapshot[0]["ts"]) if latest_snapshot else "nenhum"
    minute_stamp = get("minute_monitor_last_at")
    minute_errors = get("minute_monitor_errors")
    actual_opportunity_interval = get("opportunity_monitor_actual_interval_seconds", "")
    actual_opportunity_interval_label = (f"{actual_opportunity_interval}s"
        if str(actual_opportunity_interval).replace(".", "", 1).isdigit() else "ainda não medido")
    last_cycle_raw = get("last_cycle_at")
    last_cycle = _format_brasilia(last_cycle_raw) if last_cycle_raw else "nenhum ciclo registrado"
    cycle_status = get("last_cycle_status") or "ainda não executado nesta versão"
    lines += [
        f"📂 Banco SQLite: {__import__('os').getenv('DB_PATH', './data/dombot.sqlite3')}",
        f"🤖 Estado: {'PAUSADO' if paused() else 'ATIVO'} | posições abertas: {len(open_positions())}/{MAX_POS}",
        f"⚙️ Último ciclo automático: {last_cycle} (Brasília) | resultado: {cycle_status}",
        f"🧭 Motor Swing/Position: {'AGENDADO' if get('engine_scheduler_enabled') == '1' else 'ESTADO NÃO REGISTRADO'} | intervalo: {get('engine_cycle_interval_seconds', str(ENGINE_CYCLE_INTERVAL_SECONDS))}s | ciclos iniciados: {get('last_cycle_count', '0')}",
        f"⏱️ Duração do último ciclo: {get('last_cycle_duration_seconds') or 'indisponível'}s | snapshots novos: {get('last_cycle_snapshot_count') or '0'}",
        f"📈 Último snapshot de score: {snapshot_stamp} (Brasília)",
        f"⏱️ Monitor 1m de preços/stops: {_format_brasilia(minute_stamp) if minute_stamp else 'ainda não executado'} | status: {get('minute_monitor_status', 'PENDENTE')}",
        f"🎯 Ciclo de oportunidades: {_format_brasilia(get('opportunity_monitor_last_at')) if get('opportunity_monitor_last_at') else 'ainda não executado'} | intervalo configurado: {get('opportunity_monitor_interval_seconds', '60')}s | intervalo real anterior: {actual_opportunity_interval_label} | status: {get('opportunity_monitor_status', 'PENDENTE')}",
        f"📊 Avaliações automáticas: {get('opportunity_monitor_snapshots', '0')} snapshots | ativos: {get('opportunity_monitor_assets', '0/3')} | duração: {get('opportunity_monitor_duration_seconds', 'indisponível')}s",
        *( [f"⚠️ Falhas recentes no ciclo de oportunidades: {get('opportunity_monitor_errors')}" ] if get('opportunity_monitor_errors') else [] ),
        *( [f"⚠️ Falhas recentes no monitor 1m: {minute_errors}"] if minute_errors else [] ),
        f"📨 Chat Telegram registrado: {'sim' if get('chat_id') else 'não'} | {'notificações habilitadas' if get('chat_id') else 'ciclo continua rodando; notificações desabilitadas'}",
        "ℹ️ O motor PAPER executa independentemente do registro do chat. O chat é necessário apenas para receber notificações e relatórios agendados."
    ]
    await u.message.reply_text("\n".join(lines))


async def diagnostico_motor(u, c):
    """Explain scheduler and last PAPER strategy-cycle decisions without mutating state."""
    if not await guard(u):
        return
    from .store import score_statistics
    lines = ["🧠 DIAGNÓSTICO DO MOTOR ESTRATÉGICO — PAPER"]
    lines.append(f"Versão: {APP_VERSION} | agendador registrado: {'sim' if get('engine_scheduler_enabled') == '1' else 'não confirmado'}")
    lines.append(f"Intervalo configurado: {get('engine_cycle_interval_seconds', str(ENGINE_CYCLE_INTERVAL_SECONDS))}s (15 minutos)")
    lines.append(f"Ciclos iniciados: {get('last_cycle_count', '0')} | último início: {_format_brasilia(get('last_cycle_started_at')) if get('last_cycle_started_at') else 'nenhum'}")
    lines.append(f"Última conclusão: {_format_brasilia(get('last_cycle_at')) if get('last_cycle_at') else 'nenhuma'} | status: {get('last_cycle_status', 'SEM REGISTRO')} | duração: {get('last_cycle_duration_seconds', 'indisponível')}s | snapshots novos: {get('last_cycle_snapshot_count', '0')}")
    try:
        jobs = c.application.job_queue.get_jobs_by_name("paper_strategy_execution_cycle") if c.application.job_queue else []
        if jobs:
            job = jobs[0]
            next_run = getattr(job, "next_t", None)
            lines.append(f"JobQueue: PRESENTE | próxima execução: {_format_brasilia(next_run) if next_run else 'não informada'} | intervalo: {getattr(job.job, 'interval', ENGINE_CYCLE_INTERVAL_SECONDS)}s")
        else:
            lines.append("JobQueue: AUSENTE — o callback estratégico não está registrado nesta instância.")
    except Exception as exc:
        lines.append(f"JobQueue: consulta indisponível ({type(exc).__name__}: {exc})")
    stats = score_statistics()
    for asset in ("SOL", "HYPE", "BTC"):
        item = stats.get(asset, {})
        modes = item.get("by_mode", {})
        swing = modes.get("SWING", {})
        position = modes.get("POSITION", {})
        lines.append(f"{asset}: snapshots Swing {swing.get('samples', 0)} | Position {position.get('samples', 0)}")
    try:
        evaluations = json.loads(get("engine_last_evaluations", "{}"))
        decisions = json.loads(get("engine_last_decisions", "{}"))
    except Exception:
        evaluations, decisions = {}, {}
    if evaluations:
        lines.append("Últimas avaliações do ciclo:")
        for asset in ("SOL", "HYPE", "BTC"):
            item = evaluations.get(asset, {})
            if item.get("status") != "EVALUATED":
                lines.append(f"• {asset}: {item.get('status', 'SEM DADO')} — {item.get('reason', '')}")
                continue
            lines.append(f"• {asset}: {item.get('strategy_mode')} {item.get('timeframe')} | score {item.get('score')}/100 | elegível: {'sim' if item.get('eligible') else 'não'} | estratégia: {item.get('strategy')} | bloqueios: {'; '.join(item.get('blockers', [])) or 'nenhum informado'}")
    if decisions:
        lines.append("Resultado do fluxo de decisão:")
        for asset in ("SOL", "HYPE", "BTC"):
            item = decisions.get(asset, {})
            lines.append(f"• {asset}: {item.get('status', 'SEM DADO')}" + (f" — {item.get('reason')}" if item.get('reason') else ""))
    lines.append("Scanner de oportunidades: independente, 60s, não abre posições. Motor estratégico: independente, 900s, avalia e pode abrir posições PAPER após todos os controles.")
    lines.append("Nenhuma configuração, saldo ou operação foi alterada por este diagnóstico.")
    await send_report_chunks(u.message.reply_text, "\n".join(lines))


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


async def minute_market_monitor(c):
    """Refresh 1m validated quotes and monitor open PAPER stops/targets."""
    try:
        notes = minute_monitor(run_opportunities=True)
        events = [note for note in notes if note.startswith(("FECHAMENTO PAPER", "REALIZAÇÃO PARCIAL PAPER"))]
        if events:
            from .store import get
            chat = get("chat_id")
            if chat:
                await c.bot.send_message(chat_id=int(chat), text="\n".join(events))
        if notes and len(events) != len(notes):
            logger.info("Monitor 1m: %s", " | ".join(note for note in notes if note not in events))
    except Exception:
        logger.exception("Falha no monitor de mercado/stops de 1 minuto.")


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


async def comandos(u, c):
    """Lista os comandos realmente registrados no bot."""
    if not await guard(u):
        return
    entries = [
        ("/start", "Registra esta conversa para receber notificações e relatórios agendados."),
        ("/comandos", "Exibe esta lista de comandos e suas descrições."),
        ("/status", "Mostra se o motor está ativo ou pausado e resume a carteira."),
        ("/saude", "Verifica fontes de mercado, candles, ciclos automáticos, snapshots e Telegram; horários em Brasília."),
        ("/global", "Consulta a auditoria externa CoinGecko + CoinMarketCap: preço, volume 24h, market cap e divergências; somente informativa."),
        ("/carteira", "Mostra patrimônio estimado, caixa e distribuição dos ativos da carteira PAPER."),
        ("/mercado", "Mostra a última leitura validada de preços, com atualização a cada minuto."),
        ("/oportunidades", "Mostra scores, estratégias dominantes, filtros e bloqueios de entrada para SOL, HYPE e BTC."),
        ("/diagnostico", "Detalha os critérios técnicos aprovados, pendentes e os motivos que impedem uma entrada."),
        ("/diagnostico_motor", "Audita o agendador Swing/Position, ciclos executados e motivos de bloqueio por ativo."),
        ("/estrategia", "Explica as regras, indicadores e gestão da estratégia adaptativa."),
        ("/relatorio", "Gera imediatamente o relatório completo de carteira, desempenho, risco e análise técnica."),
        ("/operacoes", "Lista as operações PAPER registradas no histórico."),
        ("/resultado", "Mostra P&L realizado e não realizado estimado das posições do bot."),
        ("/desempenho", "Apresenta métricas de desempenho e estatísticas das avaliações."),
        ("/evolucao", "Mostra a evolução dos scores e as transições do ciclo de vida das oportunidades."),
        ("/macro", "Consulta FED, inflação, emprego e notícias geopolíticas; mostra o contexto e o ajuste de cautela."),
        ("/noticias", "Mostra o histórico persistente de notícias macroeconômicas e geopolíticas detectadas."),
        ("/correlacao", "Calcula a correlação recente entre os retornos de SOL, HYPE e BTC."),
        ("/risco", "Mostra parâmetros de risco e posições abertas."),
        ("/pausar", "Pausa novas entradas; o monitoramento de posições continua ativo."),
        ("/retomar", "Retoma a avaliação e permite novas entradas quando os critérios forem atendidos."),
        ("/backtest", "Informa a disponibilidade e as limitações da validação histórica da estratégia."),
    ]
    text = [
        "📚 COMANDOS — DOMBOT INTELLIGENCE",
        "🧪 Ambiente PAPER | comandos restritos a usuários autorizados",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    text.extend(f"{command}\n{description}\n" for command, description in entries)
    text.extend(["━━━━━━━━━━━━━━━━━━━━", "ℹ️ O bot não envia ordens reais, não utiliza alavancagem e não abre posições vendidas."])
    await send_report_chunks(u.message.reply_text, "\n".join(text))


def build():
    if not TOKEN or not ALLOWED: raise RuntimeError("Configure TELEGRAM_BOT_TOKEN e TELEGRAM_ALLOWED_USER_IDS.")
    init(); app=Application.builder().token(TOKEN).build()
    handlers={"start":start,"comandos":comandos,"status":status,"carteira":carteira,"mercado":mercado,
              "operacoes":operacoes,"resultado":resultado,"relatorio":relatorio,"saude":saude,"global":global_market,
              "risco":risco,"pausar":pausar,"retomar":retomar,
              "oportunidades":oportunidades,"estrategia":estrategia,"diagnostico":diagnostico,
              "desempenho":desempenho,"evolucao":evolucao,"macro":macro,"noticias":noticias,"diagnostico_motor":diagnostico_motor,
              "correlacao":correlacao,"backtest":backtest}
    for name,fn in handlers.items(): app.add_handler(CommandHandler(name,fn))
    timezone_name = __import__("os").getenv("TIMEZONE", "America/Sao_Paulo")
    try:
        timezone = ZoneInfo(timezone_name)
    except Exception as exc:
        raise RuntimeError(f"TIMEZONE inválido: {timezone_name}") from exc
    if app.job_queue is None:
        raise RuntimeError("JobQueue indisponível. Verifique a dependência python-telegram-bot[job-queue].")
    app.job_queue.run_repeating(minute_market_monitor, interval=60, first=5, name="minute_market_stop_monitor")
    logger.info("Monitor de mercado, stops/alvos e oportunidades PAPER agendado: primeira execução em 5s; repetição a cada 60s.")
    app.job_queue.run_repeating(monitor, interval=ENGINE_CYCLE_INTERVAL_SECONDS, first=10, name="paper_strategy_execution_cycle")
    from .store import put
    put("engine_scheduler_enabled", "1")
    put("engine_cycle_interval_seconds", ENGINE_CYCLE_INTERVAL_SECONDS)
    put("engine_scheduler_registered_at", datetime.now(timezone).isoformat())
    logger.info("Ciclo de execução estratégica Swing/Position (entradas) agendado: primeira execução em 10s; repetição a cada %ss; scanner de oportunidades segue independente a cada 60s.", ENGINE_CYCLE_INTERVAL_SECONDS)
    app.job_queue.run_repeating(global_market_monitor, interval=900, first=45, name="global_market_data_audit")
    logger.info("Auditoria externa CoinGecko/CoinMarketCap PAPER-only agendada: primeira execução em 45s; repetição a cada 900s; sem influência no motor estratégico.")
    now = datetime.now(timezone)
    next_hour = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    seconds_until_next_hour = max(1.0, (next_hour - now).total_seconds())
    app.job_queue.run_repeating(hourly, interval=3600, first=seconds_until_next_hour, name="hourly_report")
    logger.info("Relatório horário agendado para a próxima hora cheia: %s; repetição a cada 60 minutos.", next_hour.isoformat())
    app.job_queue.run_daily(daily, time=time(hour=DAILY_HOUR, minute=0, tzinfo=timezone), days=tuple(range(7)), name="daily_report")
    return app
