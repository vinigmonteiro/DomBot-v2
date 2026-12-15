DomBot Intelligence 2.6.6 — PAPER ONLY

## Versão 2.6.6 — Diagnóstico de transporte GDELT e fallback geopolítico (PAPER)

A camada HTTP converte explicitamente o timeout de conexão/leitura em `urllib3.util.Timeout` e registra o objeto efetivo entregue ao transporte, duração das tentativas, cadeia de exceções e presença/host de proxy sem credenciais. Quando GDELT falha, BBC World RSS é consultado como fonte editorial secundária, filtrada por termos geopolíticos e recência de até 48 horas. O fallback é exibido separadamente e não conta como cobertura primária disponível: o estado macro permanece parcial e a política conservadora de risco não é relaxada. Estratégia, parâmetros de risco, `/comandos` e banco persistente permanecem inalterados. Consulte `RELEASE_NOTES_2.6.6.md`.

# DomBot Intelligence
Telegram-based autonomous paper-trading research bot for SOL, HYPE and BTC.

## Versão 2.6.4 — Runtime Identity & Macro Snapshot Consistency (PAPER)

A 2.6.4 identifica versão/build/processo no `/saude`, registra o timeout efetivo do GDELT antes de cada tentativa (connect/read 5/15s por padrão), faz `/macro` reutilizar o snapshot vigente e usa esse mesmo snapshot no `/saude`. O relatório macro passa a explicar unidades e resumos de BLS/BEA, inclusive variações de CPI quando há períodos comparáveis. O cache BEA continua sem contar como fonte disponível, mas diferencia idade da consulta e idade econômica da observação. O pacote não inclui banco SQLite; o Render mantém o banco persistente em `/data/dombot.sqlite3`. `/comandos` e as regras de estratégia permanecem inalterados. Consulte `RELEASE_NOTES_2.6.4.md`.

