# DomBot Intelligence 2.10.3 — Alinhamento de risco e transparência de configuração

## Alterações
- Risco planejado máximo por operação padronizado em 10% (`RISK_PER_TRADE=0.10`) no código e em `render.yaml`, alinhado à configuração ativa reportada pelo serviço 2.10.2.
- O comando `/risco` passa a informar a origem do risco carregado: variável de ambiente `RISK_PER_TRADE` ou padrão do código.
- O relatório explicita que o teto agregado pode reduzir o risco efetivo de uma nova operação abaixo dos 10% planejados.
- Versão e documentação atualizadas para 2.10.3.

## Limites preservados
- PAPER only; sem envio de ordens reais.
- Swing Trade 4h/1d e Position Trade 1d/1w; Day Trade desativado para novas operações.
- Até cinco posições simultâneas; alocação máxima de 15% por operação; teto agregado de risco de 5%; RR mínimo 2:1.
- O risco de 10% é o orçamento planejado antes dos redutores macro/correlação e do teto agregado. Com teto agregado de 5%, o risco efetivo permitido para novas posições pode ser inferior a 10%.
- Mantidos monitoramento sequencial por candles fechados, checkpoint persistente, prioridade do stop e proteção de posições legadas.
- Mantidos cooldown/circuit breaker persistente para GDELT após HTTP 429; fallback editorial continua identificado como contexto, não cobertura primária.
- Nenhuma alteração na carteira-base, saldos, posições, trades, histórico, caminho SQLite ou configurações do Telegram.

## Deploy
- Preservar o Persistent Disk em `/data` e `DB_PATH=/data/dombot.sqlite3`.
- Conferir `RISK_PER_TRADE=0.10` no painel Render; variável de ambiente existente prevalece sobre `render.yaml`.
- Fazer backup do SQLite antes do deploy. O ZIP não contém banco de dados nem credenciais.

## Verificação pós-deploy
1. `/saude` — versão 2.10.3 e ambiente PAPER.
2. `/risco` — 10% planejado, origem do parâmetro e teto agregado de 5%.
3. `/carteira` e `/operacoes` — saldos e histórico preservados.
4. `/desempenho` e `/backtest` — relatórios sem Day Trade operacional.

PAPER ONLY. Não habilitar execução real.
