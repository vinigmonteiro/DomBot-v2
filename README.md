# DomBot Intelligence 2.12.15

Correção do consenso OHLC de três fontes: Hyperliquid, Binance e Coinbase são alinhadas pela interseção exata de timestamps, permitindo diferenças somente nos limites das janelas. A interseção precisa ser contínua e conter candles suficientes; lacunas internas, duplicatas, dados incompletos ou ausência de consenso continuam bloqueando a série. Não há preenchimento artificial. Volume permanece específico por venue. Ambiente PAPER; Swing + Position; Day Trade desabilitado. Consulte `RELEASE_NOTES_2.12.15.md`.
