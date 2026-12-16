# DomBot Intelligence 2.8.2 — Strategy Engine & Risk Integrity

## Objetivo
Corrigir a avaliação híbrida Day Trade/Swing Trade e tornar os diagnósticos e snapshots coerentes com os dois horizontes, preservando PAPER, a carteira persistente e os parâmetros atuais.

## Correções
- Swing Trade avaliado em candles 4h, com confirmação diária 1d e confirmação estrutural 4h independente.
- Seleção de estratégia prioriza setups elegíveis antes de comparar score; um candidato bloqueado com score maior não suprime uma oportunidade válida.
- Snapshots DAY e SWING armazenados separadamente por ativo, candle e estratégia.
- O ciclo de oportunidade por ativo continua único e é atualizado apenas pela estratégia selecionada.
- Diagnósticos `/diagnostico`, `/oportunidades` e relatório detalhado identificam o horizonte real e seus timeframes.
- Divergência altista RSI permanece como confirmação/observação, não como bloqueio contraditório.
- Mensagem de feed indisponível identifica o timeframe correto da posição (15m DAY ou 4h SWING).

## Preservação
- Sem reset de carteira.
- Sem alteração de saldos, posições, histórico ou custos-base.
- Risco planejado permanece 10% por operação.
- Alocação máxima permanece 15% por operação.
- Máximo de cinco posições, RR mínimo 2:1, spot sem alavancagem.
- PAPER ONLY; nenhum endpoint de ordem real.

## Validação
- Compilação Python: aprovada.
- Testes automatizados: 101 aprovados.
- `feedparser` foi simulado durante a suíte; integração real de feeds deve ser confirmada no Render.
- Não foi executado backtest walk-forward nem teste de mercado em tempo real neste ambiente.
- Se a fonte diária falhar, a avaliação DAY permanece disponível; somente a avaliação SWING daquele ativo é suspensa. Falha diária não elimina oportunidades intradiárias válidas.
