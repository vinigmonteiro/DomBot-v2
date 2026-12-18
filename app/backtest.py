"""Leakage-aware walk-forward simulator for the adaptive PAPER strategies.

The simulator mirrors the PAPER trade-management lifecycle: next-bar entries,
stop-first OHLC handling, 35% partial at +1R, break-even protection, ATR trailing
after +1.5R, with Swing Trade and Position Trade horizons only; Day Trade is retired.
Results remain per-unit research metrics, not portfolio returns.
"""
from __future__ import annotations

import math
import pandas as pd
from zoneinfo import ZoneInfo
from .strategy import evaluate, MIN_SCORE
from .store import FEE
from .config import RR, RISK, MAX_ALLOCATION, MAX_POS
from .store import INITIAL, INITIAL_HYPE_AVG_COST
from .strategy import correlation_risk

BRASILIA = ZoneInfo("America/Sao_Paulo")


def _as_utc(value):
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def _day_trade_close_due(bar_time):
    """A 15m candle is actionable at its close; liquidate by 23:45 Brasília."""
    close_time = _as_utc(bar_time) + pd.Timedelta(minutes=15)
    local_close = close_time.tz_convert(BRASILIA)
    return local_close.hour * 60 + local_close.minute >= 23 * 60 + 45


def _sell_fill(reference, slippage):
    return float(reference) * (1.0 - slippage)


