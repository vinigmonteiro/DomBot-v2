# DomBot Intelligence 2.11.6

## Objetivo
Melhorar a transparência da elegibilidade e da validação de volume sem flexibilizar os filtros de segurança nem enviar ordens reais.

## Alterações
- Swing mantém o scanner de momentum 1m e passa a incluir, no mesmo snapshot persistido, uma prévia de execução 4h/1d que reproduz a avaliação técnica usada por `cycle()`.
- `/diagnostico` e `/oportunidades` separam alerta 1m de prévia operacional 4h/1d, exibindo os scores e bloqueios de cada etapa.
- Coinbase Spot passa a ser consultada independentemente para diagnóstico de volume em 1m, 4h e 1d. Ratios HL e Coinbase são calculados separadamente sobre candles sincronizados; volumes brutos não são combinados.
- A comparação de ratios usa diferença relativa de até 50% como status `AGREEMENT`; acima disso `DIVERGENCE`. Desalinhamento temporal gera `MISALIGNED`. Estes status são diagnósticos e não alteram score ou elegibilidade.
- Coinbase indisponível é apresentado como `COINBASE_UNAVAILABLE`; não bloqueia por si só a análise existente.
- A referência de volume passa a ser a média dos 20 candles fechados anteriores (`shift(1)`), excluindo o candle atual.
- A seleção de setup avalia a elegibilidade de TENDÊNCIA, ROMPIMENTO e REVERSÃO individualmente. Se uma estratégia de maior score estiver bloqueada e outra estratégia atingir 75 e cumprir seus filtros, a alternativa elegível é selecionada. Se nenhuma for elegível, permanece a estratégia de maior score para diagnóstico.

## Regras preservadas
- PAPER exclusivo; nenhum endpoint de envio de ordens é usado.
- Ativos SOL, HYPE e BTC.
- Swing com decisão 4h e confirmação 1d; 1m é alerta de momentum. Position com decisão 1d e confirmação 1w.
- Day Trade desativado.
- Score mínimo 75/100.
- RISK_PER_TRADE, alocação máxima, teto agregado, até cinco posições, RR mínimo e spot sem alavancagem inalterados.
- Carteira inicial, histórico, posições e SQLite `/data/dombot.sqlite3` preservados. Nenhum reset ou migração de esquema.
- Hyperliquid continua fonte primária e Binance valida OHLC; Coinbase mantém contingência de mercado e adiciona diagnóstico independente de volume.

## Validação local
- `python -m compileall -q app tests`: aprovado.
- `PYTHONPATH=. pytest -q`: 164 testes aprovados.

## Observação de implantação
Este pacote é um artefato local de preparação. Não foi publicado no GitHub nem implantado no Render. A versão ativa permanece 2.11.5 até o usuário realizar o deploy e confirmar `/saude`. Após deploy, iniciar novo período de observação PAPER.
