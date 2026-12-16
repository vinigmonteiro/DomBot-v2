# DomBot Intelligence 2.9.4 — Coinbase Historical Audit (PAPER ONLY)

## Escopo
- Hyperliquid continua como fonte primária dos indicadores, volume e sinais PAPER.
- Binance continua como validação cruzada operacional.
- Coinbase Exchange foi adicionada como terceira referência histórica, consultada somente quando a validação Hyperliquid/Binance encontra divergência acima de 1%.
- Produtos públicos usados: SOL-USD, HYPE-USD e BTC-USD. A integração é somente leitura e não exige chave.
- O adaptador respeita a ordem OHLCV específica da Coinbase (`time, low, high, open, close, volume`) e o limite de até 300 candles por requisição.
- A consulta é limitada à janela divergente e a candles vizinhos, para reduzir latência e chamadas.
- O diagnóstico compara Coinbase com Hyperliquid e Binance por timestamp e informa quando duas fontes ficam dentro do limite de 1%.

## Segurança e decisão
- Coinbase não gera sinais, não fornece preços de execução e não envia ordens.
- A auditoria não altera a fonte primária, não coloca candles em quarentena e não libera automaticamente backtest/entradas.
- Se houver consenso de duas fontes, isso é apresentado apenas como pista de investigação; a divergência original permanece bloqueada até revisão explícita.
- Se Coinbase estiver indisponível, o erro de divergência original permanece e a falha da auditoria é anexada ao diagnóstico.
- Nenhum limite de 1% foi alterado.
- Não há reset de carteira nem alteração do banco persistente.

## Validação
- Testes para normalização OHLCV da Coinbase, identificação de consenso, ausência de consenso e falha HTTP.
- Suíte completa: 120 testes aprovados.
- A integração real com a API da Coinbase não foi executada neste ambiente offline; deve ser confirmada após deploy pelo próximo `/backtest` que encontrar divergência.

## Deploy
1. Faça backup do Persistent Disk do Render.
2. Atualize o código mantendo `DB_PATH=/data/dombot.sqlite3` e o disco persistente.
3. Não envie nem substitua o banco SQLite com o pacote de código.
4. Faça deploy e confirme `/saude` com a versão 2.9.4.
5. Execute `/backtest`. Em caso de divergência HL/Binance, o erro deverá incluir a auditoria Coinbase para cada candle afetado.
6. Mantenha o bot em PAPER.
