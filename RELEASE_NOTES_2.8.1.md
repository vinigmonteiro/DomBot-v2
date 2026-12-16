# DomBot Intelligence 2.8.1 — PAPER accounting and risk update

- Planned maximum risk per trade default raised from 7% to 10% of current portfolio equity, before conservative macro/correlation multipliers.
- Maximum position allocation remains 15% of portfolio equity.
- Initial wallet inventory has zero acquisition cost basis by explicit portfolio policy.
- Wallet inventory sales are included in realized PAPER P&L as gross proceeds less execution fee.
- `/desempenho` separates realized/unrealized results for DAY, SWING, and initial wallet inventory.
- Opportunity sample statistics now include DAY/SWING breakdowns while preserving aggregate per-asset totals.
- Existing portfolio reset marker and reset balances are not changed; no second reset is performed.
- PAPER only; no exchange order endpoints or real execution.

## Deployment note
If Render has `RISK_PER_TRADE` explicitly set to `0.07`, change it to `0.10` in the service environment before deploying. The environment variable overrides the code default.