## Start
1. Copy `.env.example` to `.env`.
2. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_IDS`.
3. `pip install -r requirements.txt`
4. `python -m app.main`

Paper wallet: 5 SOL, 5 HYPE, 0.01 BTC and US$200 cash. SQLite seeds this wallet once.
No real orders are submitted. Spot only; no leverage or shorting.

Risk profile: moderate-aggressive; planned loss budget up to 7% of equity per trade,
no fixed per-asset or total exposure caps, up to five open positions, minimum 2:1
risk/reward. Entries remain spot-only and are limited by available USD cash; no leverage,
borrowing, shorting, or automatic sale of the initial wallet. Fees are simulated at 0.10%.

Data sources: Hyperliquid public SPOT candles quoted in USDC are the primary indicator/volume series for SOL, HYPE and BTC; Binance public SPOT candles quoted in USDT are fetched in parallel for independent validation. RSS feeds provide news context. Validate this paper system over an extended period before considering any real execution.

Render: deploy as a Docker Background Worker and mount a persistent disk at `/data`.
Set `DB_PATH=/data/dombot.sqlite3`.


## Fontes de dados de mercado — revisão 2.5.0
O motor consulta em paralelo duas APIs públicas de mercado, sem chave de autenticação: Hyperliquid Spot em USDC e Binance Spot em USDT, para SOL, HYPE e BTC. A Hyperliquid permanece como série primária para indicadores e volume; a Binance atua como validação cruzada independente.
- Hyperliquid: SOL/USDC, HYPE/USDC e BTC/USDC (identificadores internos resolvidos dinamicamente);
- Binance: SOLUSDT, HYPEUSDT e BTCUSDT (símbolos confirmados via `exchangeInfo`).

Os identificadores internos `@index` da Hyperliquid não são fixados no código: o bot consulta `spotMeta` e resolve o par pela combinação de ativo-base e USDC. A metadata de ambas as fontes fica em cache por até seis horas. Candles são solicitados aos endpoints públicos de cada exchange; somente candles fechados, recentes e com OHLCV válido são aceitos. As integrações são somente leitura: não há chamadas de ordens, autenticação ou permissões de negociação.

A Hyperliquid usa pares USDC resolvidos dinamicamente pela metadata spot. A Binance usa SOLUSDT, HYPEUSDT e BTCUSDT, validados via `exchangeInfo` para confirmar status TRADING e mercado Spot. A validação compara candles fechados sincronizados, com pelo menos três candles comuns e divergência máxima de fechamento de 1,00%. Se qualquer fonte falhar, os candles não sincronizarem ou a divergência superar o limite, o ativo fica indisponível para novas entradas. Não há fallback silencioso. Indicadores e volume continuam sendo calculados sobre a série Hyperliquid; volumes entre exchanges não são somados nem comparados diretamente.


## Carteira-base e posições do robô
Os 5 SOL, 5 HYPE, 0,01 BTC e US$ 200 são semeados uma única vez como carteira-base.
Os ativos iniciais permanecem no patrimônio, mas não recebem stops automáticos e não
são vendidos pelo motor. Não existem tetos fixos de exposição por ativo ou total. Cada
nova compra PAPER cria uma
posição independente em SQLite, com quantidade, preço de entrada, stop e alvo próprios.
Fechamentos parciais reduzem somente a posição criada pelo robô. O monitoramento de
saídas roda a cada 15 minutos; relatórios de carteira são enviados a cada hora.
O relatório diário usa TIMEZONE (padrão America/Sao_Paulo).

## Autonomia de alocação (sem tetos fixos de exposição)
O motor não aplica mais limites máximos percentuais por ativo nem de exposição total.
A seleção de entradas continua condicionada aos filtros técnicos, ao risco planejado
por operação (RISK_PER_TRADE), ao caixa USD disponível, ao limite de posições abertas
e ao RR mínimo. Não há alavancagem, empréstimo, short ou venda automática da carteira-base.
O risco simultâneo agregado pode aumentar quando várias posições estiverem abertas;
o limite de 7% é por operação, não uma garantia de perda máxima agregada da carteira.


### Relatório completo pelo Telegram

Use `/relatorio` para solicitar imediatamente um relatório profissional com carteira e alocação, P&L do bot, risco e posições abertas, indicadores técnicos e filtros de entrada de SOL/HYPE/BTC, últimas movimentações e limitações dos dados. Notícias e contexto macroeconômico são usados apenas na análise interna do motor e não aparecem nos relatórios nem em comandos públicos do Telegram. Alertas RSS com termos de risco severo e relevância para o ativo podem bloquear novas entradas; não geram sinais de compra. O relatório é dividido em mensagens se ultrapassar o limite do Telegram. O envio horário e o fechamento diário usam o mesmo formato expandido.


## Confiabilidade operacional — revisão 2.0
- Somente candles de 15 minutos fechados entram nos indicadores e na gestão de stops.
- Candles com OHLCV inválido ou dados defasados são rejeitados.
- O monitoramento de posições continua individualmente quando uma fonte de outro ativo falha; novas entradas ficam bloqueadas se a carteira não tiver cotações completas e recentes.
- Stops e alvos são verificados pela mínima/máxima do candle fechado. Se ambos forem tocados no mesmo candle, o stop é considerado primeiro, por premissa conservadora. Gaps na abertura são considerados na simulação.
- O comando `/saude` mostra disponibilidade das fontes, horário do último candle fechado, estado e quantidade de posições.
- O limite de posições é limitado no código a cinco; o RR mínimo não pode ser configurado abaixo de 2:1.
- Testes locais: `python -m unittest discover -s tests -v`. Eles verificam validação de candles, rejeição de dados defasados, proteção da carteira-base, fechamento parcial e prioridade conservadora do stop.

Nota histórica: a revisão 2.0 priorizou confiabilidade operacional. A estratégia adaptativa foi introduzida na 2.1.0 e refinada na 2.2.0.


## Versão 2.1.0 — Estratégia adaptativa (PAPER)

A estratégia agora avalia candles fechados de 15 minutos e confirmação de 1 hora. Ela classifica o contexto como alta, baixa, lateral ou transição e calcula scores heurísticos para tendência, rompimento e reversão. Uma entrada exige score mínimo 75/100 e não pode contrariar uma tendência negativa confirmada em 1h.

A gestão de vencedoras realiza 35% em +1R, protege o stop no preço de entrada e pode aplicar trailing stop por ATR após +1,5R. O stop nunca é alargado.

Comandos adicionais: `/oportunidades`, `/estrategia`, `/diagnostico`, `/desempenho`, `/evolucao`, `/correlacao` e `/backtest`. O comando `/backtest` informa que a validação walk-forward ainda não está implementada; métricas não são inventadas.

Consulte `RELEASE_NOTES_2.1.0.md` para regras, premissas e limitações.


## Versão 2.2.0 — Refinamento da estratégia adaptativa (PAPER)

A pontuação agora trata o volume de forma progressiva e específica para cada estratégia: tendência, rompimento e reversão. A reversão exige sinais de recuperação além de RSI baixo; rompimentos exigem expansão de volume. A avaliação combina candles fechados de 15m e 1h com confirmação 4h construída a partir de quatro candles horários completos e consecutivos.

`/oportunidades` apresenta distância até o score mínimo, estado dos timeframes e contribuição de cada fator. `/diagnostico` apresenta os bloqueadores específicos da estratégia dominante. O score mínimo permanece em 75/100.

A versão continua PAPER. Pesos são heurísticos e ainda não foram calibrados por backtest walk-forward; consulte `RELEASE_NOTES_2.2.0.md`.


## Versão 2.3.0 — Monitoramento adaptativo e risco por correlação (PAPER)

- Pré-entrada: scores entre 60 e 74 recebem estado específico e lista das confirmações pendentes; isso não libera entrada.
- Momentum: a aceleração do histograma MACD é avaliada e normalizada pelo ATR.
- Divergência: detector heurístico de divergência altista entre fundos de preço e RSI; não é sinal autônomo de compra.
- Correlação: quando já existem posições abertas, a nova posição reduz o risco dimensionado para 75% ou 50% do risco planejado se a correlação de retornos 15m estiver, respectivamente, acima de 0,70 ou 0,85. Não é um teto de exposição e não aumenta o risco acima de 7%.
- Histórico: o motor grava um snapshot por ativo e candle fechado de 15m na tabela `score_snapshots`, inclusive quando o bot está pausado ou já atingiu o limite de posições.
- `/evolucao` mostra a sequência recente dos scores; `/desempenho` mostra amostras, picos e quantas avaliações chegaram a 60 e 75.
- Os registros de score começam após o deploy; não são reconstruídos retroativamente. Ainda não existe backtest walk-forward validado.
- Testes locais: `python -m unittest discover -s tests -v` (18 testes).


## Versão 2.3.1 — Correções do ciclo automático e relatórios (PAPER)

- O ciclo automático de 15 minutos agora executa mesmo quando ainda não existe `chat_id` registrado. O registro do chat controla somente notificações e relatórios agendados.
- O estado operacional registra horário e resultado do último ciclo e o timestamp do snapshot mais recente; `/saude` apresenta esses dados.
- Falhas de envio no Telegram não são confundidas com falhas do motor PAPER.
- `/evolucao` e `/desempenho` usam quebras de linha reais.
- `/relatorio` identifica corretamente scores de pré-entrada (60–74).
- `/diagnostico` diferencia divergência não detectada de uma confirmação positiva e explica momentum negativo perdendo força.
- Preservados os parâmetros de risco, ativos, carteira-base e execução exclusivamente PAPER.
- Testes locais: `python -m unittest discover -s tests -v` (20 testes).


## Versão 2.3.2 — Auditoria de confiabilidade (PAPER)

- `/saude` verifica 15m, 1h e histórico agregado de 4h.
- O ciclo automático registra status degradado quando há falhas parciais, além de duração e snapshots novos.
- Primeira execução do monitor em 10 segundos; agendamento registrado nos logs.
- Consultas de mercado concorrentes, com timeouts explícitos; RSS também usa timeout.
- SQLite configurado com WAL e busy timeout.
- 24 testes locais aprovados. Consulte `AUDIT_2.3.2.md` e `RELEASE_NOTES_2.3.2.md`.
- Limitação importante: candles intermediários não são reprocessados após interrupções prolongadas; o projeto permanece PAPER e não está validado para execução real.


## Versão 2.3.3 — Diagnóstico e horário de Brasília (PAPER)
- `/saude` exibe timestamps convertidos para `America/Sao_Paulo`, independentemente do fuso dos agendamentos.
- `/comandos` lista os comandos registrados com descrição.
- `/oportunidades`, `/diagnostico` e `/relatorio` diferenciam score atingido de entrada realmente elegível e explicam bloqueios.
- Os filtros e pesos da estratégia permanecem inalterados.
- Testes locais: 30 testes aprovados.


## Versão 2.5.0 — Validação cruzada Hyperliquid + Binance (PAPER)
- Binance Spot adicionada como segunda fonte de dados pública, sem autenticação, para SOLUSDT, HYPEUSDT e BTCUSDT.
- Hyperliquid Spot permanece como série primária para indicadores e volume.
- Validação de candles fechados, sincronizados e divergência máxima de 1,00%.
- Falha de qualquer fonte, falta de sincronização ou divergência acima do limite bloqueia novas entradas do ativo.
- `/saude` apresenta status das fontes, pares e divergências.
- Histórico do ciclo de vida de oportunidades da 2.4.0 preservado.
- Sem alterações no risco, filtros, score mínimo, RR ou modo PAPER.

## Versão 2.4.0 — Histórico do ciclo de vida das oportunidades (PAPER)
- SQLite registra transições OBSERVAÇÃO, PRÉ-ENTRADA, BLOQUEADA e ELEGÍVEL.
- `/oportunidades` mostra a duração do estado atual; `/evolucao` mostra transições recentes.
- Estratégia e parâmetros de risco permanecem inalterados.
- Coinbase não integrada ao motor devido às restrições de uso automatizado nos termos de Market Data.

## Versão 2.3.4 — Fonte única Hyperliquid Spot (PAPER)
- Coinbase removida do caminho de dados de mercado.
- SOL, HYPE e BTC consultados exclusivamente em pares spot cotados em USDC na Hyperliquid.
- Identificadores de pares resolvidos dinamicamente por `spotMeta`; nenhum `@index` é hard-coded.
- `/saude` identifica o provedor e os pares efetivamente resolvidos.
- Validação de candles fechados, frescor e integridade OHLCV preservada.
- Par inexistente, ambíguo ou metadata indisponível causa falha fechada; não há fallback para outra exchange.
- Parâmetros de estratégia, carteira-base, risco e execução PAPER não foram alterados.
- Testes locais: 34 aprovados; compilação Python sem erros.

## Inteligência macroeconômica/geopolítica (2.6.0)
- Fontes: Federal Reserve RSS, BLS RSS + API pública v1, calendário oficial BEA e GDELT DOC 2.0.
- `/macro`: consulta e apresenta eventos, cobertura das fontes e nível de cautela.
- `/noticias`: histórico persistente de notícias macroeconômicas e geopolíticas.
- `/saude`: mostra a última cobertura e estado macro.
- O contexto macro apenas reduz o risco planejado (1,00x / 0,75x / 0,50x). Se todas as cinco fontes falharem, novas entradas são bloqueadas; stops e monitoramento de posições continuam ativos.
- A classificação de manchetes é heurística, não confirma causalidade nem gera sinais de compra. Não é feita coleta de consenso de mercado.


## Versão 2.6.1 — Confiabilidade por ativo e macro (PAPER)

- O ciclo de análise isola falhas por ativo e timeframe. Uma falha em SOL não interrompe snapshots nem avaliação técnica de HYPE/BTC.
- Entradas em ativos saudáveis continuam possíveis se o patrimônio puder ser calculado com cotações atuais ou referências validadas com até 1 hora. O ativo com feed defeituoso permanece bloqueado individualmente.
- Se uma posição aberta não tiver feed 15m validado, novas entradas são bloqueadas quando a correlação não puder ser calculada com segurança.
- Divergência Hyperliquid/Binance continua limitada a 1,00%; o diagnóstico informa candle de maior divergência, preços das duas fontes e divergência do último candle.
- GDELT usa timeout ampliado, uma repetição com espera curta e cache de até 30 minutos. Itens de cache são explicitamente marcados como desatualizados e a fonte continua contabilizada como indisponível, mantendo a redução de risco por cobertura parcial.
- Observações BLS identificam o período observado separadamente da hora de coleta. O calendário BEA é identificado explicitamente como calendário, não como valor publicado de PCE/PIB.
- `/saude` exibe a última coleta macro persistida e informa que o comando não dispara uma nova coleta.
- Parâmetros de risco, score, RR, limites de posições, carteira-base e modo PAPER foram preservados.

Limitação conhecida: a integração BEA desta versão continua consultando o calendário oficial; não apresenta valores observados de PCE/PIB. Não se deve interpretar itens do calendário como divulgação econômica efetiva.


## Versão 2.6.2 — integridade de mercado e inteligência macro

- Validação cruzada mantém o limite estrito de 1,00%. Um único candle histórico discrepante só é colocado em quarentena quando está entre dois candles vizinhos sincronizados e ambos respeitam o limite; candles em sequência, nas bordas ou múltiplos outliers continuam bloqueando o ativo. O candle suspeito é removido também da série primária usada nos indicadores.
- GDELT usa timeout de leitura explícito de 15 segundos, retry único e cache marcado como desatualizado.
- BLS calcula variação mensal e anual dos índices CPI total e núcleo, além de manter desemprego e payroll.
- BEA agora exige `BEA_API_KEY` e consulta observações NIPA efetivas de PCE, núcleo do PCE e PIB; o calendário não é contado como dado econômico. A API do BEA exige chave registrada.
- `/comandos` usa quebras de linha reais, separa comando e descrição e envia o texto com divisão segura para Telegram.
- O arquivo SQLite local de desenvolvimento não é distribuído no pacote; mantenha o disco `/data` existente no Render.

Configure `BEA_API_KEY` no ambiente do Render para habilitar a fonte BEA. Sem a chave, a fonte é declarada indisponível e a cobertura macro permanece parcial; o bot não inventa dados.

Cadastre gratuitamente a chave em https://apps.bea.gov/api/signup/ e informe o valor de 36 caracteres em `BEA_API_KEY` nas variáveis de ambiente do Render. O BEA exige chave registrada para consultas de dados via API.
