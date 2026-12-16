# DomBot Intelligence 2.11.3

## Monitoramento de mercado a cada minuto
- Adicionado job independente com intervalo de 60 segundos para consultar candles fechados de 1m de SOL, HYPE e BTC.
- Leitura passa pela validação de duas fontes; Coinbase é acionada como contingência automática quando uma fonte principal falha. Sem duas fontes válidas e sincronizadas, o ativo fica indisponível para monitoramento de execução.
- Última leitura validada é persistida no SQLite para consulta pelo comando `/mercado`. O comando apresenta preço, variação 1m, máxima/mínima, horário de leitura, horário do candle e fontes.

## Gestão PAPER de posições
- Stops, alvo final e parcial de 35% em +1R passam a ser verificados em candles fechados de 1m.
- Se stop e alvo forem tocados no mesmo candle, stop tem prioridade.
- Checkpoint 1m por posição é persistido em `state`, separado do checkpoint estratégico existente, com recuperação dos últimos 100 candles disponíveis.
- Monitor de 1m não abre posições nem altera os critérios de entrada Swing/Position. Trailing stop segue a gestão por candles decisórios fechados.

## Preservações
- PAPER somente; nenhuma ordem real ou endpoint de execução é utilizado.
- Swing 4h/1d, Position 1d/1w, Day Trade desativado.
- Carteira, parâmetros de risco, estratégia, banco SQLite e marcador `portfolio_reset_2110_applied` preservados. Não apagar nem recriar `/data/dombot.sqlite3`.
- Ciclo estratégico permanece a cada 900 segundos; monitor de preços/stops é independente e roda a cada 60 segundos.

## Validação local
- `python -m compileall -q app tests`: aprovado.
- `python -m pytest -q`: 153 testes aprovados.
- Cobertura de regressão adicionada para stop em 1m, parcial em +1R, prioridade do stop quando stop/alvo são tocados no mesmo candle e bloqueio quando a leitura validada do ativo falha.
