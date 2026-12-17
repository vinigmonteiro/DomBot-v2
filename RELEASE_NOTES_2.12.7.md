# DomBot Intelligence 2.12.7 — Volume Data Integrity & Cross-Exchange Audit

## Escopo
Atualização focada exclusivamente na integridade e transparência do diagnóstico de volume entre Hyperliquid Spot, Binance Spot e Coinbase Spot.

## Alterações
- Comparação de atividade relativa com diferença percentual simétrica: `abs(A-B) / ((abs(A)+abs(B))/2) * 100`.
- Validação estrita de 21 candles consecutivos e idênticos entre as fontes disponíveis.
- Rejeição diagnóstica de timestamps duplicados, candles ausentes, volume nulo/não numérico ou negativo e baseline zero.
- Identificação explícita de volume em unidades do ativo-base.
- Estimativa de notional do candle pela multiplicação volume-base × fechamento; Binance USDT é apresentado como aproximação USD, não paridade garantida.
- Relatório Telegram mostra ratio, volume-base e notional estimado quando o preço de fechamento estiver disponível.
- Nenhuma alteração no score, critérios de entrada, risco, sizing, carteira, saldos ou execução.

## Segurança e persistência
- PAPER somente; spot sem alavancagem.
- Swing + Position; Day Trade permanece desativado.
- Nenhuma migração ou escrita no banco SQLite introduzida por esta atualização.
- Cache de candles de volume permanece efêmero em memória.

## Validação
A validação automatizada deve cobrir cálculo simétrico, alinhamento temporal, lacunas, duplicidades, volumes inválidos, fontes parciais e invariância da lógica de elegibilidade.
