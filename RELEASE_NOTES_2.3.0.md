# DomBot Intelligence 2.3.0 — Adaptive Monitoring (PAPER)

## Included
- Explicit pre-entry state for heuristic scores from 60 through 74; this is informational and never bypasses the 75-point entry threshold.
- MACD histogram acceleration normalized by ATR, included in trend/reversal scoring and Telegram diagnostics.
- Heuristic bullish RSI divergence detector based on a lower recent price low with a higher RSI low.
- Correlation-aware position sizing: reduce planned risk to 75% when maximum observed 15m return correlation with an open bot position is at least 0.70, or 50% at/above 0.85. Never increases the 7% planned risk.
- Persistent score snapshots, one per asset per closed 15m candle, with SQLite uniqueness protection.
- `/evolucao` Telegram command for recent score sequences.
- `/desempenho` includes score sample counts, peaks, near-entry counts, threshold hits, and eligible samples.
- Snapshot collection continues during paused state and when the maximum position count is reached, provided all required market timeframes are available.

## Preserved constraints
- PAPER only; no exchange order endpoints or real orders.
- SOL, HYPE and BTC only.
- Initial wallet remains 5 SOL, 5 HYPE, 0.01 BTC and US$200 cash; base holdings are not automatically sold or stopped.
- Planned risk maximum remains 7% per trade; correlation can reduce it.
- Maximum five open positions, minimum RR 2:1.
- No leverage, borrowing, shorting, or fixed per-asset/total exposure caps.

## Limitations
- Momentum, divergence and correlation are heuristic diagnostics, not validated predictive signals.
- Correlation uses recent closed 15m returns and can be unstable with changing market regimes.
- Score snapshots begin at deployment; no historical backfill is performed.
- No walk-forward backtest or statistically validated profitability claims are included.
