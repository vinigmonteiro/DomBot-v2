# DomBot Intelligence 2.8.2 — PAPER ONLY

Versão híbrida com seleção automática entre Day Trade e Swing Trade.

- Day Trade: 15m + confirmação 1h; encerramento no primeiro ciclo após a virada do dia em Brasília.
- Swing Trade: 4h + confirmação diária; stop ATR mais amplo.
- Alocação máxima: 15% do patrimônio por operação.
- Risco planejado máximo: 10% do patrimônio até o stop, antes dos redutores macro/correlação.
- Até 5 posições simultâneas; RR mínimo 2:1; spot sem alavancagem.
- Carteira PAPER da versão 2.8.0: US$600 + 5 SOL + 5 HYPE + 0,01 BTC. Os ativos iniciais podem ser vendidos pela estratégia.
- Inventário inicial com custo de aquisição zero; vendas entram no P&L realizado pelo valor líquido de taxas.
- `/desempenho` separa resultados e amostras entre Day Trade, Swing Trade e carteira inicial.

## Deploy
1. Faça backup do serviço/banco persistente do Render antes de atualizar.
2. Atualize o código mantendo as variáveis e o Persistent Disk atuais.
3. Confirme no Render a variável `RISK_PER_TRADE=0.10`. Ela prevalece sobre o valor padrão do código.
4. Não apague o backup `dombot.pre280-backup.sqlite3` criado na migração 2.8.0. A versão 2.8.2 não executa reset de carteira.
5. Confira `/saude`, `/carteira`, `/risco`, `/desempenho` e `/operacoes` após a inicialização.

A versão continua exclusivamente PAPER. Não conecta endpoints de envio de ordens reais. Consulte `RELEASE_NOTES_2.8.2.md` para detalhes.


### Controle de risco agregado (2.9.0)

`MAX_AGGREGATE_RISK` limita o risco financeiro estimado combinado das posições abertas. Padrão: `0.05` (5% do patrimônio). O limite é um bloqueio de novas entradas; não força liquidação de posições existentes.