def _simulate_one(fast, slow, confirm, mode, slippage_bps=10.0, diagnostics=None):
    mode = str(mode or "").upper()
    if mode not in {"SWING", "POSITION"}:
        raise ValueError(f"Backtest indisponível para modo {mode!r}; use SWING ou POSITION.")
    trades = []
    min_bars = 60
    diagnostics = diagnostics if diagnostics is not None else {}
    diagnostics.setdefault("evaluation_errors", 0)
    diagnostics.setdefault("last_evaluation_error", "")
    if fast is None or slow is None or confirm is None:
        diagnostics["data_unavailable"] = True
        return trades
    fast = fast.sort_values("time").reset_index(drop=True).copy()
    slow = slow.sort_values("time").reset_index(drop=True).copy()
    confirm = confirm.sort_values("time").reset_index(drop=True).copy()
    for frame in (fast, slow, confirm):
        frame["time"] = pd.to_datetime(frame["time"], utc=True)
    if len(fast) <= min_bars + 1:
        diagnostics["insufficient_fast_bars"] = len(fast)
        return trades
    i = min_bars
    slip = max(0.0, float(slippage_bps)) / 10000.0
    while i < len(fast) - 1:
        signal_time = fast.iloc[i].time
        fast_duration = pd.Timedelta(hours=4) if mode == "SWING" else pd.Timedelta(days=1)
        signal_close_time = signal_time + fast_duration
        # slow is the higher-timeframe confirmation: daily candles in Swing
        # are usable only after their close; weekly candles are timestamped at
        # their close boundary by resample_1w. confirm is the decision frame
        # itself and is cut at the current bar's open timestamp to avoid
        # accidentally admitting the next bar at the close boundary.
        if mode == "SWING":
            slow_cut = slow.loc[(slow.time + pd.Timedelta(days=1)) <= signal_close_time]
        else:
            slow_cut = slow.loc[slow.time <= signal_close_time]
        confirm_cut = confirm.loc[confirm.time <= signal_time]
        if len(slow_cut) < min_bars or len(confirm_cut) < min_bars:
            i += 1
            continue
        try:
            result = evaluate("BACKTEST", fast.iloc[:i + 1], slow_cut, confirm_cut, mode=mode)
        except Exception as exc:
            diagnostics["evaluation_errors"] += 1
            diagnostics["last_evaluation_error"] = f"{type(exc).__name__}: {exc}"
            i += 1
            continue
        if not result.get("eligible") or int(result.get("score", 0)) < MIN_SCORE:
            i += 1
            continue

        entry_bar = fast.iloc[i + 1]
        entry = float(entry_bar.open) * (1 + slip)
        atr = float(result["fast"]["atr"])
        stop_multiple = 2.8
        stop = entry - stop_multiple * atr
        if stop <= 0 or stop >= entry:
            i += 1
            continue
        initial_stop_distance = entry - stop
        # Match engine sizing: price risk plus estimated entry and stop-exit fees.
        risk_unit = initial_stop_distance + (entry + stop) * FEE
        target_risk_unit = (entry * (1 + FEE) + RR * (initial_stop_distance + (entry + stop) * FEE)) / (1 - FEE) - entry
        target = entry + target_risk_unit
        one_r = max(initial_stop_distance, (target - entry) / RR)
        partial_taken = False
        remaining = 1.0
        realized = 0.0
        exit_price, reason, exit_index = None, "FIM_DA_AMOSTRA", len(fast) - 1
        partial_exit = None
        partial_exit_time = None
        trailing_updates = 0
        mfe_price = 0.0
        mae_price = 0.0
        mfe_bars = mae_bars = 0
        mfe_time = mae_time = None
        scenario_state = {
            multiple: {"done": False, "pnl": None, "reason": None, "bars": None}
            for multiple in (1.0, 1.5, 2.0)
        }

        for j in range(i + 1, len(fast)):
            bar = fast.iloc[j]
            low, high, opn, close = float(bar.low), float(bar.high), float(bar.open), float(bar.close)
            # Excursions are measured from entry using only bars observed while the
            # simulated position is open. They are descriptive, not execution rules.
            if high - entry > mfe_price:
                mfe_price = high - entry
                mfe_bars = j - (i + 1)
                mfe_time = str(bar.time)
            if entry - low > mae_price:
                mae_price = entry - low
                mae_bars = j - (i + 1)
                mae_time = str(bar.time)

            # Counterfactual fixed-target exits: initial stop remains active,
            # stop has priority when both stop and target are touched in one OHLC bar.
            for multiple, scenario in scenario_state.items():
                if scenario["done"]:
                    continue
                scenario_stop = entry - initial_stop_distance
                scenario_target = entry + multiple * initial_stop_distance
                if low <= scenario_stop:
                    fill = _sell_fill(min(scenario_stop, opn), slip)
                    scenario["pnl"] = fill * (1 - FEE) - entry * (1 + FEE)
                    scenario["reason"], scenario["bars"], scenario["done"] = "STOP", j - (i + 1), True
                elif high >= scenario_target:
                    fill = _sell_fill(max(scenario_target, opn), slip)
                    scenario["pnl"] = fill * (1 - FEE) - entry * (1 + FEE)
                    scenario["reason"], scenario["bars"], scenario["done"] = "TARGET", j - (i + 1), True

            # Match engine priority: stop first, then final target, before partial management.
            if low <= stop:
                exit_price = _sell_fill(min(stop, opn), slip)
                realized += remaining * (exit_price * (1 - FEE) - entry * (1 + FEE))
                reason, exit_index = ("STOP_BE" if partial_taken and abs(stop-entry) < 1e-10 else "STOP"), j
                remaining = 0.0
                break
            if high >= target:
                exit_price = _sell_fill(max(target, opn), slip)
                realized += remaining * (exit_price * (1 - FEE) - entry * (1 + FEE))
                reason, exit_index = "TARGET", j
                remaining = 0.0
                break

            if not partial_taken and high >= entry + one_r:
                partial_qty = 0.35
                partial_fill = _sell_fill(max(entry + one_r, opn), slip)
                realized += partial_qty * (partial_fill * (1 - FEE) - entry * (1 + FEE))
                remaining -= partial_qty
                partial_taken = True
                partial_exit = partial_fill
                partial_exit_time = str(bar.time)
                stop = entry  # protect remaining 65% at break-even after partial
                continue  # trailing only on a subsequent closed candle, like the engine

            if partial_taken and high >= entry + 1.5 * one_r:
                try:
                    from .analysis import indicators
                    atr_now = float(indicators(fast.iloc[:j + 1])["atr"])
                    candidate = close - 1.8 * atr_now
                    if candidate > stop:
                        stop = candidate
                        trailing_updates += 1
                except Exception as exc:
                    diagnostics["management_errors"] = diagnostics.get("management_errors", 0) + 1
                    diagnostics["last_management_error"] = f"{type(exc).__name__}: {exc}"

        sample_open = remaining > 0 and reason == "FIM_DA_AMOSTRA"
        unrealized_remaining = 0.0
        if sample_open:
            # Do not synthesize a close at the final candle. Keep the remaining
            # quantity open and report its liquidation-value mark separately.
            exit_price = float(fast.iloc[-1].close)
            unrealized_remaining = remaining * (exit_price * (1 - FEE) - entry * (1 + FEE))
        elif remaining > 0:
            # Defensive fallback: a non-terminal remaining quantity must not vanish.
            exit_price = _sell_fill(float(fast.iloc[exit_index].close), slip)
            realized += remaining * (exit_price * (1 - FEE) - entry * (1 + FEE))
            remaining = 0.0
        for multiple, scenario in scenario_state.items():
            if not scenario["done"]:
                fill = _sell_fill(float(fast.iloc[exit_index].close), slip)
                scenario["pnl"] = fill * (1 - FEE) - entry * (1 + FEE)
                scenario["reason"], scenario["bars"], scenario["done"] = "END_OF_TRADE_WINDOW", exit_index - (i + 1), True
        pnl = realized + unrealized_remaining
        pnl_pct = pnl / (entry * (1 + FEE)) * 100.0
        trades.append({
            "entry_time": str(entry_bar.time), "exit_time": str(fast.iloc[exit_index].time),
            "entry": entry, "exit": exit_price, "pnl_per_unit": pnl,
            "realized_pnl_per_unit": realized, "unrealized_pnl_per_unit": unrealized_remaining,
            "is_open_at_end": sample_open,
            "pnl_pct": pnl_pct, "reason": reason, "score": int(result["score"]),
            "partial_taken": partial_taken, "partial_exit": partial_exit,
            "partial_exit_time": partial_exit_time, "partial_fraction": 0.35,
            "trailing_updates": trailing_updates, "remaining_fraction": remaining,
            # Entry-time context for post-backtest diagnostics; no strategy rules change.
            "score": int(result.get("score", 0)),
            "setup": str(result.get("strategy", "INDEFINIDO")),
            "regime": str(result.get("regime", "INDEFINIDO")),
            "rsi": float(result.get("fast", {}).get("rsi", float("nan"))),
            "atr_pct": float(result.get("atr_pct", float("nan"))),
            "volume_ratio": float(result.get("fast", {}).get("vol_ratio", float("nan"))),
            "entry_hour_brt": int(_as_utc(entry_bar.time).tz_convert(BRASILIA).hour),
            "initial_risk_per_unit": risk_unit,
            "stop_distance_atr": initial_stop_distance / atr if atr > 0 else float("nan"),
            "pnl_r": pnl / risk_unit if risk_unit > 0 else float("nan"),
            "mfe_price": mfe_price,
            "mae_price": mae_price,
            "mfe_pct": mfe_price / entry * 100.0 if entry > 0 else float("nan"),
            "mae_pct": mae_price / entry * 100.0 if entry > 0 else float("nan"),
            "mfe_r": mfe_price / risk_unit if risk_unit > 0 else float("nan"),
            "mae_r": mae_price / risk_unit if risk_unit > 0 else float("nan"),
            "bars_to_mfe": mfe_bars, "bars_to_mae": mae_bars,
            "time_to_mfe": mfe_time, "time_to_mae": mae_time,
            # Capture is a bounded share of favorable excursion actually retained.
            # Losing trades capture 0%; giveback is reported separately, avoiding
            # misleading large negative percentages when MFE is small.
            "profit_capture_pct_of_mfe": min(100.0, max(0.0, pnl / mfe_price * 100.0)) if mfe_price > 0 else float("nan"),
            "mfe_giveback_pct": min(100.0, max(0.0, 100.0 - (pnl / mfe_price * 100.0))) if mfe_price > 0 else float("nan"),
            "mfe_price_per_unit": mfe_price,
            "net_pnl_per_unit": pnl,
            "entry_bar_time": str(entry_bar.time),
            "exit_bar_time": str(fast.iloc[exit_index].time),
            "counterfactual_fixed_targets": {
                f"{multiple:g}R": scenario_state[multiple] for multiple in scenario_state
            },
        })
        # One position at a time per asset/strategy; resume after exit.
        i = max(i + 1, exit_index + 1)
    return trades


