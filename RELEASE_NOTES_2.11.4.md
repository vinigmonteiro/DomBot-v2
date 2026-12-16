# DomBot Intelligence 2.11.4

## Correção: ciclo automático de oportunidades a cada 60 segundos
- O monitor de 1 minuto agora executa também a reavaliação automática das oportunidades de SOL, HYPE e BTC.
- São avaliados separadamente Swing e Position (seis avaliações por ciclo: três ativos × dois horizontes).
- Swing usa o candle fechado de 1m para momentum/indicadores rápidos, mantendo a estrutura de 4h e a confirmação diária de 1d.
- Position continua usando candles diários fechados e semanas completas (1d/1w).
- O scanner de oportunidades não abre posições nem altera o ciclo de execução de entradas, que permanece separado a cada 900 segundos. Um score calculado com 1m é informativo e não autoriza sozinho uma entrada Swing.
- Candles 4h/1d usados como estrutura e confirmação são armazenados em cache por até 15 minutos para reduzir chamadas às fontes; candles 1m são atualizados em cada ciclo.
- Snapshots das seis avaliações são gravados no SQLite com o horário real da avaliação. O estado de oportunidade é atualizado pelo scanner de 60s; o ciclo de execução de 900s não sobrescreve esse estado com timestamps antigos.
- `/saude` passa a informar horário do último scanner, intervalo configurado e intervalo real anterior, status, duração, ativos avaliados, quantidade de snapshots e falhas.
- `/oportunidades` apresenta os scores de Swing e Position separadamente e o horário da última avaliação automática.

## Preservações
- PAPER exclusivo; nenhuma ordem real é enviada.
- Stops/alvos e leitura de preços continuam no monitor de 60 segundos.
- Entradas Swing/Position continuam sujeitas às confirmações e filtros existentes; Day Trade permanece desativado.
- Carteira, risco, banco SQLite, marcador `portfolio_reset_2110_applied`, fontes e contingência Coinbase são preservados.
- Não apagar nem recriar `/data/dombot.sqlite3`.

## Validação local
- `python -m compileall -q app tests`: aprovado.
- `python -m pytest -q`: 156 testes aprovados.
