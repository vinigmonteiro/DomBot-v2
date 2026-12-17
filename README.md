# DomBot Intelligence 2.12.9 — Independent Signals & Equal Consensus / Swing & Position / PAPER ONLY



## 2.12.9 — Independent Signals & Equal Consensus
- Hyperliquid, Binance e Coinbase são consultadas em paralelo e calculam indicadores, regimes, scores e elegibilidade separadamente.
- Cada exchange possui peso idêntico de 1/3. O score consolidado de cada estratégia é a média dos três scores independentes; não há redistribuição de pesos.
- Consenso FORTE: 3/3 fontes elegíveis e score médio >=75. Consenso MODERADO: 2/3 fontes elegíveis, score médio >=80 e nenhuma divergência de regime baixista na terceira fonte. Menos de 2/3 não autoriza entrada.
- Medianas de indicadores são apenas informativas; não são usadas para recalcular score. A referência usa abertura/fechamento médios e envelope conservador de máxima/mínima; não é a base dos indicadores estratégicos.
- Volume relativo de cada venue (volume atual / média dos 20 candles anteriores da própria venue) participa do score independente daquela venue; volumes absolutos nunca são somados. A auditoria comparativa entre venues continua diagnóstica.
- Divergência atual acima do limite bloqueia a leitura. Picos históricos e dos últimos três candles são diagnósticos, não bloqueios automáticos do candle atual.
- Limites podem ser configurados por ativo/timeframe com `MAX_CROSS_SOURCE_DIVERGENCE_PCT_SOL_4H` (padrão geral 1,00% até calibração empírica por telemetria PAPER).
- Execução PAPER valida spread e profundidade nas três exchanges. Compra simulada considera média dos asks e venda simulada média dos bids, com slippage conservador.
- `/oportunidades`, `/diagnostico` e `/diagnostico_motor` mostram votos e indicadores/scores independentes por exchange.
- Não houve alteração de carteira, saldos, posições, histórico, risco, alocação, universo ou estratégia de horizontes. Nenhuma ordem real é enviada.

## Correções de auditoria do backtest (2.12.3)
- Normaliza todos os candles em ordem cronológica antes de determinar o preço inicial do inventário e o mark-to-market; não depende da ordem retornada pelo provedor.
- Exibe quantidade, preço e timestamp do primeiro candle usado para valorar o inventário inicial, separando esse valor do custo médio histórico (HYPE: US$ 37,89; custo total US$ 722,9412).
- Trades `FIM_DA_AMOSTRA` permanecem abertos e deixam de entrar em taxa de acerto, Profit Factor, P&L realizado e métricas de trades encerrados.
- Parciais de 35% são creditadas no instante da parcial; apenas a quantidade remanescente fica aberta e marcada a mercado.
- O relatório reconcilia a variação patrimonial com P&L realizado, P&L não realizado e variação a mercado do inventário inicial; informa eventual resíduo.
- Nenhum parâmetro de entrada, stop, parcial, trailing, risco, alocação ou universo de ativos foi alterado.

## Escopo operacional
- **Swing Trade:** decisão em candles fechados de 4h, com confirmação diária (1d).
- **Position Trade:** decisão em candles fechados de 1d, com confirmação semanal (1w) composta apenas por semanas completas.
- **Day Trade:** desativado para novas avaliações, entradas e backtests.
- **PAPER exclusivo:** nenhuma ordem real é enviada.
- Ativos operacionais: SOL, HYPE e BTC; os três podem ser comprados e vendidos pelo motor PAPER.

