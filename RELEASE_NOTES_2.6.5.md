# DomBot Intelligence 2.6.5 — GDELT Request Path & Macro Diagnostics

- Centralizada a chamada GDELT em `_gdelt_request`, usando sessão HTTP isolada e timeout explícito connect/read (5/15s por padrão).
- Adaptador HTTP registra o argumento de timeout efetivamente recebido pela camada de transporte, sem registrar query string.
- Diagnóstico por fonte registra tentativas, host, timeout configurado e tipo/mensagem da exceção de transporte; query strings são removidas das mensagens de erro.
- `/saude` e `/macro` exibem número de tentativas e exceção de transporte quando disponível.
- Testes simulados verificam o timeout entregue ao helper de transporte, retries e diagnóstico de falha.
- Estratégia, limites de risco, carteira, posições, persistência SQLite e formatação de `/comandos` permanecem inalterados.
- PAPER ONLY. Não houve teste de conectividade live com GDELT neste ambiente.
