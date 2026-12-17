"""Adaptive PAPER-only execution engine. No exchange order endpoints are used."""
import logging
import time
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from .config import RISK, MAX_POS, RR, MAX_ALLOCATION
from .store import (balances, equity, open_position, close_position, open_positions,
                    paused, FEE, update_position_management, record_score_snapshot, put, get, sell_wallet_inventory)
from .market import market_snapshot, ASSETS, execution_quality, source_health, volume_validation
from .news import severe_news_alerts
from .macro import collect as collect_macro
from .strategy import evaluate_equal_consensus, resample_4h, resample_1w, correlation_risk, select_strategy_candidate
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



# Slow decision-horizon candles do not change every minute. Cache them for 15 minutes
# while refreshing the 1m decision inputs on every monitor pass.
_OPPORTUNITY_SLOW_CACHE = {"updated_at": 0.0, "frames_4h": {}, "frames_1d": {}}
_OPPORTUNITY_SCAN_LOCK = threading.Lock()
OPPORTUNITY_SCAN_INTERVAL_SECONDS = 60
OPPORTUNITY_SLOW_CACHE_SECONDS = 900


def opportunity_monitor(frames_1m=None):
    """Re-score Swing and Position opportunities every minute without placing trades.

    Swing uses 1m momentum for alerts and also persists a separate 4h/1d
    execution preview matching cycle(). Position remains based on closed 1d/1w.
    The slow frames are refreshed every 15 minutes to avoid excessive exchange calls.
    """
    from datetime import datetime, timezone

    if not _OPPORTUNITY_SCAN_LOCK.acquire(blocking=False):
        return {"status": "SKIPPED_OVERLAP", "snapshots": 0, "errors": ["ciclo anterior ainda em execução"]}
    started = time.monotonic()
    scan_now = datetime.now(timezone.utc)
    scan_at = scan_now.isoformat()
    previous_scan = get("opportunity_monitor_last_at", "")
    actual_interval = None
    if previous_scan:
        try:
            previous_dt = datetime.fromisoformat(str(previous_scan).replace("Z", "+00:00"))
            if previous_dt.tzinfo is None:
                previous_dt = previous_dt.replace(tzinfo=timezone.utc)
            actual_interval = max(0.0, (scan_now - previous_dt.astimezone(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            actual_interval = None
    errors = []
    snapshots = 0
    try:
        if frames_1m is None:
            frames_1m, minute_errors = market_snapshot(interval="1m", limit=100)
            errors.extend(f"{asset} 1m: {error}" for asset, error in minute_errors.items())

        now_mono = time.monotonic()
        cache = _OPPORTUNITY_SLOW_CACHE
        refresh_slow = (not cache["frames_4h"] or not cache["frames_1d"] or
                        now_mono - float(cache["updated_at"] or 0) >= OPPORTUNITY_SLOW_CACHE_SECONDS)
        refresh_failed_assets = set()
        if refresh_slow:
            fresh_4h, errors_4h = market_snapshot(interval="4h", limit=250)
            fresh_1d, errors_1d = market_snapshot(interval="1d", limit=600)
            errors.extend(f"{asset} 4h: {error}" for asset, error in errors_4h.items())
            errors.extend(f"{asset} 1d: {error}" for asset, error in errors_1d.items())
            # A failed refresh must not silently reuse an older cached frame for that asset.
            for asset in ASSETS:
                if asset in fresh_4h and asset in fresh_1d:
                    cache["frames_4h"][asset] = fresh_4h[asset]
                    cache["frames_1d"][asset] = fresh_1d[asset]
                else:
                    refresh_failed_assets.add(asset)
            if not refresh_failed_assets:
                cache["updated_at"] = now_mono

        from .store import put
        from .strategy import resample_1w
        evaluated_assets = 0

        # The cross-venue volume comparison below is diagnostic only. Each
        # venue's own normalized volume ratio is independently used by its scorer.
        volume_inputs = []
        for asset in ASSETS:
            f1m = frames_1m.get(asset) if frames_1m else None
            f4h = None if asset in refresh_failed_assets else cache["frames_4h"].get(asset)
            f1d = None if asset in refresh_failed_assets else cache["frames_1d"].get(asset)
            for interval, frame in (("1m", f1m), ("4h", f4h), ("1d", f1d)):
                if frame is not None and not frame.empty:
                    volume_inputs.append((asset, interval, frame))
        volume_audits = {}
        with ThreadPoolExecutor(max_workers=6, thread_name_prefix="volume-audit") as pool:
            futures = {pool.submit(volume_validation, asset, interval, frame): (asset, interval)
                       for asset, interval, frame in volume_inputs}
            for future in as_completed(futures):
                asset, interval = futures[future]
                try:
                    volume_audits[(asset, interval)] = future.result()
                except Exception as exc:
                    volume_audits[(asset, interval)] = {
                        "status": "AUDIT_ERROR", "interval": interval,
                        "error": f"{type(exc).__name__}: {exc}"}

        for asset in ASSETS:
            frame_1m = frames_1m.get(asset) if frames_1m else None
            frame_4h = None if asset in refresh_failed_assets else cache["frames_4h"].get(asset)
            frame_1d = None if asset in refresh_failed_assets else cache["frames_1d"].get(asset)
            if frame_1m is None or frame_1m.empty:
                errors.append(f"{asset}: candle 1m indisponível; avaliação omitida")
                continue
            if frame_4h is None or frame_1d is None:
                errors.append(f"{asset}: candles 4h/1d validados indisponíveis; avaliação omitida")
                continue
            try:
                frame_1w = resample_1w(frame_1d)
                swing = evaluate_equal_consensus(asset, "1m", "1d", "4h", mode="SWING")
                swing["strategy_mode"] = "SWING"
                swing["timeframe"] = "1m/4h/1d"
                swing["volume_validation"] = {
                    "momentum_1m": volume_audits.get((asset, "1m"), {"status": "NOT_CHECKED"}),
                    "structure_4h": volume_audits.get((asset, "4h"), {"status": "NOT_CHECKED"}),
                    "confirmation_1d": volume_audits.get((asset, "1d"), {"status": "NOT_CHECKED"}),
                }
                # The execution preview mirrors cycle(): 4h decision + 1d
                # confirmation. The 1m score is an alert, not an order signal.
                execution_preview = evaluate_equal_consensus(asset, "4h", "1d", "4h", mode="SWING")
                execution_preview["strategy_mode"] = "SWING_EXECUTION"
                execution_preview["timeframe"] = "4h/1d"
                execution_preview["volume_validation"] = {
                    "decision_4h": volume_audits.get((asset, "4h"), {"status": "NOT_CHECKED"}),
                    "confirmation_1d": volume_audits.get((asset, "1d"), {"status": "NOT_CHECKED"}),
                }
                swing["execution_preview"] = execution_preview
                position = evaluate_equal_consensus(asset, "1d", "1w", "1d", mode="POSITION")
                position["strategy_mode"] = "POSITION"
                position["timeframe"] = "1d/1w"
                position["volume_validation"] = {
                    "decision_1d": volume_audits.get((asset, "1d"), {"status": "NOT_CHECKED"}),
                }
                selected_mode, selected = select_strategy_candidate([("SWING", swing), ("POSITION", position)])
                # Scan timestamps represent when the assessment was actually run;
                # candle timestamps remain available in each result for audit/debug.
                record_score_snapshot(swing, ts=scan_at, update_lifecycle=(selected_mode == "SWING"))
                snapshots += 1
                record_score_snapshot(position, ts=scan_at, update_lifecycle=(selected_mode == "POSITION"))
                snapshots += 1
                evaluated_assets += 1
            except Exception as exc:
                errors.append(f"{asset}: {type(exc).__name__}: {exc}")

        status = "OK" if evaluated_assets == len(ASSETS) and not errors else ("PARCIAL" if evaluated_assets else "ERRO")
        duration = time.monotonic() - started
        put("opportunity_monitor_last_at", scan_at)
        put("opportunity_monitor_status", status)
        put("opportunity_monitor_duration_seconds", f"{duration:.3f}")
        put("opportunity_monitor_snapshots", snapshots)
        put("opportunity_monitor_assets", f"{evaluated_assets}/{len(ASSETS)}")
        put("opportunity_monitor_interval_seconds", OPPORTUNITY_SCAN_INTERVAL_SECONDS)
        put("opportunity_monitor_actual_interval_seconds", f"{actual_interval:.1f}" if actual_interval is not None else "PRIMEIRA_EXECUCAO")
        put("opportunity_monitor_errors", " | ".join(errors)[:2000])
        put("opportunity_monitor_slow_cache_age_seconds", int(max(0, time.monotonic() - float(cache["updated_at"] or now_mono))))
        return {"status": status, "snapshots": snapshots, "assets": evaluated_assets,
                "duration_seconds": duration, "errors": errors, "checked_at": scan_at}
    except Exception as exc:
        duration = time.monotonic() - started
        try:
            from .store import put
            put("opportunity_monitor_last_at", scan_at)
            put("opportunity_monitor_status", "ERRO")
            put("opportunity_monitor_duration_seconds", f"{duration:.3f}")
            put("opportunity_monitor_errors", f"{type(exc).__name__}: {exc}"[:2000])
        except Exception:
            logger.exception("Falha ao persistir estado do monitor de oportunidades.")
        logger.exception("Monitor de oportunidades de 60 segundos falhou.")
        return {"status": "ERRO", "snapshots": snapshots, "errors": errors + [f"{type(exc).__name__}: {exc}"]}
    finally:
        _OPPORTUNITY_SCAN_LOCK.release()


def minute_monitor(run_opportunities=False):
    """Refresh 1m readings, manage PAPER exits and optionally rescore opportunities.

    The optional opportunity scan never opens positions. It uses 1m momentum for
    Swing while retaining 4h/1d confirmations; Position remains 1d/1w.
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
            "consensus_method": source.get("consensus_method", ""),
            "source_weights": source.get("source_weights", {}),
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
    if run_opportunities:
        scan = opportunity_monitor(frames_1m=frames)
        notes.append(
            f"OPORTUNIDADES {scan.get('status')}: {scan.get('snapshots', 0)} snapshots, "
            f"{scan.get('assets', 0)}/{len(ASSETS)} ativos em {scan.get('duration_seconds', 0):.2f}s."
        )
        if scan.get("errors"):
            notes.extend(f"Oportunidades: {error}" for error in scan["errors"][:6])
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
            swing_result = evaluate_equal_consensus(asset, "4h", "1d", "4h", mode="SWING")
            swing_result["strategy_mode"] = "SWING"; swing_result["timeframe"] = "4h/1d"
            candidates.append(("SWING", swing_result))
            position_result = None
            if asset in frames_1w:
                position_result = evaluate_equal_consensus(asset, "1d", "1w", "1d", mode="POSITION")
                position_result["strategy_mode"] = "POSITION"; position_result["timeframe"] = "1d/1w"
                candidates.append(("POSITION", position_result))
            else:
                notes.append(f"{asset}: Position Trade indisponível; confirmação semanal incompleta. Swing Trade permanece avaliável.")
            mode, result = select_strategy_candidate(candidates)
            record_score_snapshot(swing_result, update_lifecycle=False)
            if position_result is not None:
                record_score_snapshot(position_result, update_lifecycle=False)
            result["strategy_mode"] = mode
            result["timeframe"] = "4h/1d" if mode == "SWING" else "1d/1w"
            evaluations[asset] = result
        except Exception as exc:
            notes.append(f"{asset}: avaliação Swing/Position indisponível ({type(exc).__name__}: {exc}).")

    # Persist a compact per-asset decision audit independently of Telegram delivery.
    evaluation_audit = {}
    for asset in ASSETS:
        result = evaluations.get(asset)
        if result is None:
            evaluation_audit[asset] = {"status": "NOT_EVALUATED", "reason": "dados ou avaliação indisponíveis"}
            continue
        evaluation_audit[asset] = {
            "status": "EVALUATED", "strategy_mode": result.get("strategy_mode"),
            "timeframe": result.get("timeframe"), "score": int(result.get("score", 0)),
            "strategy": result.get("strategy"), "regime": result.get("regime"),
            "eligible": bool(result.get("eligible")),
            "consensus_level": result.get("consensus_level", "LEGACY"),
            "consensus_votes": int(result.get("consensus_votes", 0)),
            "source_evaluations": result.get("source_evaluations", {}),
            "pre_entry": bool(result.get("pre_entry")),
            "blockers": list(result.get("blockers", []) or []),
            "reasons": list(result.get("reasons", []) or []),
            "candle_time": str(result.get("candle_time", "")),
        }
    try:
        put("engine_last_evaluations", json.dumps(evaluation_audit, ensure_ascii=False))
        put("engine_last_evaluations_at", datetime.now(timezone.utc).isoformat())
    except Exception as exc:
        logger.warning("Não foi possível persistir auditoria de avaliações: %s", exc)
    decision_audit = {asset: {"status": "NOT_PROCESSED"} for asset in ASSETS}
    try:
        put("engine_last_decisions", json.dumps(decision_audit, ensure_ascii=False))
    except Exception as exc:
        logger.warning("Não foi possível iniciar auditoria de decisões: %s", exc)

    def save_decision(asset, status, reason=""):
        decision_audit[asset] = {"status": status, "reason": str(reason)[:500]}
        try:
            put("engine_last_decisions", json.dumps(decision_audit, ensure_ascii=False))
        except Exception as exc:
            logger.warning("Não foi possível persistir decisão de %s: %s", asset, exc)

    if len(evaluations) < len(ASSETS):
        notes.append(f"Ciclo parcial: {len(evaluations)}/{len(ASSETS)} ativos com avaliação Swing/Position validada.")
    if paused():
        for asset in ASSETS: save_decision(asset, "BLOCKED_PAUSED", "bot pausado")
        return notes + ["Bot pausado: posições existentes monitoradas; novas entradas bloqueadas."]
    if macro_multiplier <= 0:
        for asset in ASSETS: save_decision(asset, "BLOCKED_MACRO", "nenhuma cobertura macro válida")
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
        for asset in ASSETS: save_decision(asset, "BLOCKED_PORTFOLIO_VALUATION", "cotação atual/referência validada insuficiente para calcular patrimônio")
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
        for asset in ASSETS: save_decision(asset, "BLOCKED_MAX_POSITIONS", "limite de posições simultâneas atingido")
        return notes + ["Limite de posições simultâneas atingido."]

    for asset in ASSETS:
        if asset in active_symbols:
            save_decision(asset, "SKIPPED_ALREADY_OPEN", "já existe posição aberta neste ativo")
            continue
        if len(active) >= MAX_POS:
            save_decision(asset, "BLOCKED_MAX_POSITIONS", "limite de posições simultâneas atingido")
            continue
        result = evaluations.get(asset)
        if result is None:
            save_decision(asset, "NOT_EVALUATED", "dados ou avaliação indisponíveis")
            continue
        if result["score"] >= 55:
            notes.append(f"{asset}: regime {result['regime']} | estratégia {result['strategy']} | score {result['score']}/100. " + "; ".join(result["reasons"]) + ".")
        if news_alerts.get(asset):
            save_decision(asset, "BLOCKED_NEWS", "; ".join(str(x) for x in news_alerts.get(asset, [])))
            continue
        if not result["eligible"]:
            save_decision(asset, "BLOCKED_STRATEGY", "; ".join(result.get("blockers", []) or result.get("reasons", [])))
            continue
        if result["score"] < MIN_SCORE:
            save_decision(asset, "BELOW_MIN_SCORE", f"score {result['score']} abaixo de {MIN_SCORE}")
            continue
        sig = result["fast"]
        mode = result.get("strategy_mode", "SWING")
        px, atr = sig["close"], sig["atr"]
        stop_multiple = 2.8
        stop = px - stop_multiple * atr
        if not _positive(stop) or stop >= px:
            save_decision(asset, "BLOCKED_INVALID_STOP", "stop calculado inválido")
            continue
        risk_per_unit = (px - stop) + (px + stop) * FEE
        if not _positive(risk_per_unit):
            save_decision(asset, "BLOCKED_INVALID_RISK", "risco por unidade inválido")
            continue
        target = (px * (1 + FEE) + RR * risk_per_unit) / (1 - FEE)
        active_symbols = {p["symbol"] for p in active}
        if active_symbols - set(frames):
            reason = f"candle validado ausente para posição aberta: {', '.join(sorted(active_symbols - set(frames)))}"
            notes.append(f"{asset}: entrada bloqueada; correlação não pode ser calculada porque falta {reason}.")
            save_decision(asset, "BLOCKED_CORRELATION_DATA", reason)
            continue
        correlation_multiplier, correlation_values = correlation_risk(asset, frames, active_symbols)
        risk_cash = eq * RISK * correlation_multiplier * macro_multiplier
        # 2.12.1: no portfolio-wide aggregate stop-risk ceiling. Per-trade
        # risk, allocation, cash, correlation adjustment, macro reduction,
        # execution quality, and MAX_POS remain enforced independently.
        if risk_cash <= 0:
            notes.append(f"{asset}: risco efetivo por operação zerado após ajustes de macro/correlação.")
            save_decision(asset, "BLOCKED_ZERO_RISK", "ajustes de macro/correlação zeraram o risco")
            continue
        qty_risk = risk_cash / risk_per_unit
        qty_cash = max(0.0, b["USD"] / ((1 + FEE) * px))
        qty_allocation = max(0.0, (eq * MAX_ALLOCATION) / ((1 + FEE) * px))
        qty = min(qty_risk, qty_cash, qty_allocation)
        if not _positive(qty) or qty * px < 10:
            save_decision(asset, "BLOCKED_SIZE_OR_CASH", "quantidade abaixo do mínimo ou caixa/alocação insuficiente")
            continue
        try:
            quality = execution_quality(asset, qty * px)
        except Exception as exc:
            notes.append(f"{asset}: entrada PAPER bloqueada por qualidade de execução não validada (spread/profundidade/divergência): {type(exc).__name__}: {exc}.")
            save_decision(asset, "BLOCKED_EXECUTION_QUALITY", f"{type(exc).__name__}: {exc}")
            continue
        # Simulated buy uses a conservative top-of-book adjusted price, never candle mid.
        px = float(quality["paper_buy_price"])
        stop = px - stop_multiple * atr
        risk_per_unit = (px - stop) + (px + stop) * FEE
        target = (px * (1 + FEE) + RR * risk_per_unit) / (1 - FEE)
        if not _positive(risk_per_unit):
            save_decision(asset, "BLOCKED_INVALID_RISK", "risco por unidade inválido após preço simulado")
            continue
        qty_risk = risk_cash / risk_per_unit
        qty_cash = max(0.0, b["USD"] / ((1 + FEE) * px))
        qty_allocation = max(0.0, (eq * MAX_ALLOCATION) / ((1 + FEE) * px))
        qty = min(qty, qty_risk, qty_cash, qty_allocation)
        if not _positive(qty) or qty * px < 10:
            save_decision(asset, "BLOCKED_SIZE_OR_CASH", "quantidade final abaixo do mínimo ou caixa/alocação insuficiente")
            continue
        rationale = (f"PAPER híbrido {mode}: {result['strategy']} | horizonte {result.get('timeframe')} | regime {result['regime']} | score {result['score']}/100. "
                     f"Motivos: {'; '.join(result['reasons'])}. Risco-base {RISK:.1%}; ajuste macro {macro_multiplier:.2f}x; "
                     f"ajuste por correlação {correlation_multiplier:.2f}x (pares: {correlation_values}); spread {quality['spread_bps']:.1f} bps; slippage estimado {quality['estimated_slippage_bps']:.1f} bps; profundidade topo US$ {quality['top_level_depth_usd']:.2f}; stop ${stop:.6f}; alvo ${target:.6f}; RR mínimo {RR:.2f}:1.")
        pid = open_position(asset, qty, px, stop, target, rationale,
                            strategy_mode=mode, timeframe=result.get("timeframe", "4h"),
                            equity_value=eq, risk_per_unit=risk_per_unit,
                            decision_candle_at=result.get("candle_time"))
        if pid:
            save_decision(asset, "PAPER_POSITION_OPENED", f"posição PAPER #{pid}")
            notes.append(f"COMPRA PAPER #{pid}: {qty:.6f} {asset} @ ${px:.4f}; {mode}; score {result['score']}/100; {result['strategy']}; alocação máxima {MAX_ALLOCATION:.0%}; risco ajustado por correlação {correlation_multiplier:.2f}x; stop ${stop:.4f}; alvo ${target:.4f}.")
            b = balances(); active = list(open_positions()); active_symbols = {p["symbol"] for p in active}
        else:
            save_decision(asset, "PAPER_ORDER_REJECTED", "ledger recusou abertura; caixa/limite pode ter mudado")
            notes.append(f"{asset}: sinal aprovado, mas execução PAPER não realizada por caixa insuficiente.")
    return notes or ["Nenhuma operação: score adaptativo abaixo de 75, confirmação diária/semanal, risco, caixa ou limites não atendidos."]
