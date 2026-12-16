# DomBot Intelligence 2.10.2 — Correções de monitoramento e consistência

## Alterações
- Gestão de posições passa a percorrer todos os candles fechados ainda não processados, em ordem cronológica, usando checkpoint persistido por posição.
- Migração SQLite aditiva cria `positions.last_managed_candle_at`; não redefine carteira, saldos, posições, trades ou histórico.
- Stop continua prioritário quando stop e alvo são tocados no mesmo candle.
- Corrigida a linha duplicada de Position Trade no relatório `/desempenho`.
- O modo `DAY` passa a ser rejeitado explicitamente pela avaliação de estratégia e pelo simulador de backtest. Dados históricos DAY permanecem legíveis; posições legadas continuam protegidas em 4h.
- Risco planejado padrão atualizado para 7% em `app/config.py` e `render.yaml`.
- README atualizado para refletir o escopo atual e instruções de deploy.

## Limites mantidos
- PAPER only; nenhum endpoint de envio de ordens reais.
- Swing 4h/1d; Position 1d/1w, semanas completas.
- Até 5 posições simultâneas; alocação por operação 15%; risco agregado padrão 5%; RR mínimo 2:1. O teto agregado pode reduzir o risco efetivo abaixo dos 7% planejados.
- Fontes de mercado, macro, Telegram e persistência mantidas.

## Validação
- Suíte automatizada: 140 testes automatizados aprovados no pacote final.
- Verificar `/saude`, `/carteira`, `/operacoes`, `/risco`, `/desempenho` e `/backtest` após deploy.