def _group_diagnostics(trades, field, buckets):
    """Summarize trade outcomes by an entry-time diagnostic dimension."""
    groups = {}
    for trade in trades:
        value = trade.get(field)
        if value is None:
            label = "N/D"
        else:
            label = "N/D"
            try:
                numeric = float(value)
                if math.isfinite(numeric):
                    for low, high, name in buckets:
                        if low <= numeric < high:
                            label = name
                            break
            except (TypeError, ValueError):
                label = str(value)
        groups.setdefault(label, []).append(float(trade.get("pnl_per_unit", 0.0)))
    result = []
    for label, values in groups.items():
        wins = sum(value for value in values if value > 0)
        losses = abs(sum(value for value in values if value < 0))
        pf = wins / losses if losses else (math.inf if wins else 0.0)
        result.append({"group": label, "trades": len(values),
                       "win_rate_pct": sum(value > 0 for value in values) / len(values) * 100.0,
                       "profit_factor": pf, "net_pnl_per_unit": sum(values)})
    return sorted(result, key=lambda item: item["group"])


def _counterfactual_rsi_filter(trades):
    """Descriptive RSI>=70 exclusion test; never changes the strategy."""
    kept = [t for t in trades if math.isfinite(float(t.get("rsi", float("nan"))))
            and float(t.get("rsi", 0)) < 70]
    excluded = [t for t in trades if math.isfinite(float(t.get("rsi", float("nan"))))
                and float(t.get("rsi", 0)) >= 70]
    def summarize(items):
        pnl = [float(t.get("pnl_per_unit", 0.0)) for t in items]
        wins = sum(x for x in pnl if x > 0)
        losses = abs(sum(x for x in pnl if x < 0))
        return {"trades": len(items), "net_pnl_per_unit": sum(pnl),
                "profit_factor": wins / losses if losses else (math.inf if wins else 0.0),
                "avg_r": (sum(float(t.get("pnl_r", 0.0)) for t in items) / len(items)) if items else 0.0}
    return {"rule": "excluir RSI >= 70 (teste contrafactual, não aplicado)",
            "retained": summarize(kept), "excluded": summarize(excluded)}


