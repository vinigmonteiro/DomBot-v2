# DomBot Intelligence 2.2.0 — Adaptive PAPER refinement

## Pontuação por estratégia
- Volume deixa de ser um filtro binário comum às três estratégias e passa a contribuir progressivamente, com pesos próprios para tendência, rompimento e reversão.
- Tendência pontua gradualmente alinhamento EMA, posição do preço versus SMA20, MACD, RSI, volume e confirmações 1h/4h.
- Rompimento exige fechamento acima da máxima dos 20 candles anteriores, volume mínimo de 1,20x, confirmação de 1h e ausência de tendência 4h contrária para ser elegível.
- Reversão considera sobrevenda, RSI ascendente, candle de recuperação, posição versus EMA9, melhora do MACD e contexto 1h/4h. RSI baixo isolado não gera entrada.
- Score continua heurístico, limitado a 0–100; não é probabilidade de lucro. Score mínimo permanece 75/100.

## Timeframes
- Mantém candles fechados de 15m e 1h.
- Constrói candles 4h a partir de quatro candles 1h fechados e consecutivos; grupos incompletos são descartados.
- São exigidos ao menos 60 candles 4h completos. Se o histórico não estiver disponível, a análise/entrada daquele ativo é bloqueada com motivo explícito.
- A confirmação 4h participa da pontuação e dos critérios de elegibilidade.

## Diagnóstico e transparência
- `/oportunidades` mostra a distância até 75 pontos, estado 1h/4h, breakdown dos fatores da estratégia dominante e bloqueadores.
- `/diagnostico` mostra os fatores e pendências específicos da estratégia dominante.
- Relatório completo passa a mostrar contexto 15m, 1h e 4h.

## Segurança preservada
- PAPER exclusivo; nenhuma ordem real ou endpoint de execução é usado.
- Apenas SOL, HYPE e BTC; long-only; sem alavancagem ou empréstimos.
- Até cinco posições simultâneas; risco planejado por operação até 7% do patrimônio; RR mínimo 2:1.
- Carteira-base de 5 SOL, 5 HYPE, 0,01 BTC e US$ 200 permanece protegida.
- Sem tetos fixos de concentração por ativo ou exposição total.
- Gestão de posição permanece com parcial de 35% em +1R e trailing stop que nunca alarga o stop.

## Limitações
- A pontuação foi refinada por regras explícitas, mas ainda não foi calibrada por backtest walk-forward.
- Os pesos são hipóteses de estratégia, não evidência estatística de vantagem.
- O backtest continua não implementado; `/backtest` deve informar essa limitação.
- A simulação OHLC não reproduz slippage, latência ou execução intrabar real.
