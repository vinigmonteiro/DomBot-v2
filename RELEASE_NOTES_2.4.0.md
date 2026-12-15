# DomBot Intelligence 2.4.0 — Opportunity Lifecycle (PAPER)

## Novidades
- Histórico persistente do ciclo de vida das oportunidades no SQLite.
- Estados registrados: OBSERVAÇÃO, PRÉ-ENTRADA, BLOQUEADA e ELEGÍVEL.
- Eventos gravados somente quando há transição de estado, com horário, candle, score, estratégia, regime e motivos.
- `/oportunidades` passa a exibir o estado persistido e a duração desde a última transição.
- `/evolucao` passa a apresentar as transições recentes por ativo.
- Migração automática e compatível do banco SQLite existente; nenhuma tabela histórica é apagada.

## Estratégia e segurança preservadas
- Fonte automatizada: Hyperliquid Spot (SOL, HYPE e BTC).
- Timeframes: 15m e 1h, com confirmação 4h agregada a partir de candles horários fechados.
- PAPER exclusivo; nenhuma ordem real, short ou alavancagem.
- Risco planejado de 7% do patrimônio, máximo de 5 posições e RR mínimo de 2:1.
- Filtros, scores e regras de entrada não foram alterados.

## Coinbase
A API pública Coinbase não foi conectada ao motor. Os termos oficiais de Market Data restringem o uso dos dados para validar, comparar, desenvolver ou melhorar sistemas automatizados. Uma integração automatizada depende de autorização escrita ou de um pacote/licença que permita expressamente esse uso.

## Validação
- Compilação Python de todos os módulos.
- Testes unitários, incluindo deduplicação de snapshots e transições de estado.
- Os testes locais não substituem a validação ao vivo no Render.

## Nota de evolução — integração dual-source preparada para 2.5.0
A versão 2.5.0 adiciona Binance Spot como fonte paralela de validação, mantendo Hyperliquid Spot como série primária de indicadores e volume. Ambas as fontes são consultadas para SOL, HYPE e BTC. Os símbolos Binance são verificados dinamicamente via `exchangeInfo` e devem estar em status `TRADING`.

- Candles públicos Binance via `data-api.binance.vision`, sem chave.
- Comparação por timestamps sincronizados e divergência percentual dos fechamentos.
- Limite de divergência: 1,00%; mínimo de três candles comuns.
- Falha, atraso, falta de sincronização ou divergência acima do limite bloqueia novas entradas para o ativo.
- A Binance valida; não substitui silenciosamente a Hyperliquid como série primária.
- `/saude` mostra pares, saúde e divergência máxima por ativo/timeframe.
- Não há endpoints de negociação conectados. Modo PAPER permanece obrigatório.
