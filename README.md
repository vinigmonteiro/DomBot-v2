DomBot Intelligence 2.6.8 — PAPER ONLY

## Versão 2.6.8 — Diagnóstico de conectividade GDELT e relevância geopolítica

Adiciona uma verificação independente em camadas DNS/TCP/TLS/HTTP quando a fonte GDELT falha, com resultados exibidos em `/macro` e `/saude`. O timeout de leitura padrão passa a 20 segundos. O fallback BBC exige evento geopolítico concreto e publicação nas últimas 24 horas, deduplica URLs/títulos e usa classificação de severidade mais conservadora. A BBC continua sendo contexto auxiliar, nunca cobertura primária.

Não altera `/comandos`, estratégia, risco-base, limite de posições, RR, carteira-base, stops, banco SQLite ou execução PAPER. Consulte `RELEASE_NOTES_2.6.8.md`.
