# DomBot Intelligence 2.12.14 — Three-source OHLC consensus (PAPER)

## Corrections
- When Hyperliquid and Binance disagree on OHLC, Coinbase is fetched for the same historical window and checked candle-by-candle.
- A candle is accepted only when at least two venues agree within the existing 1.00% OHLC threshold. If Hyperliquid is the outlier, its OHLC is replaced by the agreeing venue's OHLC; Hyperliquid volume is retained because venue volumes are not comparable.
- If there is no unambiguous two-source consensus, any source has missing/duplicate/out-of-order candles, or timestamps/windows differ, the asset/timeframe is blocked (fail-closed).
- The three-source check is isolated per asset/timeframe. A data problem in SOL 4h does not directly block HYPE 4h or BTC 1d.
- Status records consensus repairs, outlier venue, confirming venues, and the original two-source validation error.
- Existing Coinbase fallback remains for a single primary venue outage. Coinbase alone can never validate a source.

## Important market-data limitation
- Coinbase USD, Binance USDT and Hyperliquid spot are different markets. Two-source agreement within 1.00% is a conservative corroboration rule, not proof that one venue is universally correct. No majority/no exact timestamp alignment means no analysis or entry.

## Preserved
- PAPER-only operation; Swing + Position; Day Trade disabled.
- No changes to risk parameters, portfolio, SQLite schema, positions, ledger, or persistent storage configuration.
