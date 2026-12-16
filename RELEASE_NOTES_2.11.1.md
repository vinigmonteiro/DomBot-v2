# DomBot Intelligence 2.11.1 — correção crítica de oportunidades

## Correção
- Corrigida a importação ausente de `resample_1w` em `app.bot._adaptive_snapshot()`.
- O comando `/oportunidades` volta a agregar candles diários em semanas completas antes de avaliar Position Trade.
- A mesma rotina continua avaliando Swing Trade (4h/1d) e Position Trade (1d/1w) para SOL, HYPE e BTC.

## Preservação do teste PAPER
- Não altera a carteira inicial 2.11.0: US$ 500 em caixa e 19,08 HYPE com custo médio de US$ 37,89; SOL/BTC iniciam zerados.
- Não repete o reset `portfolio_reset_2110_applied` nem limpa histórico da carteira em execução.
- Mantém PAPER, sem ordens reais, Day Trade desativado, risco planejado 10%, alocação máxima 15%, risco agregado 5%, até 5 posições e RR mínimo 2:1.
- Trata-se de correção de incidente que impedia `/oportunidades`; registrar a intervenção e reiniciar a contagem do teste de estabilidade de 7 dias após validar o primeiro ciclo.