def trade_diagnostics(trades):
    """Explain completed outcomes only; open sample-end positions are excluded."""
    trades = [trade for trade in trades if not trade.get("is_open_at_end") and trade.get("reason") != "FIM_DA_AMOSTRA"]
    if not trades:
        return {key: [] for key in ("score", "rsi", "regime", "setup", "exit_reason",
                                    "atr_pct", "entry_hour_brt", "volume_ratio",
                                    "stop_distance_atr", "mfe_r", "mae_r", "rsi_penalty_test")}
    return {
        "score": _group_diagnostics(trades, "score", [
            (0, 60, "<60"), (60, 70, "60-69"), (70, 75, "70-74"),
            (75, 80, "75-79"), (80, 90, "80-89"), (90, 101, "90-100")]),
        "rsi": _group_diagnostics(trades, "rsi", [
            (0, 30, "<30"), (30, 40, "30-39"), (40, 50, "40-49"),
            (50, 60, "50-59"), (60, 70, "60-69"), (70, 101, "70+")]),
        "regime": _group_diagnostics(trades, "regime", []),
        "setup": _group_diagnostics(trades, "setup", []),
        "exit_reason": _group_diagnostics(trades, "reason", []),
        "atr_pct": _group_diagnostics(trades, "atr_pct", [
            (0, 0.5, "<0,5%"), (0.5, 1, "0,5-1%"), (1, 2, "1-2%"),
            (2, 4, "2-4%"), (4, 1000, "4%+")]),
        "entry_hour_brt": _group_diagnostics(trades, "entry_hour_brt", [
            (0, 6, "00-05h"), (6, 12, "06-11h"), (12, 18, "12-17h"),
            (18, 24, "18-23h")]),
        "volume_ratio": _group_diagnostics(trades, "volume_ratio", [
            (0, 0.75, "<0,75x"), (0.75, 1, "0,75-0,99x"),
            (1, 1.5, "1-1,49x"), (1.5, 3, "1,5-2,99x"), (3, 1000000, "3x+")]),
        "stop_distance_atr": _group_diagnostics(trades, "stop_distance_atr", [
            (0, 1.5, "<1,5 ATR"), (1.5, 2.1, "1,5-2,09 ATR"),
            (2.1, 2.5, "2,1-2,49 ATR"), (2.5, 3.1, "2,5-3,09 ATR"),
            (3.1, 1000, "3,1 ATR+")]),
        "mfe_r": _group_diagnostics(trades, "mfe_r", [
            (0, 0.5, "<0,5R"), (0.5, 1, "0,5-0,99R"),
            (1, 1.5, "1-1,49R"), (1.5, 2, "1,5-1,99R"), (2, 1000, "2R+")]),
        "mae_r": _group_diagnostics(trades, "mae_r", [
            (0, 0.5, "<0,5R"), (0.5, 1, "0,5-0,99R"),
            (1, 1.5, "1-1,49R"), (1.5, 2, "1,5-1,99R"), (2, 1000, "2R+")]),
        # Counterfactual only: compare the existing sample with RSI>=70 excluded.
        # This does not alter evaluate(), entry eligibility, or live PAPER behavior.
        "rsi_penalty_test": _counterfactual_rsi_filter(trades),
    }


