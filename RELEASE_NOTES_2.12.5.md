# DomBot Intelligence 2.12.5 — Strict Macro News Relevance / PAPER ONLY

## Correção do classificador
- Reavalia título e resumo em cada etapa; `market_relevant=True` não é mais aceito como bypass.
- BBC fallback exige canal de transmissão específico para mercados: energia/petróleo/gás, rotas marítimas, comércio/cadeia de suprimentos, sanções financeiras, liquidez/dívida soberana ou criptoativos.
- Acidentes locais, notícias policiais e ocorrências sem transmissão econômica demonstrável são descartados.
- Verbos genéricos (alertou, anunciou, liberou, assinou, etc.) não elevam severidade para MODERADO.
- Severidade geopolítica moderada/alta depende de expressões explícitas de risco econômico ou escalada.

## Política de risco preservada (2.12.4)
- Sem alertas: 1,00x.
- Alerta moderado: 0,75x.
- Alerta alto: 0,50x, prevalecendo sobre moderado.
- Zero fontes primárias válidas: novas entradas bloqueadas.

## Segurança e compatibilidade
- PAPER ONLY; sem ordens reais, chaves privadas ou assinaturas.
- Swing Trade e Position Trade mantidos; Day Trade desativado.
- Sem alteração de banco SQLite, saldos, posições, histórico ou variáveis de ambiente.
