"""Leakage-aware walk-forward simulator for the adaptive PAPER strategies.

Uses only candles available at each decision timestamp. Entries occur on the next
bar open; stop wins when stop and target are both touched in one OHLC bar.
Fees and configurable conservative slippage are charged on both sides.
"""
from __future__ import annotations

import math
import pandas as pd
from .strategy import evaluate
from .store import FEE
from .config import RR


def _simulate_one(fast, slow, confirm, mode, slippage_bps=10.0):
    trades = []
    min_bars = 60
    if fast is None or slow is None or confirm is None:
        return trades
    fast = fast.sort_values("time").reset_index(drop=True)
    slow = slow.sort_values("time").reset_index(drop=True)
    confirm = confirm.sort_values("time").reset_index(drop=True)
    if len(fast) <= min_bars + 1:
        return trades
    i = min_bars
    while i < len(fast) - 1:
        signal_time = pd.Timestamp(fast.iloc[i].time)
        slow_cut = slow.loc[slow.time <= signal_time]
        confirm_cut = confirm.loc[confirm.time <= signal_time]
        if len(slow_cut) < min_bars or len(confirm_cut) < min_bars:
            i += 1
            continue
        try:
            result = evaluate("BACKTEST", fast.iloc[:i + 1], slow_cut, confirm_cut, mode=mode)
        except Exception:
            i += 1
            continue
        if not result.get("eligible") or int(result.get("score", 0)) < 75:
            i += 1
            continue
        entry_bar = fast.iloc[i + 1]
        raw_entry = float(entry_bar.open)
        slip = max(0.0, float(slippage_bps)) / 10000.0
        entry = raw_entry * (1 + slip)
        atr = float(result["fast"]["atr"])
        stop_multiple = 2.0 if mode == "DAY" else 2.8
        stop = entry - stop_multiple * atr
        if stop <= 0 or stop >= entry:
            i += 1
            continue
        risk_unit = (entry - stop) + (entry + stop) * FEE
        target = (entry * (1 + FEE) + RR * risk_unit) / (1 - FEE)
        exit_price, reason, exit_index = None, "FIM_DA_AMOSTRA", len(fast) - 1
        for j in range(i + 1, len(fast)):
            bar = fast.iloc[j]
            low, high, opn = float(bar.low), float(bar.high), float(bar.open)
            if low <= stop:
                exit_price = min(stop, opn) * (1 - slip)
                reason, exit_index = "STOP", j
                break
            if high >= target:
                exit_price = max(target, opn) * (1 - slip)
                reason, exit_index = "TARGET", j
                break
        if exit_price is None:
            exit_price = float(fast.iloc[-1].close) * (1 - slip)
        pnl = (exit_price * (1 - FEE)) - (entry * (1 + FEE))
        pnl_pct = pnl / (entry * (1 + FEE)) * 100.0
        trades.append({"entry_time": str(entry_bar.time), "exit_time": str(fast.iloc[exit_index].time),
                       "entry": entry, "exit": exit_price, "pnl_per_unit": pnl,
                       "pnl_pct": pnl_pct, "reason": reason, "score": int(result["score"])})
        # One position at a time per asset/strategy; next decision occurs after exit.
        i = max(i + 1, exit_index + 1)
    return trades


def walk_forward(frames_15m, frames_1h, frames_4h, frames_1d, slippage_bps=10.0):
    """Run independent DAY and SWING walk-forward simulations for each asset."""
    report = {}
    for asset in sorted(set(frames_15m) & set(frames_1h) & set(frames_4h) & set(frames_1d)):
        day = _simulate_one(frames_15m[asset], frames_1h[asset], frames_4h[asset], "DAY", slippage_bps)
        swing = _simulate_one(frames_4h[asset], frames_1d[asset], frames_4h[asset], "SWING", slippage_bps)
        report[asset] = {"DAY": _metrics(day), "SWING": _metrics(swing)}
    return report


def _metrics(trades):
    values = [float(t["pnl_per_unit"]) for t in trades]
    wins = [x for x in values if x > 0]
    losses = [x for x in values if x < 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return {"trades": len(values), "wins": len(wins), "losses": len(losses),
            "win_rate_pct": (len(wins) / len(values) * 100.0) if values else 0.0,
            "profit_factor": (gross_win / gross_loss) if gross_loss else (math.inf if gross_win else 0.0),
            "net_pnl_per_unit": sum(values), "max_drawdown_per_unit": max_dd,
            "trades_detail": trades}
