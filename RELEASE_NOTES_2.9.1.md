# DomBot Intelligence 2.9.1 — Execution Integrity & Walk-Forward PAPER

## Escopo
Atualização sobre a 2.9.0. Preserva a carteira, o histórico, as posições e o inventário existente. Não executa reset, não apaga o SQLite e permanece PAPER ONLY.

## Correções e melhorias
- Revalidação transacional/atômica do limite agregado de risco (5% padrão) e do máximo de cinco posições na própria abertura da posição.
- Encerramento Day Trade a partir de 23h45 no fuso America/Sao_Paulo; se o processo ficar indisponível, o próximo ciclo detecta a data vencida e tenta encerrar com candle validado. Sem preço válido, mantém a posição e bloqueia nova entrada no ativo.
- Validação read-only do livro Hyperliquid Spot e Binance Spot antes de entrada: spread máximo 30 bps, divergência máxima 1%, profundidade do melhor nível >=1,25x notional. Falha de fonte ou livro inválido bloqueia a entrada.
- Preço simulado de compra ajustado por meia largura do maior spread observado; stop, alvo, risco e quantidade são recalculados a partir do preço ajustado.
- Cache persistente BLS API de 6h; fallback stale até 48h explicitamente marcado e não contado como fonte atual.
- Diagnósticos de volume com quatro casas decimais para tornar visíveis diferenças junto aos limiares.
- Backtest walk-forward: decisões usam apenas candles disponíveis até o timestamp, entrada no candle seguinte, stop vence colisão stop/alvo no mesmo candle, taxas e slippage conservador de 10 bps por lado. Métricas exibidas por unidade, sem alegar retorno da carteira.
- Relatório `/risco` passa a exibir o teto agregado de novas entradas.

## Testes
- `python -m compileall -q app tests`: aprovado.
- `PYTHONPATH=. python -m pytest -q`: 111 testes aprovados.
- Testes cobrem persistência, risco agregado transacional, limite de posições, volume, parser de livro, cache BLS, fechamento Day Trade e lógica walk-forward.

## Limitações de validação
- Este ambiente não possui acesso à internet e não permite validar ao vivo as respostas atuais dos livros Hyperliquid/Binance nem a disponibilidade externa do BLS/GDELT. Essas integrações têm testes unitários/mocks; a confirmação operacional real ocorre no Render após o deploy.
- O backtest usa histórico de mercado obtido no momento da execução; não substitui paper trading prospectivo nem valida robustez fora da amostra. P&L por unidade não incorpora sizing histórico de carteira.
- Slippage é aproximação conservadora baseada no spread observado; não modela impacto completo em profundidade além do melhor nível. A regra de profundidade mínima limita esse risco, mas não o elimina.

## Deploy
- Fazer backup do Persistent Disk.
- Preservar `/data/dombot.sqlite3` e `DB_PATH=/data/dombot.sqlite3`.
- Não incluir/copiar banco SQLite local. O pacote de release não contém banco.
- Rotacionar as credenciais que foram expostas anteriormente e atualizar variáveis no Render.
- Continuar PAPER ONLY.
