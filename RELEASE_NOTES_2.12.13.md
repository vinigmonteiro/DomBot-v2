# DomBot Intelligence 2.12.13 — Coinbase pagination and 1m synchronization (PAPER)

## Corrections
- Coinbase historical pagination now advances to the first bucket after the previous inclusive page boundary, preventing artificial duplicate timestamps between adjacent requests.
- Coinbase candles are no longer silently deduplicated at the end of a historical fetch. Genuine duplicates remain rejected by the shared OHLCV parser.
- One-minute cross-source validation tolerates a maximum one-candle publication lag by validating only the complete consecutive common closed window. The lagging source defines the common endpoint; no missing candles are bridged.
- Timestamp differences larger than one minute, and any timestamp mismatch on intervals other than 1m, continue to fail closed.
- OHLC divergence threshold remains 1.00%. Third-source audit remains diagnostic only and cannot select a source or unblock entries/backtests automatically.

## Preserved
- PAPER-only operation; Swing + Position; Day Trade disabled.
- No changes to strategy, risk parameters, portfolio, SQLite schema, positions, ledger, or persistent storage configuration.
