# DomBot Intelligence 2.12.4 — Alert-Driven Macro Risk / PAPER ONLY

## Política de risco macroeconômico
- Removido o redutor automático de risco por cobertura parcial de fontes.
- Cobertura parcial sem alertas moderados ou altos mantém multiplicador em **1,00x**.
- Um ou mais alertas moderados aplicam **0,75x**.
- Um ou mais alertas altos aplicam **0,50x**, prevalecendo sobre alertas moderados.
- A indisponibilidade de fontes, por si só, não é classificada como alerta de mercado.
- Segurança preservada: quando nenhuma fonte primária válida está disponível (`sources_ok <= 0`), novas entradas continuam bloqueadas (`0,00x`) até existir contexto macro válido.
- O fallback BBC permanece contextual e não conta como fonte primária; alertas classificados nele podem contribuir para a severidade, sem alterar a contagem de cobertura primária.

## Compatibilidade e segurança
- PAPER ONLY; nenhuma execução real habilitada.
- Estratégias Swing Trade e Position Trade; Day Trade permanece desativado.
- Não altera banco SQLite, saldos, posições, histórico ou variáveis de ambiente.