def _simulate_portfolio(asset_trades, initial_cash=None, initial_holdings=None,
                        initial_prices=None, risk_fraction=None, allocation_fraction=None,
                        aggregate_risk_fraction=None, max_positions=None, frames_by_asset=None):
    """Chronological shared-cash replay with partial fills and open-position marks.

    Initial inventory is marked from the earliest chronological candle (not the
    first row supplied by a provider). Partial proceeds are credited at their
    actual simulated timestamp; only the remaining quantity stays open.
    """
    initial_cash = float(INITIAL["USD"] if initial_cash is None else initial_cash)
    initial_holdings = ({k: v for k, v in INITIAL.items() if k != "USD"}
                        if initial_holdings is None else dict(initial_holdings))
    initial_holdings.pop("USD", None)
    risk_fraction = float(RISK if risk_fraction is None else risk_fraction)
    allocation_fraction = float(MAX_ALLOCATION if allocation_fraction is None else allocation_fraction)
    max_positions = int(MAX_POS if max_positions is None else max_positions)
    frames_by_asset = {asset: frame.sort_values("time").reset_index(drop=True).copy()
                       for asset, frame in (frames_by_asset or {}).items() if frame is not None and len(frame)}
    for frame in frames_by_asset.values():
        frame["time"] = pd.to_datetime(frame["time"], utc=True)

    prices = {asset: float(price) for asset, price in (initial_prices or {}).items()
              if float(price) > 0}
    initial_marks = {}
    for asset, qty in initial_holdings.items():
        frame = frames_by_asset.get(asset)
        if frame is not None and len(frame):
            first = frame.iloc[0]
            prices[asset] = float(first.close)
            initial_marks[asset] = {"quantity": float(qty), "price": float(first.close),
                                    "time": str(first.time), "market_value": float(qty) * float(first.close)}
        else:
            price = prices.get(asset, 0.0)
            initial_marks[asset] = {"quantity": float(qty), "price": price,
                                    "time": None, "market_value": float(qty) * price}
    for asset, trades in asset_trades.items():
        for trade in trades:
            if trade.get("entry", 0) > 0:
                prices.setdefault(asset, float(trade["entry"]))

    def price_at(asset, stamp):
        frame = frames_by_asset.get(asset)
        if frame is not None and len(frame):
            eligible = frame.loc[frame["time"] <= stamp]
            if len(eligible):
                value = float(eligible.iloc[-1].close)
                if value > 0:
                    return value
        return prices.get(asset, 0.0)

    def equity_at(stamp, cash, active):
        inventory = sum(float(qty) * price_at(asset, stamp)
                        for asset, qty in initial_holdings.items())
        positions_value = sum(pos["remaining_qty"] * price_at(pos["asset"], stamp) * (1 - FEE)
                              for pos in active.values())
        return cash + inventory + positions_value

    first_times = [frame.iloc[0].time for frame in frames_by_asset.values() if len(frame)]
    starting_stamp = min(first_times) if first_times else min(
        (pd.Timestamp(t["entry_time"]) for trades in asset_trades.values() for t in trades),
        default=pd.Timestamp.now(tz="UTC"))
    starting_equity = float(initial_cash) + sum(float(item["market_value"]) for item in initial_marks.values())
    cash = float(initial_cash)
    events = []
    for asset, trades in asset_trades.items():
        for index, trade in enumerate(trades):
            events.append((pd.Timestamp(trade["entry_time"]), 1, asset, index, "ENTRY", trade))
            if trade.get("partial_taken") and trade.get("partial_exit_time") and trade.get("partial_exit") is not None:
                events.append((pd.Timestamp(trade["partial_exit_time"]), 2, asset, index, "PARTIAL", trade))
            if trade.get("reason") != "FIM_DA_AMOSTRA" and not trade.get("is_open_at_end"):
                events.append((pd.Timestamp(trade["exit_time"]), 3, asset, index, "EXIT", trade))
    events.sort(key=lambda item: (item[0], item[1]))
    active, accepted = {}, {}
    realized, rejected = 0.0, 0
    peak, max_dd = starting_equity, 0.0
    equity_curve = []
    for stamp, _, asset, index, event_kind, trade in events:
        key = (asset, index)
        if event_kind == "PARTIAL":
            position = active.get(key)
            if position and position["remaining_qty"] > 0:
                fraction = float(trade.get("partial_fraction", 0.35))
                qty_sold = min(position["remaining_qty"], position["original_qty"] * fraction)
                fill = float(trade["partial_exit"])
                proceeds = qty_sold * fill * (1 - FEE)
                partial_pnl = qty_sold * (fill * (1 - FEE) - position["entry"] * (1 + FEE))
                cash += proceeds
                realized += partial_pnl
                position["partial_proceeds"] += proceeds
                position["remaining_qty"] -= qty_sold
                position["partial_realized_pnl"] += partial_pnl
                equity = equity_at(stamp, cash, active)
                peak = max(peak, equity)
                max_dd = max(max_dd, peak - equity)
                equity_curve.append({"time": str(stamp), "equity": equity})
            continue
        if event_kind == "EXIT":
            position = active.pop(key, None)
            if position:
                qty = position["remaining_qty"]
                if trade.get("exit") is None:
                    # Compatibility for older synthetic portfolio fixtures that
                    # provide net P&L but no explicit fill price.
                    exit_pnl = float(trade.get("pnl_per_unit", 0.0)) * position["original_qty"]
                    cash += position["cost_basis"] + exit_pnl - position["partial_proceeds"]
                else:
                    fill = float(trade["exit"])
                    proceeds = qty * fill * (1 - FEE)
                    exit_pnl = qty * (fill * (1 - FEE) - position["entry"] * (1 + FEE))
                    cash += proceeds
                realized += exit_pnl
                equity = equity_at(stamp, cash, active)
                peak = max(peak, equity)
                max_dd = max(max_dd, peak - equity)
                equity_curve.append({"time": str(stamp), "equity": equity})
            continue
        if event_kind != "ENTRY":
            continue
        if len(active) >= max_positions or asset in {pos["asset"] for pos in active.values()}:
            rejected += 1
            continue
        price = float(trade["entry"])
        risk_unit = float(trade.get("initial_risk_per_unit", 0.0))
        if price <= 0 or risk_unit <= 0:
            rejected += 1
            continue
        equity = equity_at(stamp, cash, active)
        active_symbols = {pos["asset"] for pos in active.values()}
        corr_frames = {}
        for symbol, frame in frames_by_asset.items():
            times = frame["time"]
            corr_frames[symbol] = frame.loc[times < stamp].copy()
        corr_multiplier, correlations = correlation_risk(asset, corr_frames, active_symbols)
        risk_cash = equity * risk_fraction * corr_multiplier
        qty_risk = risk_cash / risk_unit if risk_unit > 0 else 0.0
        qty_allocation = max(0.0, (equity * allocation_fraction) / ((1 + FEE) * price))
        qty_cash = max(0.0, cash / ((1 + FEE) * price))
        qty = min(qty_risk, qty_allocation, qty_cash)
        if qty <= 0:
            rejected += 1
            continue
        cost_basis = qty * price * (1 + FEE)
        cash -= cost_basis
        active[key] = {"asset": asset, "original_qty": qty, "remaining_qty": qty,
                       "entry": price, "cost_basis": cost_basis, "partial_proceeds": 0.0,
                       "partial_realized_pnl": 0.0,
                       "risk_cash": qty * risk_unit, "correlation_multiplier": corr_multiplier,
                       "correlations": correlations}
        accepted[key] = {"asset": asset, "qty": qty, "entry_time": str(stamp),
                         "notional": qty * price, "risk_cash": qty * risk_unit,
                         "correlation_multiplier": corr_multiplier, "correlations": correlations}

    last_times = [frame.iloc[-1].time for frame in frames_by_asset.values() if len(frame)]
    end_stamp = max(last_times) if last_times else max(
        (pd.Timestamp(t["exit_time"]) for trades in asset_trades.values() for t in trades),
        default=starting_stamp)
    ending_equity = equity_at(end_stamp, cash, active)
    open_unrealized = sum(pos["remaining_qty"] *
                          (price_at(pos["asset"], end_stamp) * (1 - FEE) - pos["entry"] * (1 + FEE))
                          for pos in active.values())
    ending_marks = {asset: {"quantity": float(qty), "price": price_at(asset, end_stamp),
                            "time": str(end_stamp),
                            "market_value": float(qty) * price_at(asset, end_stamp)}
                    for asset, qty in initial_holdings.items()}
    inventory_change = sum(item["market_value"] - initial_marks[asset]["market_value"]
                            for asset, item in ending_marks.items())
    reconciliation = (ending_equity - starting_equity) - (realized + open_unrealized + inventory_change)
    initial_cost_basis = {asset: (float(qty) * INITIAL_HYPE_AVG_COST if asset == "HYPE" else None)
                          for asset, qty in initial_holdings.items()}
    return {"starting_equity": starting_equity, "ending_equity": ending_equity,
            "realized_pnl": realized, "unrealized_pnl": open_unrealized,
            "inventory_market_change": inventory_change, "reconciliation_residual": reconciliation,
            "initial_cash": initial_cash, "initial_holdings": initial_holdings,
            "initial_inventory_marks": initial_marks, "ending_inventory_marks": ending_marks,
            "initial_inventory_cost_basis": initial_cost_basis,
            "return_pct": ((ending_equity - starting_equity) / starting_equity * 100.0) if starting_equity else 0.0,
            "max_drawdown_cash": max_dd, "accepted_trades": len(accepted),
            "rejected_trades": rejected, "open_at_end": len(active),
            "accepted": list(accepted.values()),
            "risk_fraction": risk_fraction, "allocation_fraction": allocation_fraction,
            "max_positions": max_positions, "aggregate_risk_limit": "DISABLED",
            "macro_replay": "NOT_AVAILABLE_NO_HISTORICAL_MACRO_SNAPSHOTS",
            "assumptions": "Inventário inicial marcado pelo primeiro candle cronológico disponível; custo médio histórico exibido separadamente e não usado como preço de mercado. Parciais creditadas no instante simulado; posições remanescentes abertas são marcadas a mercado com taxa estimada de saída. Posições abertas não são contabilizadas como trades encerrados. Macro histórico indisponível; macro atual não é aplicado retroativamente."}


