# DomBot Intelligence 2.3.3 — Diagnostic clarity and Brasília time (PAPER)

## Melhorias
- `/saude` converte horário do candle, último ciclo e último snapshot para `America/Sao_Paulo` (horário de Brasília), independentemente do fuso configurado para os agendamentos.
- Novo comando `/comandos`, com descrição dos comandos realmente registrados no bot.
- Estados de entrada padronizados em `/oportunidades` e `/relatorio`: ELEGÍVEL, SCORE ATINGIDO — BLOQUEADO, PRÉ-ENTRADA e EM OBSERVAÇÃO.
- `/oportunidades` diferencia score mínimo atingido de elegibilidade real; mostra bloqueios, relação MACD/sinal, polaridade do histograma e volume atual versus referência da estratégia.
- `/diagnostico` informa o estado de entrada, os bloqueios obrigatórios, o volume exigido e a situação do MACD.
- Nenhum peso, limite, filtro de entrada ou regra de gestão foi afrouxado ou alterado.

## Parâmetros preservados
- PAPER somente; SOL, HYPE e BTC.
- Risco planejado de 7% por operação; máximo de cinco posições.
- RR mínimo de 2:1; score mínimo de 75.
- Carteira-base de 5 SOL, 5 HYPE, 0,01 BTC e US$200.
- Sem alavancagem, short, empréstimos ou tetos fixos de exposição.

## Validação local
- `python -m py_compile app/bot.py` — aprovado.
- `python -m unittest discover -s tests -v` — 30 testes aprovados.
- Testes novos cobrem estados de elegibilidade e conversão UTC para horário de Brasília.

## Observação
O comando `/saude` usa `America/Sao_Paulo` fixo. Os agendamentos continuam usando a variável `TIMEZONE`. A versão continua PAPER; validação local não substitui teste de deploy no Render.
