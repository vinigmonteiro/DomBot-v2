# DomBot Intelligence 2.1.0 — Adaptive PAPER

## Estratégia adaptativa
- Avaliação em candles fechados de 15m com confirmação de 1h.
- Classificação heurística de regime: alta, baixa, lateral ou transição; sinaliza volatilidade elevada.
- Três famílias de estratégia: tendência, rompimento e reversão.
- Score de oportunidade de 0 a 100; entrada exige score >= 75 e ausência de tendência 1h contrária.
- Notícias continuam apenas como contexto interno; não são exibidas nos relatórios.

## Gestão de posições
- Stop inicial baseado em 2 ATR.
- Realização parcial de 35% ao alcançar +1R.
- Após a parcial, stop é protegido no preço de entrada.
- Trailing stop baseado em ATR pode apertar o stop após +1,5R; nunca o alarga.
- Stops e alvos continuam avaliados por OHLC de candles fechados, com prioridade conservadora ao stop quando ambos são tocados no mesmo candle.

## Telegram
- `/oportunidades`: score, regime, estratégia e motivos por ativo.
- `/estrategia`: resumo das regras adaptativas e da gestão de posições.
- `/diagnostico`: mostra critérios confirmados e pendentes.
- `/desempenho`: P&L e quantidade de saídas registradas, sem inventar métricas estatísticas.
- `/correlacao`: correlação móvel entre SOL, HYPE e BTC em retornos de 15m.
- `/backtest`: informa honestamente que o backtest walk-forward ainda não está disponível.
- `/relatorio`: passa a exibir score e confirmação de 1h.

## Segurança preservada
- PAPER exclusivo; nenhuma integração de envio de ordens reais.
- Apenas SOL, HYPE e BTC; long-only; sem alavancagem.
- Até 5 posições simultâneas; risco planejado máximo de 7% do patrimônio por trade; RR mínimo 2:1.
- Carteira-base de referência permanece sem stops automáticos.
- Sem tetos fixos de concentração por ativo ou exposição total.

## Limitações
- Scores são heurísticas e não probabilidades de lucro.
- O backtest ainda não está implementado; não usar resultados de amostra curta como evidência de vantagem estatística.
- Correlação histórica pode mudar rapidamente e não garante diversificação.
- A simulação por candles OHLC não reproduz slippage, latência ou execução intrabar real.