## Arquitetura anterior — consenso OHLC igualitário (2.12.8; substituída na 2.12.9)
- Hyperliquid Spot, Binance Spot e Coinbase Spot são consultadas em paralelo em cada ativo e timeframe.
- Nenhuma exchange é primária, contingência ou fonte de maior autoridade. Cada uma possui peso de 1/3 (33,33%) nas decisões.
- Na 2.12.8, o OHLC médio também alimentava os indicadores; na 2.12.9 ele permanece apenas como referência, enquanto os indicadores são calculados independentemente em cada fonte.
- O volume não é somado: cada exchange normaliza o volume pelo próprio histórico de 20 candles anteriores; o motor usa a média aritmética dos três índices relativos (1/3 cada).
- Na 2.12.9, falhas, defasagem, timestamps ausentes/duplicados e divergência do candle atual acima do limite configurado bloqueiam a leitura. Divergências históricas são diagnósticas.
- A qualidade de execução PAPER consulta os três livros em paralelo; exige qualidade mínima em todas as fontes e usa asks/bids médios igualmente ponderados para simulação.
- Coinbase 4h é agregada a partir de quatro candles 1h completos; candles 1m são consultados nativamente; Position semanal continua derivada de candles diários completos.

## Auditoria independente de volume em três exchanges (2.12.1)
- Hyperliquid, Binance Spot e Coinbase são comparadas separadamente para SOL, HYPE e BTC nos intervalos 1m, 4h e 1d.
- Cada exchange tem seu próprio volume relativo: último candle fechado dividido pela média dos 20 candles fechados anteriores daquela mesma exchange.
- A comparação usa timestamps comuns e informa as divergências HL/Binance, HL/Coinbase e Binance/Coinbase.
- Volumes brutos de exchanges diferentes nunca são somados nem comparados diretamente; somente os ratios normalizados são comparados.
- A auditoria é somente diagnóstica: divergência ou indisponibilidade de volume não altera score, elegibilidade ou critérios de entrada.
- Resultados por exchange são armazenados em cache e uma falha parcial não oculta os dados das demais fontes.

## Carteira inicial 2.11.0 (preservada na 2.12.1)
- Caixa: **US$ 500,00**.
- HYPE: **19,08 unidades**, custo médio **US$ 37,89** (custo total US$ 722,9412).
- SOL: **0**; BTC: **0**.
- Patrimônio de referência inicial: **US$ 1.222,9412**, antes de taxas e variação de mercado.
- A liquidação do inventário inicial HYPE é contabilizada pelo custo médio e reportada separadamente do P&L das posições Swing/Position.

## Reset único da carteira e histórico
Na primeira inicialização da versão 2.11.0, a migração transacional limpa trades, posições, snapshots de score, estado/eventos de oportunidades e estado antigo da carteira, depois cria a nova carteira inicial. O marcador `portfolio_reset_2110_applied` impede que reinicializações futuras repitam o reset. O esquema e o arquivo SQLite são preservados; eventos macro e o chat_id do Telegram são mantidos. **O histórico anterior de operações e saldos é descartado de forma intencional e não pode ser recuperado pelo bot. Faça backup do banco antes do deploy caso precise de arquivo de auditoria.**

## Risco e limites da versão 2.12.1
- Risco planejado máximo por operação: **10%** (`RISK_PER_TRADE=0.10`), antes dos redutores de macro e correlação.
- Alocação máxima por operação: **15%** do patrimônio.
- **Limite de risco agregado desativado**: o risco comprometido em posições abertas não reduz automaticamente o orçamento de risco de uma nova operação.
- Permanecem ativos: até cinco posições simultâneas, saldo disponível, limite de alocação por operação, risco individual, ajustes redutores de macro/correlação, qualidade de execução, spot sem alavancagem e RR mínimo 2:1.
- `/risco` continua exibindo a exposição agregada estimada até os stops apenas como indicador informativo, sem impor teto global.
- Parcial de 35% em +1R, proteção no preço de entrada e trailing após +1,5R.

