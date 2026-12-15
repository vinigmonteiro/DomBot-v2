# DomBot Intelligence 2.6.2 — Market Data Integrity & Macro Intelligence

## Integridade de mercado
- Mantém limite de divergência entre Hyperliquid e Binance em 1,00%.
- Quarentena restrita a exatamente um outlier histórico interno, somente quando os dois candles vizinhos comuns estão dentro de 1,00%.
- O candle em quarentena é excluído da série primária de indicadores e registrado em `source_health` com horário, preços e divergência.
- Divergências múltiplas, consecutivas ou em borda continuam bloqueando o ativo.

## Inteligência macroeconômica
- GDELT: timeout de leitura configurado explicitamente em 15s, retry único e cache stale identificado como fonte indisponível.
- BLS: CPI total e núcleo com variações mensal/anual calculadas a partir de observações comparáveis; desemprego e payroll preservados.
- BEA: consulta de observações oficiais BEA: tabela mensal Underlying Detail U20304 para PCE/núcleo e NIPA T10101 para variação trimestral anualizada do PIB. Requer `BEA_API_KEY` gratuita; calendário não conta como cobertura de dados.
- A ausência de chave ou falha do BEA é apresentada como cobertura parcial, sem preencher valores estimados.

## Telegram
- Corrigido o uso de `\\n` literal em `/comandos` e nas notificações do ciclo.
- `/comandos` apresenta cada comando e descrição em blocos legíveis, com separadores visuais.

## Segurança e continuidade
- Modo PAPER mantido. Nenhuma ordem real, alavancagem ou short.
- Risco-base 7%, máximo 5 posições e RR mínimo 2:1 preservados.
- Banco persistente `/data/dombot.sqlite3` não é substituído pelo pacote.
