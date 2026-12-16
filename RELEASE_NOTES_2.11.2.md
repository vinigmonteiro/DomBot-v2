# DomBot Intelligence 2.11.2 — Coinbase como contingência automática

## Alteração
- Hyperliquid continua como fonte primária e Binance como validação cruzada.
- Se exatamente uma das consultas Hyperliquid/Binance falhar, Coinbase é consultada automaticamente.
- A análise só prossegue quando a fonte principal remanescente e Coinbase possuem candles sincronizados e concordam dentro do limite de divergência de 1,00%.
- Se as duas fontes principais falharem, se Coinbase não estiver disponível, ou se as duas fontes sobreviventes divergirem, a análise permanece bloqueada (fail-closed). Coinbase sozinha nunca gera sinais.
- Em contingência de Hyperliquid, Binance fornece a série de análise, validada pela Coinbase. Em contingência de Binance, Hyperliquid continua fornecendo a série de análise, validada pela Coinbase.
- Coinbase 4h é construída somente a partir de quatro candles horários completos; 1d é consultada diretamente. Os candles semanais continuam derivados da série diária.
- O status operacional registra fonte de análise, fonte de validação, fonte que falhou e motivo.

## Preservações
- Nenhuma alteração de estratégia, score, risco, carteira inicial, regras PAPER, stops, alvos ou limites de execução.
- Nenhum reset de SQLite. Preservar `/data/dombot.sqlite3` e o marcador `portfolio_reset_2110_applied`.
- Nenhuma ordem real é enviada.

## Teste de estabilidade
Esta é uma intervenção de código após o início do acompanhamento 2.11.1. O teste de sete dias da versão congelada 2.11.1 é encerrado; iniciar nova contagem de sete dias somente após deploy da 2.11.2, validação dos comandos e confirmação de ciclos automáticos.
