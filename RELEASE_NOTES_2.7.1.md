# DomBot Intelligence 2.7.1 — GDELT Rate-Limit Resilience & Log Security

## Escopo

- Circuit breaker persistente para GDELT: HTTP 429 abre cooldown padrão de 30 minutos; falhas HTTP 5xx e de transporte usam cooldown padrão de 10 minutos.
- HTTP 429 não dispara retry imediato nem probe de conectividade adicional.
- Cache GDELT e estado do circuit breaker são persistidos na tabela `state` do SQLite já existente (`DB_PATH`), sem criar outro banco ou alterar tabelas de trades/posições.
- Cache vencido/indisponível continua explicitamente marcado como contexto e nunca conta como fonte primária disponível.
- Diagnóstico `/macro` passa a informar estado do circuit breaker e tempo restante do cooldown.
- Logs HTTPX/HTTPCore rotineiros são reduzidos e filtro global mascara tokens Telegram em mensagens formatadas.
- Mantido modo PAPER, estratégia, risco, posições, carteira-base, comandos e agendamentos.

## Variáveis opcionais

- `GDELT_429_COOLDOWN_SECONDS=1800` (mínimo efetivo: 900).
- `GDELT_ERROR_COOLDOWN_SECONDS=600` (mínimo efetivo: 300).

Não é necessário adicionar variáveis novas ao Render; os defaults já cobrem a atualização.
