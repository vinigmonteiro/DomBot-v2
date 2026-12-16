# DomBot Intelligence 2.11.7 — Coinbase rate-limit resilience

## Scope
- PAPER only; no live order or wallet execution changes.
- Swing and Position remain enabled; Day Trade remains disabled.
- No changes to entry score, strategy filters, risk settings, portfolio, or SQLite schema/data.

## Coinbase reliability
- All Coinbase candle requests now pass through one process-wide serialized request gate.
- Enforces a minimum interval between requests to reduce request bursts.
- HTTP 429 opens a shared cooldown; honors `Retry-After` as seconds or HTTP date, with a conservative configurable fallback when absent.
- No immediate retry after HTTP 429; calls during cooldown fail fast with `COINBASE_UNAVAILABLE_RATE_LIMIT`.
- Volume diagnostics use single-flight cache refresh per asset/timeframe so concurrent scanner workers do not duplicate the same Coinbase request.
- Coinbase volume remains read-only diagnostics: it is never added to Hyperliquid volume and never changes score or entry eligibility.
- Coinbase remains required only when it is genuinely needed as a contingency validator after one primary source fails. In that case, inability to validate continues to fail closed.

## Configuration
- `COINBASE_MIN_REQUEST_INTERVAL_SECONDS` (default `0.5`, minimum `0.2`).
- `COINBASE_429_DEFAULT_COOLDOWN_SECONDS` (default `300`, minimum `60`); overridden by valid `Retry-After`.

## Validation
- Added tests for HTTP 429 cooldown, Retry-After seconds/date, no repeated request during cooldown, and normal request flow.