## Monitoramento de um minuto, oportunidades e gestão de posições
- O monitor roda a cada 60 segundos e consulta candles fechados de 1m com consenso simultâneo e pesos iguais entre Hyperliquid, Binance e Coinbase.
- A cada ciclo são reavaliados seis conjuntos de oportunidades: SOL/HYPE/BTC em Swing e Position. Swing usa momentum/indicadores rápidos de 1m, mantendo estrutura fechada de 4h e confirmação diária 1d; Position usa 1d/1w completos.
- Candles estruturais 4h/1d são armazenados em cache por até 15 minutos para reduzir chamadas de API; os candles 1m são renovados em cada ciclo.
- O scanner grava snapshots com horário da avaliação no SQLite e atualiza o ciclo de oportunidade. `/saude` informa intervalo configurado/real, status, duração e snapshots; `/oportunidades` mostra scores por horizonte.
- O score Swing baseado em 1m é um alerta de oportunidade, não autoriza sozinho uma entrada. A execução de novas entradas continua separada, a cada 900 segundos, e respeita os filtros e confirmações estratégicas fechadas.
- `/mercado` exibe a última leitura validada de 1m, horário da consulta, horário do candle, preço, variação, máxima/mínima e fontes usadas.
- Stops, alvo final e realização parcial de 35% em +1R são verificados a cada candle fechado de 1m. Se stop e alvo forem tocados no mesmo candle, stop tem prioridade (tratamento conservador).
- Day Trade continua desativado.
- A atualização do trailing stop permanece ligada aos candles decisórios fechados de cada estratégia.
- Cada posição mantém checkpoint de monitoramento 1m independente do checkpoint estratégico `last_managed_candle_at`; após atraso/reinício, o monitor percorre candles fechados disponíveis na janela de recuperação (até 100 minutos).
- Se qualquer uma das três fontes não estiver válida e sincronizada, a leitura do ativo é marcada como indisponível e o monitor não usa preço antigo para executar stop/alvo.

## Agendamentos
- Monitor de preços, stops/alvos e oportunidades Swing/Position: a cada 60 segundos (seis avaliações por ciclo), exigindo consenso simultâneo das três exchanges.
- Ciclo separado de execução de entradas Swing/Position: a cada 900 segundos, sem alterar os horizontes de confirmação por candle.
- Relatórios: horário e diário conforme configuração existente.

## Deploy no Render
- Preserve o Persistent Disk montado em `/data` e `DB_PATH=/data/dombot.sqlite3`.
- Faça backup do SQLite antes do deploy. Não remova nem recrie o disco persistente.
- Preserve `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS` e `BEA_API_KEY`.
- `render.yaml` mantém `RISK_PER_TRADE=0.10`; variáveis no painel do Render podem prevalecer.
- O ZIP não inclui banco de dados nem credenciais.

## Verificação após deploy
1. `/saude`: confirmar 2.12.1, PAPER, monitor 1m e scanner de oportunidades ativos, seis snapshots por ciclo, Swing + Position e Day Trade desativado.
2. `/mercado`: confirmar horário de leitura recente e preços 1m validados para SOL, HYPE e BTC.
3. `/carteira`: confirmar US$ 500, 19,08 HYPE, SOL 0 e BTC 0.
4. `/risco`: confirmar 10%, alocação 15%, risco agregado 5%, até 5 posições e RR 2:1.
5. `/operacoes`: confirmar que o histórico persistido foi preservado e não houve reset adicional.
6. `/desempenho`: confirmar P&L inicial zerado e custo médio HYPE US$ 37,89.
7. Após as verificações, iniciar o teste de 7 dias sem atualizações.

**PAPER ONLY. Não habilite execução real.**


