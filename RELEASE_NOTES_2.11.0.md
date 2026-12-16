# DomBot Intelligence 2.11.0 — carteira PAPER de teste e estabilização

## Carteira inicial PAPER
- Caixa inicial: **US$ 500,00**.
- HYPE inicial: **19,08 HYPE**.
- Custo médio de aquisição do HYPE: **US$ 37,89** por HYPE (custo histórico total US$ 722,9412).
- SOL inicial: **0**.
- BTC inicial: **0**.
- Patrimônio de referência inicial: **US$ 1.222,9412** (não é avaliação a mercado; a cotação corrente do HYPE altera o patrimônio estimado).

## Reset único do histórico PAPER
- Na primeira inicialização da 2.11.0, limpa trades, posições, snapshots de score, estado/eventos de oportunidades e estado anterior da carteira.
- Re-semeia a carteira inicial acima e inicia o bot despausado.
- Usa marcador persistente `portfolio_reset_2110_applied`; reinicializações posteriores não repetem o reset.
- Não apaga nem recria o arquivo SQLite, tabelas, esquema ou eventos macro; a operação é uma migração transacional no banco existente.
- O reset é destrutivo para o histórico de carteiras e operações anteriores. Fazer backup do banco antes do deploy.

## Negociação
- Universo: SOL, HYPE e BTC.
- Os três ativos podem ser comprados e vendidos pelo motor PAPER, respeitando saldo, stops, horizonte Swing/Position, limites de risco e posições simultâneas.
- A venda de inventário inicial HYPE baixa custo pelo custo médio de US$ 37,89 e registra P&L realizado da carteira inicial separadamente do P&L das posições Swing/Position.
- SOL e BTC iniciam com saldo zero; compras são abertas como posições PAPER e podem ser encerradas pelo motor.

## Parâmetros preservados
- PAPER exclusivo, sem ordens reais.
- Swing Trade (4h/1d) e Position Trade (1d/1w); Day Trade desativado.
- Risco planejado máximo: 10% por operação (`RISK_PER_TRADE=0.10`).
- Alocação máxima por operação: 15%; risco agregado máximo padrão: 5%; até 5 posições; RR mínimo 2:1; spot sem alavancagem.

## Teste de estabilidade
Após deploy e validação dos saldos, iniciar teste de 7 dias sem alterações de código, estratégia ou configuração. Corrigir apenas incidentes que impeçam a segurança ou a execução; qualquer intervenção deve ser registrada e reiniciar a contagem do período.
