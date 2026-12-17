# DomBot Intelligence 2.12.11 — Stability & Data Integrity

## Base
Correção conservadora baseada na versão 2.12.7. Não incorpora a arquitetura Equal Consensus das versões 2.12.8/2.12.9 nem mudanças estratégicas posteriores.

## Correções
- Validação cruzada exige janela temporal completa, consecutiva e idêntica entre as fontes.
- Compara OHLC completo com divergência simétrica; lacunas e timestamps duplicados falham de forma segura.
- Normalização OHLCV rejeita dados nulos, duplicados ou estruturalmente inválidos em vez de removê-los silenciosamente.
- Corrige atribuição da fonte operacional usada na auditoria de volume durante fallback Binance + Coinbase.
- Aplica a integridade temporal também ao caminho de consenso do backtest.
- Ledger: fechamento parcial/total, venda de inventário e gestão de stops/checkpoints agora usam transações SQLite de escrita serializadas.
- Previne duplo fechamento, oversell concorrente, stop retrocedido e checkpoint temporal retrocedido.
- Isola chamadas de rede/rotinas bloqueantes do event loop do Telegram; `/saude` responde imediatamente com status de coleta e depois atualiza o relatório.

## Não alterado
- Score, critérios de entrada, estratégia, stop/target, dimensionamento e parâmetros de risco.
- Universo SOL/HYPE/BTC; Swing + Position; Day Trade desativado.
- Hyperliquid primária, Binance validação e Coinbase contingência.
- PAPER somente, spot sem alavancagem.
- Esquema, caminho e conteúdo do banco SQLite; nenhuma migração/reset incluído.

## Validação local
- 206 testes aprovados.
- `python -m compileall -q app tests` aprovado.
- Integridade do arquivo ZIP aprovada.
