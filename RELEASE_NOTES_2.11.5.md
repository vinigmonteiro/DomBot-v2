# DomBot Intelligence 2.11.5

## Correção: relatórios consistentes de oportunidades e diagnóstico
- `/oportunidades`, `/diagnostico` e a análise técnica de `/relatorio` agora leem o mesmo lote de seis avaliações persistidas pelo scanner automático de 60 segundos (SOL, HYPE e BTC × Swing e Position).
- Os relatórios não executam consultas independentes às fontes de mercado; scores divergentes entre comandos deixam de ser causados por leituras feitas em instantes diferentes.
- O scanner persiste o payload técnico completo de cada avaliação em `score_snapshots.details_json`, incluindo indicadores, pontuações por estratégia, fatores, tendências, bloqueios e motivos.
- A migração SQLite é aditiva (`ALTER TABLE`); não apaga nem recria banco, carteira, posições, histórico ou configurações.
- `/diagnostico` mostra Swing e Position separadamente para cada ativo, com timeframes corretos: Swing usa fast 1m, estrutura 4h e confirmação 1d; Position usa fast 1d, estrutura 1d e confirmação 1w.
- Se o último lote estiver incompleto, os comandos avisam e aguardam o próximo ciclo, sem misturar amostras de horários diferentes.
- `/relatorio` também usa o snapshot compartilhado e corrige a rotulagem dos indicadores rápidos (1m no Swing, 1d no Position), separando-os da estrutura decisória (4h/1d).
- A seleção da estratégia e os critérios de entrada não foram alterados.

## Preservações
- PAPER exclusivo; nenhuma ordem real é enviada.
- Swing + Position; Day Trade continua desativado.
- Carteira, parâmetros de risco, fontes de mercado, contingência Coinbase e ciclo de execução permanecem inalterados.

## Validação local
- `python -m compileall -q app tests`: aprovado.
- `PYTHONPATH=. python -m pytest -q`: 159 testes aprovados.
