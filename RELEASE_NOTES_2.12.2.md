# DomBot Intelligence 2.12.2 — Backtest parity / PAPER ONLY

## Correções
- Backtest usa a carteira-base PAPER 2.11.0: US$ 500 + 19,08 HYPE; SOL e BTC zerados.
- Dimensionamento da carteira compartilhada agora aplica risco planejado, limite de alocação por operação, caixa disponível e máximo de posições, usando risco por unidade com taxas estimadas de entrada e stop como no motor operacional.
- Recalcula o redutor de correlação com candles 4h já fechados e posições simultâneas do replay, seguindo o helper do motor. Não há teto agregado, conforme 2.12.1.
- Posições ainda abertas no fim da amostra deixam de ser contabilizadas como encerramentos realizados; são marcadas a mercado e aparecem como abertas/não realizadas.
- Relatório discrimina taxa de 10 bps e slippage de 10 bps por lado separadamente.
- Relatório mostra parâmetros de paridade e timestamps dos últimos candles 4h/1d/1w usados.
- Macro histórico é explicitamente sinalizado como não reproduzido quando não há snapshots históricos. O macro atual nunca é aplicado retroativamente ao histórico.

## Limitações deliberadas
- O histórico de snapshots macroeconômicos/geopolíticos não está disponível para o período do backtest. Portanto, o replay de 2.12.2 não afirma paridade macro integral; essa cobertura deverá ser construída prospectivamente com snapshots datados.
- Sinais por ativo/horizonte são gerados independentemente e depois submetidos à carteira compartilhada; a simulação continua sendo uma aproximação da seleção simultânea do motor.
- Inventário inicial é marcado a mercado, mas não há venda discricionária simulada da carteira inicial.

## Segurança e preservação
- PAPER permanece obrigatório; nenhuma ordem real é enviada.
- Nenhuma alteração no SQLite, saldo, posições, histórico, credenciais ou variáveis secretas.
- Nenhuma alteração nos critérios técnicos, score mínimo 75, stop 2,8 ATR, parcial 35% em +1R, trailing após +1,5R, limite de risco de 10%, alocação máxima 15%, máximo 5 posições, RR mínimo 2:1 ou ausência de teto agregado.

## Validação
- Compilação Python de todos os módulos.
- 176 testes automatizados passaram na validação local; dependência `feedparser` foi simulada apenas no runner local porque o ambiente não tinha acesso à internet para instalar dependências.
- Novos testes cobrem carteira-base, posições abertas no fim da amostra e redutor de correlação.
- Não foi feito deploy nem teste de integração no Render.
