# DomBot Intelligence 2.9.7 — Backtest lifecycle fidelity (PAPER)

## Corrections
- Swing evaluation now uses 4h as its decision timeframe and 1d as the sole independent higher-timeframe confirmation. The 4h decision series is no longer scored a second time as its own confirmation.
- Walk-forward simulator now models the PAPER trade-management lifecycle:
  - entry at the next candle open;
  - conservative slippage and fees on each fill;
  - stop-first handling when stop and target are both touched;
  - 35% partial realization at +1R;
  - break-even stop on the remaining 65% after the partial;
  - ATR trailing stop (close - 1.8 ATR) after +1.5R, applied to subsequent candles;
  - Day Trade liquidation at the first 15m candle close that reaches 23:45 Brasília.
- Evaluation and management exceptions are counted and exposed in report diagnostics instead of being silently discarded.
- Backtest report displays partial trades and trailing updates.

## Important scope limitation
- Metrics remain per-unit research metrics. This version does not yet simulate shared portfolio cash, historical position sizing, concurrent cross-asset positions, the five-position cap, or the aggregate portfolio stop-risk budget. It must not be interpreted as a portfolio return or used as proof of live profitability.
- The strategy thresholds, risk settings, live signal engine, and execution engine are unchanged.

## Safety
- PAPER only; no real order execution added.
- No SQLite schema migration, portfolio reset, or wallet balance modification.
- Three-source historical consensus from 2.9.6 is preserved.
