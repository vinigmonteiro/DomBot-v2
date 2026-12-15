# DomBot Intelligence 2.6.6 — GDELT Transport Diagnostics & Geopolitical RSS Fallback (PAPER)

- Converte explicitamente o timeout `(connect, read)` em `urllib3.util.Timeout` na camada do adaptador e registra os valores efetivos `connect_timeout` e `read_timeout` entregues ao transporte.
- Registra duração individual e total das tentativas, cadeia de exceções, presença/host de proxy sem credenciais e host de destino sem query string.
- Mantém duas tentativas GDELT e não altera a estratégia nem os parâmetros de risco.
- Adiciona BBC World RSS como fonte secundária de contexto geopolítico somente quando GDELT falha. Filtra notícias por termos geopolíticos e janela de até 48h.
- A fonte alternativa aparece separadamente como `GDELT fallback`, é marcada `CONTEXT_ONLY_NOT_PRIMARY_COVERAGE` e não conta como fonte primária disponível. A cobertura permanece parcial e o multiplicador conservador de 0,75x continua aplicado quando GDELT está indisponível.
- Cache GDELT, se utilizado, permanece marcado como stale e não conta como cobertura disponível.
- Não altera `/comandos`, estratégia, risco-base de 7%, limite de cinco posições, RR 2:1, carteira-base, stops ou banco SQLite.
- PAPER ONLY. Testes de rede são simulados; a conectividade real com GDELT/BBC depende do ambiente Render.

Validação: `python -m unittest discover -s tests -v`.
