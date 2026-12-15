# DomBot Intelligence 2.6.4 — Runtime Identity & Macro Snapshot Consistency (PAPER)

## Correções
- Identidade de runtime: `/saude` informa versão, commit Render (quando disponível) e PID do processo; startup log registra versão e timeout efetivo do GDELT.
- GDELT: timeout efetivo connect/read (5/15s por padrão) é registrado antes de cada tentativa e exibido no snapshot mesmo quando a requisição falha. O User-Agent também identifica a versão executada.
- Macro/saúde: `/macro` reutiliza o snapshot vigente por até 15 minutos, em vez de forçar uma segunda coleta; `/saude` usa o mesmo snapshot em memória para resumo e detalhes por fonte. Após reinício, mostra o resumo persistido até a primeira coleta da sessão.
- BEA: cache de fallback continua sem contar como fonte disponível, mas a mensagem deixa claro que a idade exibida é o tempo desde a última consulta bem-sucedida, não a idade econômica da observação.
- Indicadores: títulos BLS identificam unidades (percentual, milhares de empregos ou pontos de índice); a resposta `/macro` passa a mostrar também o resumo metodológico e as variações calculadas para séries CPI quando há períodos comparáveis.
- Distribuição: remove o arquivo SQLite vazio incluído acidentalmente no ZIP anterior. O banco real do Render em `/data/dombot.sqlite3` não é incluído nem alterado.
- `/comandos`: sem alterações.

## Regras preservadas
- PAPER exclusivo; nenhuma ordem real.
- Estratégia, risco-base de 7%, máximo de cinco posições, RR mínimo 2:1, filtros, stops e carteira-base inalterados.
- Sem alteração do esquema SQLite.

## Validação
- 73 testes automatizados aprovados; a importação do módulo de notícias nos testes de isolamento usou um stub temporário de `feedparser` porque o ambiente de validação estava sem acesso à internet para instalar a dependência. O pacote mantém `feedparser==6.0.11` em `requirements.txt`.
- Testes automatizados simulados para unidades BLS, timeout GDELT em falha e reutilização do snapshot macro.
- Não houve validação live das APIs externas neste ambiente.