def walk_forward(frames_4h, frames_1d, frames_1w, slippage_bps=10.0):
    """Run Swing (4h/1d) and Position (1d/1w) walk-forward simulations only."""
    def chronological(frames):
        normalized = {}
        for asset, frame in frames.items():
            if frame is None:
                normalized[asset] = frame
                continue
            item = frame.copy()
            item["time"] = pd.to_datetime(item["time"], utc=True)
            normalized[asset] = item.sort_values("time").drop_duplicates("time", keep="last").reset_index(drop=True)
        return normalized
    frames_4h, frames_1d, frames_1w = chronological(frames_4h), chronological(frames_1d), chronological(frames_1w)
    report = {}
    portfolio_trades = {}
    for asset in sorted(set(frames_4h) & set(frames_1d) & set(frames_1w)):
        swing_diag, position_diag = {}, {}
        swing = _simulate_one(frames_4h[asset], frames_1d[asset], frames_4h[asset],
                              "SWING", slippage_bps, swing_diag)
        position = _simulate_one(frames_1d[asset], frames_1w[asset], frames_1d[asset],
                                 "POSITION", slippage_bps, position_diag)
        portfolio_trades[asset] = sorted(swing + position, key=lambda trade: trade["entry_time"])
        report[asset] = {
            "SWING": _metrics(swing), "POSITION": _metrics(position),
            "trade_diagnostics": {"SWING": trade_diagnostics(swing), "POSITION": trade_diagnostics(position)},
            "diagnostics": {"SWING": swing_diag, "POSITION": position_diag},
        }
    initial_prices = {
        asset: float(frame.iloc[0].close)
        for asset, frame in frames_4h.items()
        if frame is not None and len(frame) and float(frame.iloc[0].close) > 0
    }
    report["_PARITY"] = {"score_minimum": MIN_SCORE, "stop_atr_multiple": 2.8,
                         "partial_at_r": 1.0, "partial_fraction": 0.35,
                         "trailing_start_r": 1.5, "trailing_atr_multiple": 1.8,
                         "fee_bps_per_side": FEE * 10000,
                         "slippage_bps_per_side": float(slippage_bps),
                         "macro_historical_replay": False,
                         "aggregate_risk_limit": "DISABLED",
                         "latest_candles": {asset: {
                             "4h": str(frames_4h[asset].iloc[-1].time) if asset in frames_4h and len(frames_4h[asset]) else None,
                             "1d": str(frames_1d[asset].iloc[-1].time) if asset in frames_1d and len(frames_1d[asset]) else None,
                             "1w": str(frames_1w[asset].iloc[-1].time) if asset in frames_1w and len(frames_1w[asset]) else None,
                         } for asset in sorted(set(frames_4h) & set(frames_1d) & set(frames_1w))}}
    report["_PORTFOLIO"] = _simulate_portfolio(
        portfolio_trades, initial_cash=INITIAL["USD"],
        initial_holdings={k: v for k, v in INITIAL.items() if k != "USD"},
        initial_prices=initial_prices, frames_by_asset=frames_4h)
    return report

