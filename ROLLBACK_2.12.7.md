# Rollback para DomBot Intelligence 2.12.7

Esta distribuição restaura o código-fonte da versão 2.12.7 a partir do pacote original `DomBot-Intelligence-2.12.7-VOLUME-DATA-INTEGRITY-PAPER.zip`.

## Escopo preservado
- PAPER exclusivo; spot sem alavancagem.
- Swing + Position; Day Trade desativado.
- Ativos SOL, HYPE e BTC.
- Configurações de risco e parâmetros de estratégia permanecem os definidos no ambiente do Render.

## Procedimento seguro
1. Faça backup do disco persistente `/data` antes da troca.
2. Substitua os arquivos do repositório pelos arquivos desta distribuição e faça commit/push.
3. No Render, confirme que o serviço continua usando o mesmo disco persistente montado em `/data`.
4. Não exclua, recrie, formate nem substitua `/data/dombot.sqlite3`.
5. Não altere variáveis de ambiente durante o rollback.
6. Após o deploy, confirme `/saude`, `/carteira`, `/risco` e `/operacoes`.

Este pacote não contém banco SQLite, tokens ou credenciais. A versão 2.12.7 mantém a validação estrita de volume de três fontes; não inclui as alterações de auditoria OHLC introduzidas nas versões posteriores.
