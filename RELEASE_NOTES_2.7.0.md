# DomBot Intelligence 2.7.0 — Macro Source Resilience (PAPER)

## GDELT transport
- Increased the minimum connect timeout to 15 seconds because TLS negotiation is part of the connection phase; an older 5-second Render setting could expire before the 20-second response-read timeout applied.
- Increased the independent connectivity probe timeout floor to 10 seconds (default 15 seconds).
- Added explicit HTTP/1.1 ALPN to the diagnostic TLS probe while retaining SNI and certificate verification.
- Exposes negotiated TLS version, cipher, ALPN and SNI hostname when the handshake succeeds.

## BEA resilience
- PCE and GDP tables are fetched independently. A 503 on NIPA/T10101 no longer discards successful PCE observations from NIUnderlyingDetail/U20304.
- Increased BEA retry attempts to four with bounded exponential backoff and Retry-After support.
- Partial table failures are surfaced as BEA PARTIAL with explicit table-level errors; partial valid data remains visible and counts only as an available official source when at least one fresh observation was returned.
- Full failure continues to use the existing bounded stale cache policy; stale data does not count as current coverage.

## Preserved
- PAPER-only operation, market sources, strategy, risk settings, position limits, stops, SQLite path, Telegram commands and `/comandos` unchanged.
- BBC remains editorial context only and never substitutes for GDELT primary coverage.
