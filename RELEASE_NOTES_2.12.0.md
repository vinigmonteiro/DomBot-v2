# DomBot Intelligence 2.12.0 — Market-Relevant Macro Intelligence

## Scope
- PAPER only. No live orders, wallet execution, strategy, technical entry criteria, score threshold, risk limits, or portfolio behavior changed.
- Macro/news ingestion now applies a strict financial-market relevance gate before events reach `/macro`, risk classification, or persistent news history.
- Irrelevant geopolitical/local-crime/social/political headlines are excluded unless the story has a concrete and plausible transmission channel to financial markets (energy, oil/gas, shipping routes, trade/supply chains, sanctions with financial/trade implications, rates, FX, banking/liquidity, sovereign debt, regulation, or crypto markets).
- Official FED, BLS and BEA policy releases and macroeconomic observations remain eligible as financial context.
- Crypto market, regulatory, ETF, exchange, stablecoin, blockchain and asset-specific events remain eligible.
- Each retained event includes an explicit market-relevance marker, impact channel, and direction `INDEFINIDO`; the classifier does not invent bullish/bearish causality.
- BBC RSS remains context-only fallback and is subject to the same market-relevance filter; it never counts as primary GDELT coverage.
- Historical macro news rows are pruned against the new relevance policy when `/macro` records events or `/noticias` displays history. The SQLite schema and trading/portfolio tables are unchanged.
- Existing source freshness, stale-cache, GDELT circuit breaker, and conservative risk policy are preserved.

## Validation
- Full automated suite: 173 tests passed; Python compilation passed.
- Added/updated tests for irrelevant local geopolitical stories, market-linked geopolitical events, BBC fallback filtering, and existing official macro data paths.
