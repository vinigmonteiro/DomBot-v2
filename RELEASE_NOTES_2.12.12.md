# DomBot Intelligence 2.12.12 — OHLC third-source audit correction (PAPER)

## Correção principal

- Corrigida a inconsistência entre a validação operacional e a auditoria Coinbase: a validação compara Open, High, Low e Close, enquanto a auditoria anterior filtrava divergências somente por Close.
- A auditoria Coinbase agora identifica candles divergentes por qualquer campo OHLC e compara os quatro campos entre Hyperliquid, Binance e Coinbase.
- O relatório identifica quais campos divergiram e qual fonte a Coinbase acompanha mais de perto, ou informa ausência de consenso.
- A auditoria permanece estritamente diagnóstica: não escolhe fonte, não substitui candles, não remove anomalias e não libera entradas ou backtests automaticamente.
- O limite de divergência permanece em 1,00%; divergência atual/histórica não corroborada continua bloqueando a análise.

## Integridade e preservação

- Nenhuma alteração em estratégia, parâmetros de risco, carteira, posições, ledger SQLite, persistência ou variáveis de ambiente.
- PAPER; Spot; Swing + Position; Day Trade desativado; sem alavancagem e sem transações on-chain.

## Testes

- Incluído teste de regressão para divergência isolada em High com Close idêntico, reproduzindo o defeito que fazia a auditoria Coinbase ser ignorada.
- Teste confirma que a validação continua bloqueando a série e que a auditoria independente é executada sem liberar a operação.
