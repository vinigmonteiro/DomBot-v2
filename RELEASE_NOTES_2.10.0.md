# DomBot Intelligence 2.10.0 — Portfolio Replay & Exit Research

## New research diagnostics
- MFE/MAE now include elapsed candle counts and timestamps of the observed extrema.
- Added average profit capture relative to MFE.
- Added counterfactual fixed-target studies at 1R, 1.5R and 2R, with the original initial stop retained; stop wins same-candle conflicts.
- These exit scenarios are research-only and do not change PAPER position management.

## Shared-cash portfolio replay
- Combines independently generated asset/strategy signals chronologically.
- Applies shared cash, maximum five concurrent positions, 15% notional allocation per position, 10% planned risk per trade and 5% aggregate open stop-risk budget.
- Marks initial inventory (5 SOL, 5 HYPE, 0.01 BTC) using each asset's first available 15m close; starts with USD 600 cash.
- Reports accepted/rejected trades, ending equity, realized P&L and drawdown.

## Important model limitations
- Signals and trade paths are still generated independently per asset/strategy before portfolio constraints are applied; this is not a fully joint event-driven signal engine.
- Initial inventory is marked into equity but reserved and not sold or used as cash collateral in this replay.
- Portfolio equity is not marked to market continuously between entry/exit events.
- Counterfactual fixed-target scenarios are all-in/all-out, keep the initial stop, and do not model partial exits or trailing.
- OHLC data cannot reveal intrabar path; stop has priority when both stop and target are touched in the same candle.
- All additions are diagnostic/backtest-only. Live PAPER entry/exit criteria, wallet state, risk configuration and exchange integrations remain unchanged.
