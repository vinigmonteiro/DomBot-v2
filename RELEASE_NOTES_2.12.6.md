# DomBot Intelligence 2.12.6 — ENGINE OBSERVABILITY & SHARED PRICE SNAPSHOT (PAPER)

## Escopo
Atualização incremental sobre 2.12.5. Mantém PAPER-only, spot sem alavancagem, universo SOL/HYPE/BTC, Swing + Position, Day Trade desativado, score mínimo 75, risco planejado configurado por ambiente e limites existentes. Não executa ordens reais.

## Alterações
- Instrumentação persistente do ciclo estratégico: início, conclusão, duração, contagem de ciclos, estado do agendador e snapshots.
- Serialização do callback estratégico para impedir sobreposição de ciclos na mesma instância.
- Novo comando `/diagnostico_motor`: verifica presença do job no JobQueue, próxima execução, intervalo, contagem, histórico de avaliações Swing/Position e motivo de decisão por ativo.
- `/saude` agora informa se o motor estratégico foi registrado e quantos ciclos foram iniciados.
- Auditoria por ativo persistida com score, modo, timeframe, elegibilidade, pré-entrada, bloqueios e resultado do fluxo PAPER.
- Preços de carteira, risco e relatórios passam a reutilizar o snapshot validado de 1 minuto. Se estiver ausente ou com mais de 180 segundos, tenta uma atualização conjunta 1m; se a atualização falhar, não usa silenciosamente preço 15m ou cache vencido.
- `/mercado` informa a idade da cotação e marca leituras acima de 180 segundos como vencidas.
- `/resultado` reutiliza o mesmo snapshot de preços na carteira e no P&L da resposta.
- Diagnóstico de volume esclarece que cada venue calcula atividade relativa contra sua própria média de 20 candles; diferenças de ratio não representam comparação de volume absoluto. O status continua diagnóstico e não altera score nem elegibilidade.

## Persistência e segurança
- Não altera schema, não apaga dados, não reinicializa saldos e não muda o marcador de reset 2.11.0.
- Mantém `DB_PATH` e o volume persistente do Render.
- Não adiciona endpoints de ordens reais nem habilita alavancagem.

## Testes
- `compileall` em `app/` e `tests/`.
- Suíte completa: 194 testes aprovados.
