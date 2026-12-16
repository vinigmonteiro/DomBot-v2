# DomBot Intelligence 2.9.8 — PAPER ONLY

Versão híbrida com seleção automática entre Day Trade e Swing Trade.

- Day Trade: 15m + confirmação 1h/4h; encerramento a partir de 23h45 em Brasília, com recuperação após reinicialização.
- Swing Trade: 4h + confirmação diária; stop ATR mais amplo.
- Alocação máxima: 15% do patrimônio por operação.
- Risco planejado máximo: 10% do patrimônio até o stop, antes dos redutores macro/correlação.
- Até 5 posições simultâneas; RR mínimo 2:1; spot sem alavancagem.
- Carteira PAPER da versão 2.8.0: US$600 + 5 SOL + 5 HYPE + 0,01 BTC. Os ativos iniciais podem ser vendidos pela estratégia.
- Inventário inicial com custo de aquisição zero; vendas `WALLET_SELL` atualizam caixa/saldos, mas não entram no P&L de trading.
- `/desempenho` separa resultados e amostras entre Day Trade, Swing Trade e carteira inicial.

## Deploy
1. Faça backup do serviço/banco persistente do Render antes de atualizar.
2. Atualize o código mantendo as variáveis e o Persistent Disk atuais.
3. Confirme no Render a variável `RISK_PER_TRADE=0.10`. Ela prevalece sobre o valor padrão do código.
4. Não apague o backup `dombot.pre280-backup.sqlite3` criado na migração 2.8.0. A versão 2.8.2 não executa reset de carteira.
5. Confira `/saude`, `/carteira`, `/risco`, `/desempenho` e `/operacoes` após a inicialização.

A versão continua exclusivamente PAPER. Não conecta endpoints de envio de ordens reais. Consulte `RELEASE_NOTES_2.8.2.md` para detalhes.


### Controle de risco agregado (2.9.1)

`MAX_AGGREGATE_RISK` limita o risco financeiro estimado combinado das posições abertas. Padrão: `0.05` (5% do patrimônio). O limite é um bloqueio de novas entradas; não força liquidação de posições existentes.


## Segurança de execução e validação (2.9.1)

- O risco agregado padrão é 5% do patrimônio; a validação final ocorre dentro da transação SQLite antes de gravar uma nova posição.
- O limite de até cinco posições também é revalidado atomicamente no banco.
- Entradas PAPER exigem leitura do livro Hyperliquid Spot e do bookTicker Binance Spot. Spread máximo padrão: 30 bps; divergência máxima de mid: 1%; profundidade do melhor nível deve cobrir 1,25x o notional simulado.
- O preço simulado de compra incorpora meia largura do maior spread observado. Nenhuma ordem real é enviada.
- BLS API usa cache persistente de 6 horas e fallback contextual de até 48 horas, sempre marcado como desatualizado e sem contar como fonte atual.
- Diagnósticos de volume exibem quatro casas decimais.
- `/backtest` executa walk-forward sem look-ahead: sinal em candle fechado, entrada no candle seguinte, stop prioritário em colisão intrabar, taxas e slippage conservador de 10 bps por lado. O P&L é reportado por unidade, não como retorno da carteira.

## Variáveis opcionais 2.9.1

- `MAX_AGGREGATE_RISK=0.05` — teto de risco agregado (máximo permitido pelo código: 10%).
- `MAX_EXECUTION_SPREAD_BPS=30` — spread máximo por fonte, em basis points.
- `MAX_BOOK_DIVERGENCE_PCT=1.0` — divergência máxima entre preços médios dos livros.
- `MIN_TOP_BOOK_DEPTH_MULTIPLE=1.25` — profundidade mínima do melhor nível como múltiplo do notional.
- `BLS_CACHE_TTL_SECONDS=21600` — validade do cache BLS (6 horas).
- `BLS_STALE_MAX_AGE_SECONDS=172800` — idade máxima para fallback BLS (48 horas).

## Implantação segura

1. Faça backup do Persistent Disk/SQLite no Render antes do deploy.
2. Atualize o código sem remover o disco montado em `/data`.
3. Preserve `DB_PATH=/data/dombot.sqlite3`, o token Telegram (rotacionado após exposição) e a chave BEA (também rotacionada após exposição).
4. Não envie bancos SQLite locais no repositório ou pacote de deploy. O ZIP desta versão não contém banco de dados.
5. Após deploy, confira `/saude`, `/carteira`, `/operacoes`, `/risco`, `/desempenho` e execute `/backtest`.
6. Mantenha PAPER ONLY. A leitura de livros é somente leitura; nenhuma API de envio de ordens foi adicionada.


## Release atual: 2.9.4

- 2.9.2: integridade histórica e quarentena limitada de anomalias isoladas.
- 2.9.3: liquidações do inventário inicial excluídas do P&L de trading.
- 2.9.4: Coinbase adicionada como terceira fonte de auditoria histórica sob divergência Hyperliquid/Binance. A auditoria é somente diagnóstica e não desbloqueia automaticamente backtest/entradas.

PAPER ONLY.


## Horizontes operacionais — 2.10.1

- Swing Trade: decisão em candles fechados de 4h, confirmação em 1d.
- Position Trade: decisão em candles fechados de 1d, confirmação em 1w agregada de sete candles diários completos (semana UTC).
- Day Trade desativado no motor operacional e no walk-forward.
- PAPER only; sem envio de ordens reais.
- Consulte `RELEASE_NOTES_2.10.1.md` para premissas, limites e auditoria MFE.
