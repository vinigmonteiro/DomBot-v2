# DomBot Intelligence 2.6.0 — Macro & Geopolitical Intelligence (PAPER)

## Fontes gratuitas consultadas
- Federal Reserve: feed RSS oficial de política monetária e comunicados.
- BLS: feed RSS oficial e API pública v1 sem chave para taxa de desemprego, payroll não agrícola e CPI.
- BEA: calendário oficial para Personal Income and Outlays/PCE e GDP.
- GDELT DOC 2.0: busca de notícias geopolíticas recentes, sem chave.

## Novos comandos
- `/macro`: força uma consulta e mostra cobertura das fontes, estado de risco, multiplicador e eventos recentes.
- `/noticias`: lista eventos macroeconômicos/geopolíticos persistidos no SQLite.
- `/comandos`: inclui as descrições dos novos comandos.
- `/saude`: informa a última coleta macro, cobertura e estado.

## Efeito no motor PAPER
- O contexto macro não cria sinais, não altera score técnico, não altera filtros de entrada e não aumenta risco.
- Sem alerta classificado e com todas as cinco fontes disponíveis: multiplicador 1.00x.
- Manchetes classificadas como risco moderado ou cobertura parcial: multiplicador 0.75x.
- Manchetes classificadas como risco alto: multiplicador 0.50x.
- Se todas as cinco fontes falharem, ou ocorrer erro inesperado no módulo, novas entradas são bloqueadas.
- Posições existentes continuam com monitoramento de stop, alvo e proteção.
- O multiplicador é aplicado ao risco planejado de 7%, sempre para baixo; risco-base, RR mínimo, limite de posições e carteira-base permanecem intactos.

## Persistência e confiabilidade
- Eventos com URL são persistidos no SQLite, com deduplicação por URL.
- Cache de coleta de 15 minutos para reduzir chamadas.
- GDELT é consultado uma vez por ciclo de coleta.
- Timeouts explícitos em todas as requisições.
- Falhas de fonte são exibidas como cobertura parcial; ausência de dados não é tratada como evidência de cenário neutro.
- Classificação de manchetes é heurística, não confirma causalidade, não compara dado divulgado com consenso e não substitui confirmação editorial.

## Não incluído nesta versão
- FRED (API key gratuita opcional ainda não integrada).
- Calendário com consenso de mercado e surpresa estatística.
- Classificação semântica avançada ou confirmação de eventos por múltiplas agências.
- Alterações em estratégia técnica, pontuação, filtros, parâmetros de risco ou execução real.

## Validação
- Compilação Python: aprovada.
- Testes unitários: 48 aprovados.
- Teste de conectividade real aos feeds/APIs: pendente no Render; o ambiente de build não tem acesso externo para validação ao vivo.
