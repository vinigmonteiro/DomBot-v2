DomBot Intelligence 2.7.0 — PAPER ONLY

## Versão 2.7.0 — Resiliência das fontes macroeconômicas

Ajusta o timeout mínimo de conexão GDELT para permitir a negociação TLS (o handshake ocorre na fase de conexão), amplia o probe independente e registra ALPN/SNI quando disponíveis. Isola as consultas BEA de PCE e PIB para que uma falha HTTP 503 em T10101 não descarte observações válidas de PCE; erros parciais são expostos como BEA PARTIAL. Consulte `RELEASE_NOTES_2.7.0.md`.

Não altera `/comandos`, estratégia, risco-base, limite de posições, RR, carteira-base, stops, banco SQLite ou execução PAPER.
