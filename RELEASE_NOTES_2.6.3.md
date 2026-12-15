# DomBot Intelligence 2.6.3 — Macro Reliability (PAPER)

## Correções
- BLS: valores `-`, vazios, inválidos ou não finitos são tratados como observações ausentes. A série usa a última observação numérica válida e falhas pontuais não descartam as demais séries.
- GDELT: timeout de leitura configurável, mas nunca inferior a 15 segundos; timeout efetivo de conexão/leitura passa a aparecer no snapshot de saúde. Retry permanece limitado.
- BEA: até três tentativas para HTTP 503 e falhas transitórias de conexão/timeout, com espera progressiva e respeito limitado a `Retry-After`.
- BEA: último conjunto completo de observações válidas é mantido em cache na memória do processo. Se a API falhar, o cache é apresentado como `STALE`, com idade explícita, por até 48 horas; cache antigo não conta como fonte disponível.
- BEA: erros HTTP não propagam a URL com `UserID`; logs e mensagens de erro mantêm a credencial mascarada.
- Macro/saúde: snapshot por fonte com status, horário, quantidade de itens e idade. `/macro` e `/saude` usam o mesmo snapshot em memória da coleta mais recente; o resumo macro continua nas chaves já existentes do SQLite, sem alteração de esquema ou criação de novas chaves persistentes. Após reinício, os detalhes por fonte reaparecem na primeira coleta.
- FED: releases sem data ou com publicação anterior a 30 dias deixam de ser reapresentados no radar como eventos recentes.
- `/comandos`: nenhuma alteração nesta versão.

## Regras preservadas
- PAPER exclusivo; nenhuma integração de envio de ordens reais.
- Estratégia, risco-base de 7%, limite de cinco posições, RR mínimo 2:1, filtros técnicos, stops e carteira-base permanecem inalterados.
- A cobertura parcial continua reduzindo o risco; dados em cache desatualizados não contam como fonte disponível.

## Testes
- Testes unitários e de integração simulada para valores ausentes do BLS, retry BEA 503, cache BEA stale, timeout GDELT, snapshot individual por fonte e deduplicação temporal FED.
- Não foi realizada consulta live às APIs externas durante a validação deste pacote.
