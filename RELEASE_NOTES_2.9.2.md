# DomBot Intelligence 2.9.2 — Historical Data Integrity & Backtest Reliability (PAPER)

## Objetivo
Corrigir a validação histórica multi-fonte para identificar e tratar anomalias isoladas sem enfraquecer o bloqueio de divergências atuais ou de divergências históricas persistentes.

## Alterações
- A validação cruzada agora identifica múltiplos candles históricos isolados, desde que sejam internos, não adjacentes, tenham vizinhos sincronizados dentro de 1%, não incluam o candle mais recente e representem no máximo 1% da amostra sincronizada.
- Cada candle em quarentena é removido da série de análise, mas permanece na fonte original; o relatório de saúde registra quantidade, timestamps, divergência e cobertura histórica.
- Nenhuma fonte é presumida correta: o timestamp discrepante é excluído da série analítica. Divergência recente, na borda, adjacente, duplicidade de timestamps ou contaminação acima de 1% da amostra continuam bloqueando.
- Erros de validação agora informam quantidade de divergências e até cinco timestamps para facilitar diagnóstico.
- Backtest continua sem métricas quando a integridade histórica não pode ser demonstrada. Não há aumento do limite de 1%.
- Versão atualizada para 2.9.2.

## Testes
- Incluídos testes para múltiplas anomalias separadas, divergência no candle mais recente e timestamps duplicados.
- Testes existentes de outlier único, cluster adjacente, candle de borda e cobertura mínima preservados.

## Limitações
- Sem acesso às APIs externas neste ambiente, não é possível confirmar se o candle SOL de 09/12/2026 será classificado como anomalia isolada. Se ele fizer parte de um cluster, estiver na borda da amostra ou houver mais de 1% de divergências, o backtest continuará bloqueado intencionalmente.
- Não se inventam métricas e não se relaxa a validação do mercado ao vivo.
- PAPER ONLY. Nenhuma ordem real é enviada.
