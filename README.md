# DomBot Intelligence 2.10.3 — Swing & Position / PAPER ONLY

## Escopo operacional
- **Swing Trade:** decisão em candles fechados de 4h, com confirmação diária (1d).
- **Position Trade:** decisão em candles fechados de 1d, com confirmação semanal (1w) composta apenas por semanas completas.
- **Day Trade:** desativado. O motor de estratégia e o backtest rejeitam explicitamente o modo `DAY`. Registros antigos `DAY` permanecem no SQLite apenas para compatibilidade histórica; posições legadas são monitoradas no horizonte 4h.
- **PAPER exclusivo:** nenhuma ordem real é enviada.
- Ativos operacionais: SOL, HYPE e BTC.

## Risco e limites
- Risco planejado máximo por operação: **10%** do patrimônio antes dos redutores macro e correlação (`RISK_PER_TRADE=0.10`).
- Alocação máxima por operação: 15% do patrimônio (`MAX_ALLOCATION_PER_TRADE`, limite de código 15%).
- Risco agregado máximo: 5% do patrimônio por padrão (`MAX_AGGREGATE_RISK=0.05`). Esse teto pode reduzir o risco efetivo de uma nova operação abaixo dos 10% planejados. Portanto, 10% é o orçamento-base planejado, não uma garantia de exposição efetiva.
- Até cinco posições simultâneas; spot, sem alavancagem; RR mínimo 2:1.
- Parcial de 35% em +1R, proteção no preço de entrada e trailing após +1,5R.

## Gestão de posições e recuperação
- Posições Swing são monitoradas em candles fechados de 4h; Position em candles fechados de 1d.
- Cada posição mantém o checkpoint `last_managed_candle_at`. Após reinício ou atraso do serviço, o motor percorre cronologicamente os candles fechados ainda não processados, em vez de avaliar apenas o candle mais recente.
- A migração adiciona essa coluna sem apagar, recriar ou zerar saldos, posições, trades ou histórico. Posições antigas sem checkpoint começam a partir de `opened_at`.
- Se o intervalo sem dados exceder a janela histórica disponibilizada pela fonte, candles anteriores que já não estejam disponíveis não podem ser reconstruídos; conferir alertas de feed e saúde do serviço.
- Em candle que toca stop e alvo, o stop tem prioridade.

## Persistência e deploy no Render
- Preserve o Persistent Disk montado em `/data` e `DB_PATH=/data/dombot.sqlite3`.
- Faça backup do SQLite antes do deploy. Não remova nem recrie o disco persistente.
- Preserve `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS` e `BEA_API_KEY` no painel do Render.
- `render.yaml` define `RISK_PER_TRADE=0.10`; o comando `/risco` informa a origem do valor carregado. Variáveis já existentes no serviço Render podem prevalecer sobre o arquivo e devem ser conferidas no painel.
- O ZIP não inclui banco de dados nem credenciais.

## Verificação após deploy
1. `/saude` — confirmar versão 2.10.3, PAPER e fontes.
2. `/carteira` e `/operacoes` — comparar saldos e histórico com o backup.
3. `/risco` — confirmar os limites ativos.
4. `/desempenho` — confirmar uma única linha de Position Trade.
5. `/backtest` — confirmar somente Swing e Position.
6. `/risco` — confirmar risco planejado de 10%, origem do parâmetro e teto agregado de 5%.
7. `/desempenho` — conferir separadamente as liquidações do inventário inicial, que não integram o P&L das estratégias.

**PAPER ONLY. Não habilite execução real.**
