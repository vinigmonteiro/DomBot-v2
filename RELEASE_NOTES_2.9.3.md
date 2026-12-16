# DomBot Intelligence 2.9.3 — Wallet P&L Accounting Integrity

## Scope
- Initial-wallet liquidations (`WALLET_SELL`) are excluded from realized trading P&L.
- Wallet sale proceeds continue to update PAPER cash and asset balances and remain in the operation history.
- Net liquidation proceeds and associated fees are reported separately from trading P&L.
- DAY and SWING realized P&L continue to come from bot-managed positions.
- No portfolio reset, balance reseed, trade deletion, or historical transaction rewrite is performed.

## Validation
- Added regression coverage proving initial-wallet sales do not affect realized/unrealized trading P&L.
- Added coverage proving bot-managed position exits continue to count toward realized trading P&L.
- Updated the prior zero-basis wallet-sale test to enforce the new accounting rule.
- Full test suite: 116 passed.

## Deployment
This is a PAPER-only accounting/reporting update. Deploy as a new build and verify `/desempenho`, `/resultado`, `/carteira`, and `/operacoes` after startup. Existing database history and balances are preserved.
