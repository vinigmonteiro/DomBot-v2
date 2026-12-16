# DomBot Intelligence 2.8.0 — PAPER híbrido Day Trade + Swing Trade

## Estratégia
- Seleção automática entre Day Trade (15m com confirmação 1h) e Swing Trade (4h com confirmação diária), usando score e elegibilidade da avaliação técnica.
- Day Trade é encerrado no primeiro ciclo observado após a virada do dia em America/Sao_Paulo.
- Stops iniciais: 2,0 ATR no horizonte Day Trade e 2,8 ATR no horizonte Swing Trade. O stop nunca é alargado.
- Gestão de posição usa candles do horizonte associado à operação.

## Risco e alocação
- Risco planejado máximo permanece 7% do patrimônio até o stop, reduzido por fatores macro e correlação.
- Alocação máxima de cada nova operação limitada a 15% do patrimônio, além dos limites de risco e caixa.
- Máximo de cinco posições simultâneas; RR mínimo 2:1; spot sem alavancagem.

## Carteira PAPER e migração
- Carteira reinicializada uma única vez na inicialização 2.8.0: US$ 600, 5 SOL, 5 HYPE e 0,01 BTC.
- A carteira inicial passa a ser negociável. Vendas discricionárias automáticas são permitidas quando a tendência diária está baixista e o score fica abaixo de 35.
- Quantidades reservadas em posições abertas não podem ser consumidas pela venda de inventário da carteira.
- Antes do reset, o SQLite é copiado pelo mecanismo de backup do SQLite para `dombot.pre280-backup.sqlite3` (mesmo diretório do banco). Posições antigas e ordens associadas são marcadas como ARCHIVED; os registros permanecem no histórico.
- O P&L de desempenho começa na nova data de reset; o histórico antigo permanece consultável.

## Operação e segurança
- Continua PAPER-only e somente leitura de mercado; nenhum endpoint de envio de ordem real foi adicionado.
- O reset é executado uma única vez por banco, identificado por `portfolio_reset_280`.
- Saúde operacional passa a verificar também candles diários.

## Limitações conhecidas
- O encerramento intradiário ocorre no primeiro ciclo disponível após a virada do dia; indisponibilidade prolongada do worker pode atrasar o fechamento.
- A venda da carteira inicial nesta versão usa um gatilho conservador (tendência diária baixista + score abaixo de 35), não uma otimização discricionária irrestrita.
- Não há limite agregado de risco para todas as posições somadas; cada operação respeita seus próprios limites de risco, alocação e caixa.
- Estratégias e parâmetros ainda precisam de backtest walk-forward e período PAPER antes de qualquer consideração de execução real.
