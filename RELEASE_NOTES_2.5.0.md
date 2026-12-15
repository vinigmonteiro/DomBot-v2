# DomBot Intelligence 2.5.0 — Dual-source market validation (PAPER)

## Market data
- Hyperliquid Spot (USDC) remains the primary source for indicators and volume.
- Binance Spot (USDT) is queried in parallel as an independent validation source.
- Assets: SOLUSDT, HYPEUSDT and BTCUSDT; symbols are checked against Binance `exchangeInfo` and must be active Spot markets.
- Public market data uses `https://data-api.binance.vision`; no API key or trading permission is configured.
- Only closed, fresh, structurally valid candles are accepted.
- Validation requires at least three synchronized candle closes per asset/timeframe.
- Maximum allowed absolute close-price divergence is 1.00% across the synchronized sample.
- If either provider fails, timestamps do not align, or divergence exceeds the threshold, that asset is unavailable to new entries. No silent fallback.
- Hyperliquid remains the indicator/volume series. Exchange volumes are not added or compared directly.

## Telegram
- `/saude` reports both providers, resolved pairs and maximum observed divergence for 15m and 1h.
- 4h remains aggregated from validated closed 1h candles.

## Preserved behavior
- PAPER-only; no exchange order endpoints, real orders, leverage, shorting or loans.
- 7% planned risk per trade, maximum five positions, minimum 2:1 risk/reward.
- Existing adaptive strategy, filters, scores, wallet-base separation and opportunity lifecycle remain unchanged.

## Validation
- Python compilation: passed.
- Unit tests: 40 passed.
- Live external API access could not be tested from the build environment; verify both providers on Render using `/saude` after deployment.
