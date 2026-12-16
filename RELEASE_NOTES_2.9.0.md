# DomBot Intelligence 2.9.0 — Portfolio Safety & Persistence

## Correções
- Removida a migração automática perigosa que reinicializava carteira quando o marcador 2.8.0 não existia.
- Inicialização agora semeia somente banco genuinamente vazio; carteira parcial interrompe startup sem sobrescrever saldos.
- Risco agregado máximo de 5% do patrimônio por padrão (`MAX_AGGREGATE_RISK`), bloqueando novas entradas quando o orçamento restante é insuficiente.
- Corrigido acesso a `sqlite3.Row` no encerramento de Day Trade (uso de indexação, não `.get()`).
- Diagnóstico de volume passa a exibir quatro casas decimais para revelar diferenças abaixo do arredondamento.

## Segurança e limitações
- PAPER ONLY; nenhuma ordem real ou endpoint de execução foi adicionado.
- O teto agregado controla novas entradas, não reduz automaticamente posições existentes.
- O encerramento Day Trade exige preço de candle validado; se o feed falhar, a posição é preservada e o evento é explicitado, sem preço inventado.
- Não altera saldos existentes, custos-base, histórico ou posições durante a inicialização.
- Slippage/spread e cache persistente de BLS ficam para etapa seguinte, pois exigem integração e testes adicionais de cotação/limites de API.
