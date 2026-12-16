# DomBot Intelligence 2.9.9 — Trade Excursion & Risk-Normalized Diagnostics

- Added per-trade MFE/MAE in price, percentage, and initial-risk (R) units.
- Added initial stop distance in ATR units.
- Added aggregate net R, average R, max drawdown in R, and average MFE/MAE/stop ATR.
- Added a descriptive RSI >= 70 counterfactual comparison. It is diagnostic only and does not alter eligibility or execution.
- Expanded Telegram `/backtest` with the new diagnostics.
- Preserved all entry/exit rules, score threshold, risk controls, portfolio state, and PAPER-only execution.
- Metrics remain research diagnostics and do not represent portfolio-level returns; historical sizing, shared cash, and cross-asset concurrency remain outside this simulator.
- MFE/MAE use the full high/low range of each observed open-position candle; OHLC data cannot establish the intrabar path, so excursions are descriptive estimates.
