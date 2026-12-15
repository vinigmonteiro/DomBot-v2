# DomBot Intelligence 2.3.2 — Reliability Audit (PAPER)

## Melhorias aplicadas
- `/saude` verifica agora os três níveis necessários pelo motor: candles fechados de 15m, candles de 1h e disponibilidade de histórico 4h agregado.
- O monitor automático diferencia ciclos `OK`, `DEGRADADO`, `SEM SNAPSHOT` e `ERRO`; não marca como saudável um ciclo que retornou falhas de dados ou avaliação.
- O estado operacional registra duração do ciclo e quantidade de novos snapshots gravados.
- A primeira execução automática foi antecipada para 10 segundos após a inicialização e o agendamento fica explícito nos logs.
- Consultas de mercado para SOL, HYPE e BTC são concorrentes, mantendo resultados em ordem determinística e erros isolados por ativo.
- Chamadas HTTP de mercado usam timeout explícito de conexão/leitura (5s/12s).
- RSS é baixado com timeout explícito antes do parsing, evitando que uma fonte externa bloqueie indefinidamente o ciclo.
- SQLite usa WAL e busy_timeout para melhorar a resiliência de leituras/escritas.
- Logging padronizado no processo principal; TIMEZONE inválido gera erro de configuração claro.
- A suíte de testes foi ampliada de 20 para 24 testes.

## Restrições preservadas
- PAPER somente; nenhum endpoint de envio de ordens foi adicionado.
- Universo: SOL, HYPE e BTC.
- Carteira-base: 5 SOL, 5 HYPE, 0,01 BTC e US$200.
- Risco planejado: 7% do patrimônio por operação, reduzido pelo multiplicador de correlação existente.
- Até 5 posições simultâneas; RR mínimo de 2:1.
- Sem alavancagem, empréstimo, short ou tetos fixos de exposição.
- Pesos da estratégia, score mínimo 75 e critérios de entrada não foram alterados.

## Resultado da auditoria estática
- Nenhum uso de `eval()` ou `exec()` encontrado.
- Nenhuma credencial de exchange ou endpoint de envio de ordens encontrado no código.
- Nenhum segredo hardcoded encontrado no pacote.
- O arquivo `.env` real não é incluído no ZIP; somente `.env.example`.

## Limitações que permanecem
- A estratégia ainda não possui backtest walk-forward validado; scores são heurísticos e não probabilidades de lucro.
- O monitoramento de stop/target usa candles fechados e o candle mais recente disponível. Uma interrupção longa do serviço pode deixar candles intermediários sem replay; isso deve ser tratado numa etapa específica de recuperação histórica de posições antes de qualquer migração para execução real.
- Testes locais não comprovam disponibilidade real dos provedores, entrega Telegram nem comportamento do Render. O deploy precisa ser validado pelos logs e pelo `/saude`.
- O sistema continua estritamente PAPER. Não habilitar execução real com base apenas nesta auditoria.

## Validação local
- `python -m compileall -q app tests` — aprovado.
- `python -m unittest discover -s tests -v` — 24 testes aprovados.
