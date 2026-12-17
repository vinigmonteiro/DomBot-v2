# DomBot Intelligence 2.12.9 — Independent Signals & Equal Consensus

## Objetivo
Evoluir o consenso igualitário da 2.12.8: Hyperliquid, Binance e Coinbase continuam consultadas em paralelo e com o mesmo peso, mas agora cada mercado calcula seus próprios indicadores e scores antes da consolidação. O bot não calcula indicadores técnicos sobre um candle sintético como fonte única de sinal.

## Mudanças
- Indicadores, regimes, scores por estratégia, volume relativo e elegibilidade são calculados separadamente em cada uma das três exchanges. O volume relativo próprio de cada mercado participa do seu score; volumes absolutos nunca são somados.
- Cada fonte contribui com exatamente 1/3. O score consolidado de cada estratégia é a média aritmética dos três scores independentes; votos de elegibilidade são contados sem reponderação.
- Consenso FORTE: as três fontes consideram a estratégia elegível e o score médio é pelo menos 75.
- Consenso MODERADO: duas fontes consideram a estratégia elegível, score médio mínimo 80 e a terceira fonte não apresenta regime baixista. O score mínimo regular permanece 75; o patamar 80 é a confirmação adicional do cenário 2/3.
- Menos de duas fontes elegíveis não autoriza entrada. Nenhuma fonte recebe peso maior e nenhuma fonte é descartada silenciosamente.
- Medianas de indicadores são usadas apenas para exibição consolidada; não substituem nem recalculam os scores independentes.
- O candle de referência usa abertura/fechamento médios e envelope conservador de máxima/mínima (máxima mais alta e mínima mais baixa entre as fontes) para o monitor de stops/alvos; não alimenta indicadores estratégicos.
- Divergência atual entre fontes acima do limite bloqueia a leitura. Divergências antigas e dos últimos três candles são reportadas como diagnóstico, sem bloquear automaticamente um candle atual válido.
- Limite de divergência configurável por ativo/timeframe via `MAX_CROSS_SOURCE_DIVERGENCE_PCT_<ATIVO>_<TIMEFRAME>`; o padrão permanece 1,00% até haver telemetria PAPER suficiente para calibração empírica.
- Qualidade de execução PAPER usa os três livros em paralelo, exige disponibilidade, spread e profundidade aceitáveis em todos; preço de compra simulado usa a média igualitária dos asks e venda usa a média igualitária dos bids, com slippage conservador baseado no pior spread.
- `/oportunidades`, `/diagnostico` e `/diagnostico_motor` exibem nível de consenso, votos e score/RSI/volume de cada exchange.

## Preservação
- PAPER exclusivo; spot sem alavancagem.
- Swing + Position; Day Trade desativado.
- Universo SOL/HYPE/BTC preservado.
- Parâmetros de risco, alocação, limite de posições, score mínimo regular, RR, saldos, posições e histórico não são resetados nem migrados destrutivamente.
- O SQLite persistente em `/data/dombot.sqlite3` não é incluído no pacote.
- Nenhum endpoint de envio de ordens reais foi adicionado.

## Validação local
- `python -m compileall -q app tests`
- `PYTHONPATH=. python -m pytest -q`
- Integridade do ZIP verificada com `unzip -t`.

**PAPER ONLY. Não habilitar execução real.**
