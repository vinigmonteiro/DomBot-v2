# DomBot Intelligence 2.6.7 — GDELT Connectivity & Geopolitical Relevance (PAPER)

- Adiciona diagnóstico independente DNS/TCP/TLS/HTTP para GDELT após falha da fonte primária; o teste é separado da coleta de mercado e não altera sinais ou execução PAPER.
- Expõe por etapa status, duração, código HTTP, versão TLS e tipo/mensagem segura da exceção, sem credenciais nem query de negócio.
- Aumenta o timeout de leitura GDELT padrão para 20s (mínimo configurável 15s); permite `GDELT_CONNECT_TIMEOUT_SECONDS`, `GDELT_READ_TIMEOUT_SECONDS` e `GDELT_PROBE_TIMEOUT_SECONDS`.
- Torna o fallback BBC mais seletivo: exige publicação recente (24h por padrão), tema geopolítico e evidência textual de ação/evento; remove duplicatas por URL canônica e título e ordena pelo horário de publicação.
- Severidade do fallback é reclassificada com regras conservadoras; menções genéricas a guerra/conflito não elevam sozinhas o risco.
- A fonte BBC continua marcada como contexto auxiliar e nunca substitui a cobertura primária GDELT. A falha do GDELT continua explícita e mantém cautela/cobertura parcial.
- Não altera `/comandos`, estratégia, risco-base de 7%, limite de cinco posições, RR 2:1, carteira-base, stops, banco SQLite ou execução PAPER.

Validação: `python -m unittest discover -s tests -v`; conectividade real depende do ambiente Render.
