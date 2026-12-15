# DomBot Intelligence 2.3.1 — Operational Corrections (PAPER)

## Corrections
- The 15-minute automatic monitor now calls the PAPER engine regardless of whether a Telegram `chat_id` has been registered. A chat is required only for outbound notifications and scheduled reports.
- The monitor persists the latest cycle timestamp and status, plus the latest score-snapshot timestamp, for operational diagnosis.
- Telegram delivery failures are logged separately and do not mark a successfully completed market/engine cycle as failed.
- `/saude` now displays the last automatic cycle, its status, the latest score snapshot, and whether Telegram notifications are enabled.
- `/evolucao` and `/desempenho` now render actual line breaks instead of literal `\\n` text.
- `/relatorio` displays `PRÉ-ENTRADA` when the score is between 60 and 74 and the strategy marks it as pre-entry.
- `/diagnostico` no longer presents an absent bullish RSI divergence as a pending confirmation. It explicitly says when no divergence is detected.
- Momentum text distinguishes a negative MACD histogram that is rising (selling pressure is weakening) from confirmed positive/bullish momentum.

## Preserved constraints
- PAPER only; no real orders or exchange order endpoints.
- Assets: SOL, HYPE and BTC only.
- Initial reference wallet: 5 SOL, 5 HYPE, 0.01 BTC and US$200 cash; base holdings remain protected.
- Planned risk remains at 7% per operation, reduced only by the existing correlation multiplier.
- Maximum five simultaneous positions; minimum risk/reward 2:1.
- No leverage, borrowing, shorting, or fixed exposure caps.
- Existing strategy scoring and entry threshold are unchanged.

## Validation
- `python -m compileall -q app tests` — passed.
- `python -m unittest discover -s tests -v` — 20 tests passed.
- Tests include monitor execution without a registered chat and Telegram notification behavior when a chat is registered.
- Local tests do not validate live Render deployment, Telegram delivery, or exchange data availability.
