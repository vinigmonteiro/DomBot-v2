# DomBot Intelligence 2.6.8 — GDELT Transport Root Cause (PAPER)

- Remove custom pre-conversion of GDELT timeout tuples. The request now passes the original `(connect, read)` tuple through the adapter so Requests performs its native conversion immediately before urllib3 transport.
- Transport diagnostics record the exact timeout tuple received by Requests' adapter and compare it with the configured values; no timeout object is reused between attempts.
- Rebuild the independent connectivity probe so DNS, TCP, TLS handshake, and HTTP response are measured as separate stages. The TLS socket receives an explicit timeout before `do_handshake()`, preventing handshake failures from being confused with HTTP response timeouts.
- Add cipher/TLS-version details on successful handshake without weakening certificate verification.
- Add BBC fallback filter counters (feed items, geopolitical matches, concrete-action matches, recent matches, selected items) so an empty fallback can be attributed to feed availability or filtering.
- Expand the fallback's concrete-event vocabulary conservatively and preserve freshness limits, URL/title deduplication, and context-only status.
- No changes to trading strategy, 7% base risk, five-position limit, RR 2:1, portfolio base, stops, SQLite schema/path, Telegram commands, or PAPER-only execution.

Validation: Python compilation and full unit test suite are run for this package. Live GDELT connectivity must still be confirmed from the deployed Render worker.
