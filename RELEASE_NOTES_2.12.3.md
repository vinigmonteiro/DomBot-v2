# DomBot Intelligence 2.12.3 — Backtest Accounting Audit / PAPER ONLY

## Correções
- Normalização cronológica de candles em todos os frames usados pelo walk-forward e replay de carteira. A cotação inicial do inventário é o fechamento do candle mais antigo, não a primeira linha recebida.
- Relatório de inventário com quantidade, preço inicial, timestamp, valor de mercado e custo histórico conhecido em campos separados. O custo médio do HYPE (US$ 37,89) não é confundido com cotação histórica.
- Operações que chegam ao fim da amostra permanecem abertas; não recebem fechamento artificial no último candle.
- Métricas de trades encerrados excluem operações `FIM_DA_AMOSTRA`; posições abertas e seu P&L não realizado são reportados separadamente.
- Replay de carteira credita a parcial de 35% no timestamp da execução e mantém apenas os 65% remanescentes em aberto, quando aplicável.
- Reconciliação patrimonial explícita: patrimônio inicial/final a mercado, P&L realizado, P&L não realizado, variação do inventário inicial e resíduo matemático.

## Parâmetros preservados
- PAPER; ativos SOL, HYPE e BTC; Swing 4h/1d e Position 1d/1w; Day Trade desativado.
- Score mínimo 75; stop inicial 2,8 ATR; parcial 35% em +1R; trailing 1,8 ATR após +1,5R.
- Risco padrão 10%, alocação máxima 15%, até 5 posições, RR mínimo 2:1 e sem teto agregado.
- Taxa 10 bps e slippage 10 bps por lado.

## Limitações mantidas
- Não há snapshots históricos macro para reexecução retrospectiva.
- Seleção simultânea de sinais por ativo/horizonte continua sendo uma aproximação da seleção do motor ao vivo.
- Inventário inicial é mantido como reserva, sem vendas discricionárias simuladas.

## Segurança
- Nenhuma ordem real é enviada. PAPER permanece obrigatório.
- Nenhuma alteração de banco SQLite, saldo, posições, credenciais ou variáveis secretas.
- Nenhuma alteração na estratégia ou nos parâmetros de risco.

## Validação local
- Compilação Python de todos os módulos e testes.
- 180 testes automatizados passaram (incluindo 4 novos testes de contabilidade). O ambiente local não possui `feedparser`; para executar a suíte completa, foi usado apenas um stub temporário no runner de testes, sem alterar o código do projeto.
- ZIP validado após empacotamento.
- Nenhum deploy ou teste de integração no Render foi realizado.
