# DomBot Intelligence 2.8.0 — PAPER ONLY

Versão híbrida com seleção automática entre Day Trade e Swing Trade.

- Day Trade: 15m + confirmação 1h; encerramento no primeiro ciclo após a virada do dia em Brasília.
- Swing Trade: 4h + confirmação diária; stop ATR mais amplo.
- Alocação máxima: 15% do patrimônio por operação.
- Risco planejado máximo: 7% do patrimônio até o stop.
- Até 5 posições simultâneas; RR mínimo 2:1; spot sem alavancagem.
- Carteira PAPER resetada uma única vez: US$600 + 5 SOL + 5 HYPE + 0,01 BTC. Os ativos iniciais podem ser vendidos pela estratégia.

## Deploy
1. Faça backup do serviço/banco persistente do Render antes de atualizar.
2. Atualize o código mantendo as variáveis e o Persistent Disk atuais.
3. Na primeira inicialização 2.8.0, o sistema cria `dombot.pre280-backup.sqlite3` e reinicializa o saldo PAPER uma única vez. Não apague o arquivo de backup.
4. Confira `/saude`, `/carteira`, `/risco`, `/desempenho` e `/operacoes` após a inicialização.

A versão continua exclusivamente PAPER. Não conecta endpoints de envio de ordens reais. Leia `RELEASE_NOTES_2.8.0.md` para regras e limitações.
