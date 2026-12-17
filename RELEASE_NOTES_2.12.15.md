# DomBot Intelligence 2.12.15 — alinhamento temporal do consenso OHLC (PAPER)

## Correção
- Corrigido o bloqueio indevido do consenso triplo causado por exigir janelas históricas integralmente idênticas entre Hyperliquid, Binance e Coinbase.
- As três fontes agora são alinhadas pela interseção exata de timestamps, nunca pela posição dos registros. Diferenças apenas no início/fim das janelas são aceitas.
- A interseção precisa ser contínua, sem lacunas internas, e conter pelo menos `MIN_COMMON_CANDLES`. Não são criados, interpolados ou unidos candles ausentes.
- OHLC continua sendo validado campo a campo; somente um par inequívoco dentro do limite de 1,00% pode definir o candle. Sem consenso, a série permanece bloqueada.
- O volume da Hyperliquid é preservado; volumes de venues diferentes nunca são combinados.
- `/saude` recebe método de alinhamento, quantidade de candles por fonte e quantidade comum efetivamente validada.

## Preservado
- PAPER exclusivamente; spot sem alavancagem; Swing + Position; Day Trade desativado.
- Parâmetros de risco, carteira, posições, ledger, banco SQLite persistente e variáveis de ambiente não são alterados.
- Nenhuma chave privada ou transação on-chain é utilizada.

## Testes
- Incluído teste para janelas com limites diferentes, que devem alinhar pela interseção temporal.
- Incluído teste para lacuna interna, que deve continuar bloqueando a série.
