# DomBot Intelligence 2.12.9 — Global Market Data Audit (PAPER)

## Objetivo
Adicionar CoinGecko e CoinMarketCap como fontes externas de contexto e auditoria para SOL, HYPE e BTC. A camada é estritamente informativa e independente do motor Swing/Position.

## Implementação
- Novo módulo `app/global_market.py` consulta CoinGecko `/coins/markets` e CoinMarketCap `/v3/cryptocurrency/quotes/latest` em uma chamada agrupada por provedor para os três ativos.
- CoinMarketCap usa a rota pública sem chave (`/public-api`) quando `CMC_API_KEY` não está configurada; se a chave estiver configurada, usa a rota Pro.
- CoinGecko aceita `COINGECKO_API_KEY` opcional no cabeçalho `x-cg-demo-api-key`; se não houver chave, tenta o endpoint público e registra eventual indisponibilidade sem interromper o bot.
- CMC IDs fixos e verificados: BTC 1, SOL 5426 e HYPE 32196. CoinGecko IDs: bitcoin, solana e hyperliquid.
- Dados coletados: preço, volume agregado de 24h, market cap, variações 24h/7d quando fornecidas e timestamps da fonte. CMC também registra volume reportado e decomposição CEX/DEX quando retornados.
- Compara preços CoinGecko x CMC e, quando disponível, contra o snapshot local de 1m já validado por Hyperliquid/Binance/Coinbase. A referência local é apenas lida do SQLite; nenhuma consulta adicional ao motor de execução é disparada.
- Divergência de preço acima de 1% é sinalizada para auditoria. Divergência de volume agregado é apenas informativa, pois as metodologias e a cobertura de mercados podem diferir.
- Snapshot persistido em chaves SQLite (`global_market_last_snapshot`, `global_market_last_status`, `global_market_last_checked_at`); nenhuma alteração de esquema, carteira, trades ou posições.
- Novo comando Telegram `/global`, status resumido em `/saude` e coleta automática independente a cada 15 minutos.
- Requisições executadas fora do event loop do Telegram, com timeout, cache e tratamento isolado de falhas por provedor.

## Limites deliberados
- CoinGecko e CoinMarketCap podem agregar mercados sobrepostos; não são tratados como confirmações estatísticas independentes.
- Volume global de 24h não substitui volume por candle 4h/1d nem volume de uma exchange específica.
- Nenhum dado global entra em indicadores, score, elegibilidade, sizing, preços de execução, stops, alvos ou risco.
- Falha, rate limit ou dado desatualizado de qualquer agregador não bloqueia nem autoriza operação.
- PAPER permanece obrigatório; Day Trade permanece desativado.

## Variáveis opcionais
- `COINGECKO_API_KEY`: chave Demo/Premium da CoinGecko, se disponível.
- `CMC_API_KEY`: chave Pro da CoinMarketCap; opcional porque a integração possui rota pública keyless para `quotes/latest`.
- `GLOBAL_MARKET_CACHE_TTL_SECONDS` (padrão 900), `GLOBAL_MARKET_MAX_AGE_SECONDS` (padrão 3600) e `GLOBAL_MARKET_PRICE_DIVERGENCE_PCT` (padrão 1.0).

## Comandos e agendamento
- `/global`: força uma coleta e mostra os dados e divergências.
- `/saude`: informa status e idade do último snapshot sem forçar chamadas externas.
- Coleta automática independente a cada 900 segundos; não compartilha locks nem altera a cadência do motor estratégico.

## Migração e deploy
- Sem migração de schema SQLite.
- Preservar `/data/dombot.sqlite3`, variáveis existentes, carteira e histórico. Não apagar o Persistent Disk.
- Não habilitar execução real.

## Validação local
- `python -m compileall -q app tests`: concluído sem erros.
- `python -m pytest -q`: **216 passed**.
- Testes cobrem parsing CoinGecko, formatos de resposta CMC V3/legado, comparação simétrica de preço, divergência de volume somente informativa e rota pública keyless CMC.
