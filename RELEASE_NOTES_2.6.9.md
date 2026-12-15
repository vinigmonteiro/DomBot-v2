# DomBot Intelligence 2.6.9 — GDELT Transport Instrumentation & BBC RSS Parsing (PAPER)

- Convert the configured GDELT `(connect, read)` tuple explicitly into the urllib3 `Timeout` object at the Requests adapter boundary. Record the effective connect/read/total values and Requests/urllib3 versions so production logs show the timeout object actually handed to the transport.
- Preserve the configured 5s connect / 20s read policy. Do not disable TLS certificate verification, do not add an unverified SSL fallback, and do not treat a failed probe as successful coverage.
- Expand the independent DNS/TCP/TLS/HTTP probe with resolved addresses, TLS handshake duration, certificate-presence indication, HTTP response duration, and the concrete exception message for failed stages. The probe still uses normal certificate verification.
- Expose the TLS/HTTP stage exception in `/saude` and `/macro`, along with Requests/urllib3 runtime versions.
- Expand BBC fallback recognition to concrete diplomatic and geopolitical actions (warnings, agreements, sanctions imposed/lifted, talks, deployments, evacuations, etc.) while retaining the strict publication-age gate and URL/title deduplication.
- Normalize RSS publication dates using ISO-8601, RFC-822, and Dublin Core `dc:date`; track dated action matches separately so zero-result diagnostics identify whether items were filtered by action or date.
- BBC remains context-only and never substitutes for GDELT primary coverage. Macro caution remains fail-closed when GDELT is unavailable.
- No changes to `/comandos`, trading strategy, 7% base risk, five-position limit, RR 2:1, portfolio base, stops, SQLite schema/path, Telegram settings, or PAPER-only execution.

Validation: Python compilation and automated tests are run locally. The local environment has no network access and lacks the pinned `feedparser` package; the engine-isolation tests are run with an import-only stub because those tests mock the news fetcher. Live GDELT TLS/HTTP behavior can only be confirmed from the deployed Render worker.
