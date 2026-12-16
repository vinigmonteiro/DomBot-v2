# DomBot Intelligence 2.10.1 — Swing & Position Only / Execution Audit

## Escopo
- Day Trade removido do ciclo operacional, da seleção automática de estratégia e do backtest.
- Modalidades habilitadas: Swing Trade (4h de decisão + 1d de confirmação) e Position Trade (1d de decisão + 1w de confirmação).
- Seleção automática entre Swing e Position: setup elegível tem prioridade; em seguida, maior score.
- PAPER permanece exclusivo. Nenhuma integração de envio de ordens foi adicionada.

## Confirmação semanal
- Candles semanais são agregados a partir de candles diários fechados e validados pela fonte operacional (Hyperliquid) com Binance em validação cruzada.
- Semana UTC de segunda-feira a segunda-feira; somente buckets com os sete candles diários completos são aceitos.
- Position Trade fica indisponível quando não há pelo menos 60 semanas completas (histórico diário insuficiente ou lacunas).
- O candle semanal em formação nunca participa da confirmação.

## Gestão e risco
- Swing é monitorado por candles fechados de 4h; Position por candles fechados de 1d.
- Stop ATR mantido em 2,8 ATR para ambas as modalidades; RR mínimo, alocação, risco agregado, máximo de posições, parcial 35% em +1R, breakeven e trailing após +1,5R permanecem sem alteração.
- Sem encerramento obrigatório às 23h45; não há regra intradiária de Day Trade.
- Posições legadas marcadas DAY, caso existam, são monitoradas no horizonte Swing (4h) por segurança; nenhuma nova posição DAY é criada.

## Auditoria MFE
- Captura do MFE agora é limitada a 0–100% do MFE positivo retido.
- Operação negativa registra captura de 0% e giveback de 100%, evitando percentuais negativos desproporcionais que confundiam a leitura.
- Relatório inclui giveback médio e auditoria das três operações mais recentes por ativo/horizonte, com horários, preços, MFE, MAE, P&L, captura, giveback e motivo de saída.

## Backtest
- Walk-forward executa apenas Swing e Position.
- Swing: 4h/1d. Position: 1d/1w.
- Position usa candles semanais agregados exclusivamente de semanas completas; a entrada segue no candle seguinte ao sinal.
- Custos, parcial, breakeven, trailing e prioridade do stop permanecem ativos.
- A simulação de carteira compartilhada continua aproximada: sinais por ativo/horizonte são gerados independentemente; inventário inicial é reserva marcada ao primeiro preço disponível; sem vendas discricionárias do inventário e sem mark-to-market intraperíodo.

## Compatibilidade e segurança
- Banco SQLite existente é preservado; não há reset de carteira, saldos ou histórico.
- DAY permanece reconhecível apenas para leitura/compatibilidade histórica. Não é selecionado pelo ciclo 2.10.1 nem pelo novo backtest.
- Fontes macro e de mercado mantêm seu papel de contexto/validação; nenhuma mudança de regras macro.
