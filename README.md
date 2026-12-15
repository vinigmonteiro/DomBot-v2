DomBot Intelligence 2.7.1 — PAPER ONLY

## Versão 2.7.1 — Resiliência GDELT e segurança de logs

Implementa circuit breaker persistente para HTTP 429 e falhas HTTP 5xx/transporte do GDELT, cache de notícias primárias persistido na tabela `state` do SQLite existente, e diagnóstico do estado/tempo restante do cooldown em `/macro`. HTTP 429 não provoca retry nem probe imediato. Cache antigo é apresentado apenas como contexto e nunca conta como fonte primária disponível.

Reduz logs de transporte HTTPX/HTTPCore e aplica mascaramento de tokens Telegram nos registros formatados. Não altera `/comandos`, estratégia, risco-base, limite de posições, RR, carteira-base, stops, dados das posições nem execução PAPER. Consulte `RELEASE_NOTES_2.7.1.md`.

## Versão anterior 2.7.0

Ajusta o timeout mínimo de conexão GDELT para permitir a negociação TLS (o handshake ocorre na fase de conexão), amplia o probe independente e registra ALPN/SNI quando disponíveis. Isola as consultas BEA de PCE e PIB para que uma falha HTTP 503 em T10101 não descarte observações válidas de PCE; erros parciais são expostos como BEA PARTIAL. Consulte `RELEASE_NOTES_2.7.0.md`.
