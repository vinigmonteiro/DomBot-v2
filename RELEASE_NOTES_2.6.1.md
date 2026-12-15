# DomBot Intelligence 2.6.1 — Isolamento por ativo e confiabilidade macro (PAPER)

## Correções
- Isolamento de falhas por ativo/timeframe: SOL indisponível não aborta a avaliação e os snapshots válidos de HYPE/BTC.
- Entradas em HYPE/BTC podem continuar quando os dados técnicos desses ativos estão validados e o patrimônio pode ser calculado com marcas atuais ou última marca validada com no máximo 1 hora. O ativo com feed defeituoso não recebe entrada.
- Novas entradas são bloqueadas se faltar referência patrimonial recente ou se não for possível calcular correlação com uma posição aberta.
- Divergência cruzada segue estritamente em 1,00%; mensagens agora identificam o candle de maior divergência, os dois preços e o valor do último candle para auditoria de SOL 1h.
- GDELT: timeout de conexão/leitura ampliado para 5/15s, uma tentativa adicional com pausa de 1s e cache explícito de até 30 minutos. Cache não conta como fonte disponível e não remove o estado de cobertura parcial.
- BLS: período de observação separado da data/hora de coleta; links únicos por série para não descartar séries diferentes na deduplicação.
- BEA: itens são explicitamente rotulados como calendário, não como dados publicados de PCE/PIB.
- `/saude`: mostra divergência máxima e mais recente e deixa claro que apresenta o estado macro persistido, sem iniciar nova coleta.
- Falha de persistência de metadados macro não interrompe gestão de posições ou ciclo.

## Preservado
- PAPER-only; sem endpoints de envio de ordens.
- Hyperliquid Spot primária + Binance Spot de validação.
- Limite de divergência 1,00%; risco-base 7%; máximo 5 posições; RR mínimo 2:1; score mínimo 75.
- Gestão de stops, realização parcial, trailing stop, correlação, carteira-base e histórico de oportunidades.

## Testes
- Testes unitários e simulações com fontes/retornos mockados.
- Inclui teste de isolamento demonstrando snapshots e possibilidade de entradas PAPER em HYPE/BTC com SOL indisponível.
- Não houve validação de conectividade real com Hyperliquid, Binance, FED, BLS, BEA ou GDELT neste ambiente.

## Limitação conhecida
A integração BEA ainda consulta o calendário oficial, não valores observados de PCE/PIB. Para usar os valores publicados, será necessária uma integração específica com a API/dados oficiais ou uma fonte oficial de séries com acesso configurado.
