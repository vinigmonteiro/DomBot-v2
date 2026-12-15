# DomBot Intelligence 2.0.1 — confiabilidade PAPER

## Incluído
- Validação de OHLCV e rejeição de candles inválidos.
- Exclusão do candle de 15 minutos ainda em formação.
- Rejeição de candles defasados (limite de duas janelas do timeframe).
- Monitoramento individual das posições quando uma fonte de outro ativo falha.
- Bloqueio de novas entradas se a cotação de qualquer ativo da carteira estiver indisponível.
- Stop/alvo avaliados pela máxima e mínima do último candle fechado; stop tem prioridade se ambos forem tocados no mesmo candle.
- Simulação de gap na abertura para execução de stop/alvo.
- Indicadores com validação de histórico mínimo e valores finitos.
- Conexões SQLite fechadas explicitamente com commit/rollback.
- Novo comando Telegram `/saude`.
- Limite de posições nunca superior a cinco e RR mínimo nunca inferior a 2:1.
- Logs de sucesso/falha dos relatórios horários e diários.

## Verificação
8 testes automatizados passaram localmente, incluindo integridade da carteira-base, fechamento parcial, dados de mercado, indicadores e stop conservador.

## Limite desta versão
A estratégia de entrada continua sendo a versão técnica fixa. A camada adaptativa (regimes de mercado, score de oportunidades, confirmação multi-timeframe e gestão dinâmica das posições vencedoras) é a próxima etapa. Esta versão não envia ordens reais.