## 2.12.1 — Macro Intelligence com filtro de relevância financeira
- Notícias de GDELT e BBC fallback só entram no `/macro` e no histórico quando existe ligação identificável com mercados financeiros/cripto ou canal de transmissão geopolítico plausível (energia, petróleo/gás, rotas marítimas, comércio, cadeias de suprimento, sanções financeiras, juros, câmbio, bancos/liquidez, dívida soberana, regulação e criptoativos).
- Notícias de crime local, conflitos sociais/pessoais, política local e violência sem transmissão financeira são descartadas.
- FED, BLS e BEA continuam como fontes oficiais de política monetária e indicadores macroeconômicos; observações oficiais permanecem identificadas como dados, não como notícias.
- Eventos retidos recebem canal de impacto e direção `INDEFINIDO` quando não há evidência suficiente para atribuir direção. O classificador não presume causalidade.
- O GDELT passou a pesquisar também eventos financeiros e cripto, além de geopolítica; BBC continua fallback de contexto e não conta como cobertura primária.
- `/noticias` remove do histórico persistente registros antigos que não atendem à nova política. Não há alteração de esquema, carteira, trades, posições ou dados de risco.
- O feed auxiliar usado como veto de notícias também passou a aplicar o filtro de relevância, reduzindo bloqueios por notícias locais sem relação com o ativo.

## 2.11.5 — relatórios consistentes
- `/oportunidades`, `/diagnostico` e `/relatorio` compartilham o mesmo snapshot persistido do scanner de 60s.
- O payload completo de indicadores e fatores é persistido em `score_snapshots.details_json` por migração SQLite aditiva.
- `/diagnostico` apresenta os dois horizontes e identifica corretamente 1m/4h/1d no Swing e 1d/1w no Position; `/relatorio` corrige a rotulagem dos indicadores rápidos.
- Lotes incompletos não são combinados com snapshots anteriores.
- Regras de score, elegibilidade, risco, execução e modo PAPER não foram alteradas.


## 2.11.6 — diagnóstico de execução e volume independente
- O scanner de Swing continua usando 1m como alerta de momentum, mas agora grava uma prévia de execução separada em 4h/1d, reproduzindo os timeframes do ciclo que pode abrir posições.
- `/diagnostico` e `/oportunidades` mostram score e bloqueios do alerta 1m e da prévia 4h/1d, evitando interpretar um score de momentum como autorização de entrada.
- Coinbase passa a fornecer validação independente de volume para 1m, 4h e 1d. Os ratios são calculados por exchange, em candles sincronizados; volumes brutos nunca são somados.
- Falha ou divergência de volume Coinbase é somente diagnóstica nesta versão: não reduz score, não libera entrada e não bloqueia uma entrada por si só.
- A média de referência de volume agora usa os 20 candles anteriores, excluindo o candle avaliado.
- A seleção interna avalia elegibilidade por estratégia e prefere uma alternativa que realmente cumpra todos os critérios e score mínimo, em vez de selecionar apenas a estratégia de maior score bruto. Os critérios de confirmação de tendência, RSI, volume, score 75 e gestão de risco permanecem.
- Nenhuma alteração no perfil de risco, limites, estratégia Swing/Position, Day Trade desativado, carteira inicial ou modo PAPER.
- Migração de banco: nenhuma alteração de esquema necessária.


## 2.12.2 — Backtest parity

Consulte `RELEASE_NOTES_2.12.2.md` para as correções do replay de carteira, sizing, correlação, carteira-base, posições abertas no fim da amostra e limitações de replay macro histórico.


## 2.12.4 — Multiplicador macro baseado em alertas
- Cobertura parcial sem alertas moderados/altos: multiplicador **1,00x**.
- Alerta moderado: **0,75x**.
- Alerta alto: **0,50x** (prioridade sobre moderado).
- Nenhuma fonte primária válida: novas entradas permanecem bloqueadas por segurança; isso não é tratado como alerta de mercado.
- O fallback BBC é contextual e não substitui cobertura primária.


