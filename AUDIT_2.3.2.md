# Relatório de auditoria — DomBot Intelligence 2.3.1

## Escopo
Revisão estática do pacote 2.3.1, inspeção dos módulos de mercado, estratégia, execução PAPER, persistência SQLite, Telegram, configuração, Docker/Render e testes. Não houve acesso ao ambiente Render nem chamadas autenticadas ao Telegram.

## Achados e correções da versão 2.3.2

| Severidade | Achado | Tratamento |
|---|---|---|
| Alta | `/saude` validava apenas 15m, embora o motor dependa também de 1h e 4h. Podia exibir saúde parcial como se fosse integral. | Corrigido: saúde verifica 15m, 1h e agregação 4h. |
| Alta | O monitor marcava `OK` mesmo quando `cycle()` retornava erros parciais de dados/avaliação. | Corrigido: status `DEGRADADO`, `SEM SNAPSHOT`, `OK` ou `ERRO`. |
| Média | O monitor só registrava horário e status, sem duração e quantidade de snapshots do ciclo. | Corrigido: métricas adicionais em SQLite e `/saude`. |
| Média | Primeira execução do monitor ocorria após 60 segundos e não havia log explícito do agendamento. | Corrigido: primeira execução após 10 segundos e log de agendamento. |
| Média | Consultas de mercado eram sequenciais, aumentando a duração do ciclo. | Corrigido: consultas concorrentes com erro isolado por ativo. |
| Média | Requisições HTTP e RSS não tinham timeout explícito uniforme. | Corrigido: timeout de conexão/leitura para provedores e RSS. |
| Média | SQLite não configurava WAL/busy timeout explicitamente. | Corrigido: WAL e busy timeout. |
| Baixa | Logs de inicialização não tinham formato/nível padronizado. | Corrigido no entrypoint. |

## Pontos que passaram na revisão
- O código da estratégia é long-only e o motor usa endpoints públicos de leitura.
- Não foram encontrados endpoints de envio de ordens, alavancagem ou short.
- A carteira-base é separada das posições controladas pelo bot no ledger.
- O fechamento parcial contabiliza taxa de entrada alocada e taxa de saída.
- Stops não são alargados pela função de atualização.
- Se stop e alvo forem tocados no mesmo candle, a simulação prioriza o stop.
- Os dados de candles passam por validação OHLCV, exclusão de candle em formação e verificação de defasagem.
- O risco por operação é dimensionado até o stop e o caixa disponível limita o tamanho da posição.
- O risco agregado de múltiplas posições pode superar 7% do patrimônio; 7% é por operação, não risco máximo total.

## Riscos residuais / próximos trabalhos
1. Implementar replay de candles intermediários para posições abertas após reinicialização ou indisponibilidade prolongada do worker. Hoje o motor usa o candle fechado mais recente disponível; lacunas de execução podem deixar eventos intermediários sem simulação.
2. Implementar backtest walk-forward com taxas, slippage, gaps, partials, stops e prevenção de look-ahead. Não ajustar os pesos sem isso.
3. Adicionar métricas de latência, falhas consecutivas por provedor e alertas de feed stale.
4. Adicionar testes de integração com APIs simuladas e testes de reinicialização com posições abertas.
5. Fazer validação de produção no Render: logs de inicialização, execução do job, snapshots por ativo e relatórios Telegram.

## Conclusão
A 2.3.2 melhora observabilidade e resiliência sem alterar a estratégia ou o perfil de risco. É apropriada para continuar em PAPER após validação no Render. Não é uma certificação de prontidão para capital real.
