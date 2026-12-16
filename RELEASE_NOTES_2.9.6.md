# DomBot Intelligence 2.9.6 — Three-source backtest consensus (PAPER)

## What changed
- Backtest-only recovery for historical Hyperliquid/Binance OHLC divergence.
- Coinbase is fetched for the exact anomalous window and aligned by UTC candle timestamp.
- A historical candle is eligible for reference substitution only when Binance and Coinbase agree within 1.00% on each OHLC field (open, high, low, close).
- For confirmed timestamps, the backtest series uses Binance OHLCV; Coinbase corroborates OHLC. Venue-specific volume is not compared.
- Missing candles, duplicate timestamps, malformed OHLC, Binance/Coinbase disagreement, or a divergent latest candle fail closed.
- Original Hyperliquid/Binance frames are not mutated. Live indicators, signals, market snapshots and execution remain unchanged and do not use the consensus repair.
- Backtest report identifies each repaired timestamp and both divergence percentages.

## Safety
- PAPER only; no order execution added.
- No portfolio reset, SQLite migration, risk parameter change, or live-source replacement.
- This consensus is a research/backtest data policy, not proof of an exchange's absolute correctness.