def _exit_scenario_summary(trades):
    summary = {}
    for multiple in ("1R", "1.5R", "2R"):
        outcomes = [float(t.get("counterfactual_fixed_targets", {}).get(multiple, {}).get("pnl", 0.0))
                    for t in trades]
        wins = sum(x for x in outcomes if x > 0)
        losses = abs(sum(x for x in outcomes if x < 0))
        summary[multiple] = {"trades": len(outcomes), "net_pnl_per_unit": sum(outcomes),
                             "profit_factor": wins / losses if losses else (math.inf if wins else 0.0)}
    return summary


def _metrics(trades):
    open_trades = [t for t in trades if t.get("is_open_at_end") or t.get("reason") == "FIM_DA_AMOSTRA"]
    closed_trades = [t for t in trades if not (t.get("is_open_at_end") or t.get("reason") == "FIM_DA_AMOSTRA")]
    trades = closed_trades
    values = [float(t["pnl_per_unit"]) for t in trades]
    wins = [x for x in values if x > 0]
    losses = [x for x in values if x < 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    equity, peak, max_dd = 0.0, 0.0, 0.0
    equity_r, peak_r, max_dd_r = 0.0, 0.0, 0.0
    r_values = [float(t.get("pnl_r", 0.0)) for t in trades]
    for value, r_value in zip(values, r_values):
        equity += value
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
        equity_r += r_value
        peak_r = max(peak_r, equity_r)
        max_dd_r = max(max_dd_r, peak_r - equity_r)
    return {"trades": len(values), "open_trades": len(open_trades),
            "open_trades_detail": open_trades, "open_unrealized_pnl_per_unit": sum(float(t.get("unrealized_pnl_per_unit", 0.0)) for t in open_trades),
            "wins": len(wins), "losses": len(losses),
            "win_rate_pct": (len(wins) / len(values) * 100.0) if values else 0.0,
            "profit_factor": (gross_win / gross_loss) if gross_loss else (math.inf if gross_win else 0.0),
            "net_pnl_per_unit": sum(values), "max_drawdown_per_unit": max_dd,
            "net_r": sum(r_values), "avg_r": (sum(r_values) / len(r_values)) if r_values else 0.0,
            "max_drawdown_r": max_dd_r,
            "avg_mfe_r": (sum(float(t.get("mfe_r", 0.0)) for t in trades) / len(trades)) if trades else 0.0,
            "avg_mae_r": (sum(float(t.get("mae_r", 0.0)) for t in trades) / len(trades)) if trades else 0.0,
            "avg_stop_distance_atr": (sum(float(t.get("stop_distance_atr", 0.0)) for t in trades) / len(trades)) if trades else 0.0,
            "avg_bars_to_mfe": (sum(int(t.get("bars_to_mfe", 0)) for t in trades) / len(trades)) if trades else 0.0,
            "avg_bars_to_mae": (sum(int(t.get("bars_to_mae", 0)) for t in trades) / len(trades)) if trades else 0.0,
            "avg_profit_capture_pct_of_mfe": (sum(float(t.get("profit_capture_pct_of_mfe", 0.0)) for t in trades if math.isfinite(float(t.get("profit_capture_pct_of_mfe", 0.0)))) / max(1, sum(math.isfinite(float(t.get("profit_capture_pct_of_mfe", 0.0))) for t in trades))) if trades else 0.0,
            "avg_mfe_giveback_pct": (sum(float(t.get("mfe_giveback_pct", 0.0)) for t in trades if math.isfinite(float(t.get("mfe_giveback_pct", 0.0)))) / max(1, sum(math.isfinite(float(t.get("mfe_giveback_pct", 0.0))) for t in trades))) if trades else 0.0,
            "exit_scenarios": _exit_scenario_summary(trades),
            "partial_trades": sum(bool(t.get("partial_taken")) for t in trades),
            "trailing_updates": sum(int(t.get("trailing_updates", 0)) for t in trades),
            "trades_detail": trades}
