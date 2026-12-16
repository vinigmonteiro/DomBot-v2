# DomBot Intelligence 2.11.2 — Swing & Position / PAPER ONLY

## Escopo operacional
- **Swing Trade:** decisão em candles fechados de 4h, com confirmação diária (1d).
- **Position Trade:** decisão em candles fechados de 1d, com confirmação semanal (1w) composta apenas por semanas completas.
- **Day Trade:** desativado para novas avaliações, entradas e backtests.
- **PAPER exclusivo:** nenhuma ordem real é enviada.
- Ativos operacionais: SOL, HYPE e BTC; os três podem ser comprados e vendidos pelo motor PAPER.

## Fontes de mercado e contingência automática
- Hyperliquid Spot é a fonte primária; Binance Spot faz a validação cruzada normal.
- Se exatamente uma dessas consultas falhar, Coinbase é acionada automaticamente como terceira fonte. A fonte principal remanescente e Coinbase precisam apresentar candles sincronizados e divergência de até 1,00%.
- Se ambas as fontes principais falharem, se Coinbase não retornar dados válidos/frescos ou se as duas fontes sobreviventes divergirem acima de 1,00%, a análise/entrada permanece bloqueada. Coinbase sozinha nunca gera sinal.
- Quando Hyperliquid falhar, a série Binance validada pela Coinbase pode alimentar a análise; quando Binance falhar, Hyperliquid continua como série de análise, validada pela Coinbase. A contingência e a fonte que falhou são registradas em `/saude`.
- Coinbase 4h é agregada a partir de quatro candles 1h completos; Position semanal continua derivada de candles diários completos.

## Carteira inicial 2.11.0 (mantida na 2.11.2)
- Caixa: **US$ 500,00**.
- HYPE: **19,08 unidades**, custo médio **US$ 37,89** (custo total US$ 722,9412).
- SOL: **0**; BTC: **0**.
- Patrimônio de referência inicial: **US$ 1.222,9412**, antes de taxas e variação de mercado.
- A liquidação do inventário inicial HYPE é contabilizada pelo custo médio e reportada separadamente do P&L das posições Swing/Position.

## Reset único da carteira e histórico
Na primeira inicialização da versão 2.11.0, a migração transacional limpa trades, posições, snapshots de score, estado/eventos de oportunidades e estado antigo da carteira, depois cria a nova carteira inicial. O marcador `portfolio_reset_2110_applied` impede que reinicializações futuras repitam o reset. O esquema e o arquivo SQLite são preservados; eventos macro e o chat_id do Telegram são mantidos. **O histórico anterior de operações e saldos é descartado de forma intencional e não pode ser recuperado pelo bot. Faça backup do banco antes do deploy caso precise de arquivo de auditoria.**

## Risco e limites preservados
- Risco planejado máximo por operação: **10%** (`RISK_PER_TRADE=0.10`).
- Alocação máxima por operação: **15%**.
- Risco agregado máximo: **5%** por padrão; pode limitar o risco efetivo de uma nova operação abaixo do risco planejado.
- Até cinco posições simultâneas; spot, sem alavancagem; RR mínimo 2:1.
- Parcial de 35% em +1R, proteção no preço de entrada e trailing após +1,5R.

## Gestão de posições e recuperação
- Posições Swing são monitoradas em candles fechados de 4h; Position em candles fechados de 1d.
- Cada posição mantém checkpoint `last_managed_candle_at`; após reinício ou atraso, o motor percorre cronologicamente candles fechados ainda não processados.
- Em candle que toca stop e alvo, o stop tem prioridade.

## Deploy no Render
- Preserve o Persistent Disk montado em `/data` e `DB_PATH=/data/dombot.sqlite3`.
- Faça backup do SQLite antes do deploy. Não remova nem recrie o disco persistente.
- Preserve `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS` e `BEA_API_KEY`.
- `render.yaml` mantém `RISK_PER_TRADE=0.10`; variáveis no painel do Render podem prevalecer.
- O ZIP não inclui banco de dados nem credenciais.

## Verificação após deploy
1. `/saude`: confirmar 2.11.2, PAPER, Swing + Position e Day Trade desativado.
2. `/carteira`: confirmar US$ 500, 19,08 HYPE, SOL 0 e BTC 0.
3. `/risco`: confirmar 10%, alocação 15%, risco agregado 5%, até 5 posições e RR 2:1.
4. `/operacoes`: confirmar que o histórico persistido foi preservado e não houve reset adicional.
5. `/desempenho`: confirmar P&L inicial zerado e custo médio HYPE US$ 37,89.
6. Após as verificações, iniciar o teste de 7 dias sem atualizações.

**PAPER ONLY. Não habilite execução real.**