## 2.12.5 — Filtro estrito de relevância macro/geopolítica
- O classificador não confia mais em `market_relevant=True` previamente anexado a uma notícia; título e resumo são reavaliados na ingestão e no fallback.
- Notícias geopolíticas só são retidas quando combinam evento geopolítico identificável com canal específico de transmissão econômica/financeira (energia, petróleo/gás, rotas marítimas, comércio, sanções, cadeias de suprimento, liquidez, dívida ou criptoativos).
- Acidentes locais, ocorrências policiais e notícias sem ligação econômica demonstrável são descartados, mesmo que tenham verbos como “alertou”, “anunciou” ou “liberou”.
- O fallback BBC deixa de transformar verbos genéricos de ação em alerta moderado; severidade moderada/alta exige expressões explícitas de risco econômico/geopolítico.
- Multiplicadores macro da 2.12.4 permanecem: 1,00x sem alertas; 0,75x com alerta moderado; 0,50x com alerta alto; zero fontes primárias válidas mantém bloqueio de novas entradas.
- PAPER exclusivo; Swing/Position mantidos; Day Trade desativado. Nenhuma migração ou alteração do SQLite, carteira, saldos, posições, histórico ou variáveis de ambiente.


## 2.12.6 — Observabilidade do motor e snapshot único de preços

- Novo `/diagnostico_motor` para verificar JobQueue, ciclo Swing/Position, avaliações por ativo e bloqueios da decisão PAPER.
- `/saude` mostra registro do agendador estratégico, intervalo e ciclos iniciados.
- Ciclos estratégicos serializados para evitar sobreposição na mesma instância.
- Auditoria por ativo persiste avaliação, score, horizonte, elegibilidade e resultado da decisão.
- Carteira, risco, resultado e relatórios reutilizam cotações 1m validadas; snapshots com mais de 180s são atualizados em conjunto ou rejeitados, sem fallback silencioso para 15m.
- `/mercado` apresenta idade da cotação e sinaliza leituras vencidas.
- Auditoria de volume explica que os ratios são normalizados pela média histórica de cada venue; divergência relativa não é comparação de volume absoluto.
- Mantidos PAPER-only, spot sem alavancagem, Swing + Position, score mínimo 75, limites de risco existentes e banco SQLite persistente.


## 2.12.7 — Integridade de volume e auditoria entre corretoras

- Volume relativo calculado separadamente por venue, sempre em unidade do ativo-base; volumes absolutos de corretoras diferentes nunca são somados.
- Divergência entre ratios agora usa diferença percentual simétrica, independente da ordem das fontes.
- A auditoria exige 21 candles consecutivos, sem duplicidade, com timestamps idênticos nas fontes participantes. Janelas incompletas ou desalinhadas são classificadas sem produzir comparação enganosa.
- Relatório distingue volume-base observado e estimativa de notional na moeda de cotação (USD/USDT aproximado), sem tratar USDT como paridade exata.
- Falhas e divergências permanecem diagnósticas: não alteram score, elegibilidade, sizing, risco, carteira ou execução.
- Preservados PAPER, Swing + Position, Day Trade desativado, parâmetros e persistência SQLite.


## 2.12.8 — Multi-Exchange Equal Consensus
- Hyperliquid, Binance e Coinbase passam a ser consultadas em paralelo, sem hierarquia de fonte. Cada venue possui peso decisório fixo de 1/3.
- A série técnica é formada por consenso OHLC via média aritmética dos três venues (1/3 cada); timestamps devem coincidir integralmente e todas as divergências par a par precisam ficar dentro de 1,00%.
- Volume é normalizado separadamente pela média móvel dos 20 candles anteriores de cada venue; o motor usa a média dos índices relativos, sem somar volumes brutos.
- Falha, atraso, candle ausente/duplicado, volume inválido ou divergência acima do limite em qualquer fonte bloqueia o consenso. Nenhuma fonte remanescente recebe peso adicional e não existe fallback.
- A qualidade de execução PAPER também passa a validar os três livros em paralelo, com preço médio igualitário e critérios conservadores de spread e profundidade.
- Snapshots antigos sem identificador do novo consenso são invalidados automaticamente e renovados; isso evita reutilizar preços da arquitetura anterior.
- Sem alteração de estratégias Swing/Position, critérios de entrada, risco, alocação, limites, carteira, posições, histórico, banco persistente ou modo PAPER.
