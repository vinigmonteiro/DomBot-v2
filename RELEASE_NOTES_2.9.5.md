# DomBot Intelligence 2.9.5 — Complete Coinbase Audit Diagnostics (PAPER ONLY)

## Correção
- O comando `/backtest` não limita mais a mensagem de exceção a 500 caracteres.
- Diagnósticos completos de divergência Hyperliquid/Binance, incluindo os detalhes da auditoria Coinbase, são enviados em partes compatíveis com o Telegram.
- A falha original continua bloqueando o backtest; a Coinbase permanece somente como referência diagnóstica.

## Segurança preservada
- Hyperliquid permanece primária; Binance validação operacional; Coinbase auditoria sob divergência.
- Nenhuma fonte é escolhida automaticamente e nenhum dado ambíguo é liberado.
- Limite de divergência permanece em 1%.
- Sem alteração de carteira, banco SQLite, parâmetros de risco ou execução PAPER.

## Validação
- A suíte automatizada deve ser executada no ambiente de build.
- A consulta real à Coinbase deve ser confirmada após deploy, observando o diagnóstico completo do próximo `/backtest`.
