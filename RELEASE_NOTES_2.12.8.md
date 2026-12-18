# DomBot Intelligence 2.12.8 — flexibilização controlada de entradas (PAPER)

## Escopo

Versão experimental derivada da base estável 2.12.7. Exclusivamente PAPER; não habilita endpoints de ordem real, short ou alavancagem.

## Alterações

- Score mínimo de entrada reduzido de 75 para **70/100** em estratégia, motor de execução, backtest, relatórios e estatísticas de oportunidades.
- RSI esticado nas estratégias de Tendência e Rompimento passou a penalizar a pontuação: -5 pontos acima de 72, -10 acima de 80 e -15 a partir de 85.
- RSI extremo (>=85) só bloqueia quando acompanhado simultaneamente de RSI em queda e MACD sem melhora, como sinal de possível exaustão.
- No scanner Swing de 1m, volume é apenas informativo: não bloqueia e não contribui para o score. O relatório distingue o alerta 1m da prévia de execução 4h/1d.
- No motor de execução Swing, volume do timeframe decisório de 4h continua pontuando e mantendo filtros mínimos próprios para Tendência e Rompimento.
- Estrutura de 4h permanece como filtro principal do Swing. Tendência diária passa a ser contexto/penalização de score, não veto isolado.
- Position mantém a estrutura diária e confirmação semanal; Day Trade continua desativado.
- Risco, alocação e gestão preservados: risco planejado 10%, alocação máxima 15%, RR mínimo 2:1, até 5 posições simultâneas.

## Integridade preservada

- Validação de dados OHLCV, proteção contra candles incompletos e dados vencidos mantidas.
- Stops, alvos, validação de execução PAPER, macro, correlação, caixa e limites de posição permanecem ativos.
- Nenhuma alteração de carteira, saldo, histórico ou banco de dados é necessária para atualizar o código.

## Testes

Adicionados testes para RSI esticado, RSI extremo com perda de momentum, volume 1m informativo, tendência diária como contexto e estrutura 4h como filtro principal. Resultado da suíte deve ser registrado no artefato final após execução.

## Validação local

- `python -m compileall -q app tests`: concluído sem erros.
- `python -m pytest -q`: **210 passed**.
