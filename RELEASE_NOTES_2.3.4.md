# DomBot Intelligence 2.3.4 — Fonte única Hyperliquid Spot (PAPER)

## Alterações
- SOL, HYPE e BTC passam a usar exclusivamente candles SPOT da Hyperliquid em pares cotados em USDC.
- Removido o uso de Coinbase para SOL e BTC e removida a mistura de mercado perpétuo HYPE com dados spot dos demais ativos.
- O bot consulta `spotMeta` e resolve dinamicamente os pares: aliases de token SOL/USOL, HYPE e BTC/UBTC contra USDC.
- Os identificadores internos de mercado não são hard-coded; a metadata fica em cache por seis horas.
- `/saude` mostra o provedor e os identificadores de par resolvidos.
- Se a metadata estiver indisponível, um par não existir ou houver ambiguidade, o ativo falha fechado; não existe fallback silencioso.

## Preservado
- Modo exclusivamente PAPER; nenhum endpoint de ordens é utilizado.
- Ativos SOL, HYPE e BTC; timeframes 15m e 1h, com 4h agregado a partir de candles horários completos.
- Risco de 7% por operação, até cinco posições, RR mínimo 2:1 e demais filtros da estratégia.
- Carteira-base e posições do robô permanecem separadas.

## Validação local
- `python -m py_compile app/*.py tests/*.py`: aprovado.
- `python -m unittest discover -s tests -v`: 34 testes aprovados.
- Os testes usam respostas simuladas para metadata e candles; não comprovam disponibilidade da API em produção ou preços ao vivo no Render.

## Limitações
- A fonte representa os mercados spot USDC da Hyperliquid, não o preço consolidado global de todas as exchanges.
- Antes de confiar em sinais, conferir `/saude` no Render e comparar os preços com os pares equivalentes no TradingView.
- O ambiente de execução desta compilação não possui acesso de rede à API; a primeira validação real deverá ocorrer no Render.
