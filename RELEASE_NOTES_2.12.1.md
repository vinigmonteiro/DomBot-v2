# DomBot Intelligence 2.12.1 — PAPER

## Volume audit across three spot venues
- Adds Binance Spot as an independent volume reference alongside Hyperliquid and Coinbase.
- Compares each venue's relative volume using its own 20 preceding closed candles, synchronized by candle timestamp.
- Reports per-venue ratios and pairwise divergence; raw exchange volumes are never added or compared directly.
- Audit is read-only: volume divergence does not change score, eligibility, or entry rules.
- Adds per-venue caching and partial-source reporting so one unavailable venue does not hide the others.

## Aggregate risk ceiling removed
- Removes the portfolio-wide 5% aggregate stop-risk cap from strategy sizing and atomic position creation.
- Retains per-trade risk (RISK_PER_TRADE), 15% maximum allocation per trade, maximum five open positions, minimum 2:1 RR, cash checks, correlation adjustment, macro risk reduction, execution-quality checks, and spot-only PAPER mode.
- `/risco` continues to display estimated aggregate stop exposure as information, explicitly stating that no aggregate ceiling is applied.
- Backtest portfolio replay no longer applies an aggregate-risk ceiling; legacy function argument remains accepted for compatibility.

## Data safety
- No SQLite schema migration, reset, wallet reset, position deletion, or historical ledger rewrite.
- No real orders or leverage.
