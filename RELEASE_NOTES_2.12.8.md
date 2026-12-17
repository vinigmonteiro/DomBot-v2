# DomBot Intelligence 2.12.8 — Multi-Exchange Equal Consensus

## Objetivo
Eliminar a hierarquia entre Hyperliquid, Binance e Coinbase. As três fontes participam simultaneamente e com peso idêntico nas decisões do DomBot.

## Mudanças
- Coleta concorrente de candles das três venues para cada ativo/timeframe.
- Consenso OHLC pela média aritmética simples dos três valores (1/3 cada), com timestamps exatamente alinhados e validação de divergência par a par.
- Pesos fixos de 1/3 por fonte; nenhuma redistribuição de peso em caso de falha.
- Volume normalizado dentro de cada venue pela média dos 20 candles anteriores; média aritmética dos índices relativos (1/3 cada), sem somar volumes absolutos.
- Bloqueio do consenso se qualquer fonte estiver indisponível, atrasada, desalinhada, com dados inválidos ou divergência superior a 1,00%.
- Validação dos livros Hyperliquid, Binance e Coinbase em paralelo na qualidade de execução PAPER. O preço de referência usa média aritmética igualitária; spread e profundidade são avaliados conservadoramente.
- Snapshot persistido sem `consensus_method=equal_weight_mean` não é reutilizado após atualização; será renovado pelas três fontes.

## Preservação
- PAPER exclusivo; spot sem alavancagem.
- Swing + Position; Day Trade desativado.
- Nenhuma alteração de critérios estratégicos, score mínimo, risco, alocação, limites, saldo, carteira, posições ou histórico.
- Nenhuma migração destrutiva. O SQLite persistente em `/data/dombot.sqlite3` não é incluído no pacote.

## Verificações pós-deploy
1. `/saude`: versão 2.12.8, três fontes, peso 1/3 cada e consenso OK para SOL/HYPE/BTC em 1m, 4h e 1d.
2. `/mercado`: preço vindo do consenso igualitário.
3. `/diagnostico_motor`: confirmar que ciclos Swing/Position só recebem dados após consenso válido.
4. `/oportunidades`: verificar indicadores e scores após o novo consenso.
5. `/carteira`, `/risco` e `/operacoes`: confirmar preservação de saldo, parâmetros, posições e histórico.

**PAPER ONLY. Não habilitar execução real.**
