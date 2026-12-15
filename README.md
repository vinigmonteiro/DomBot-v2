# DomBot Intelligence
Telegram-based autonomous paper-trading research bot for SOL, HYPE and BTC.

## Start
1. Copy `.env.example` to `.env`.
2. Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_IDS`.
3. `pip install -r requirements.txt`
4. `python -m app.main`

Paper wallet: 5 SOL, 5 HYPE, 0.01 BTC and US$200 cash. SQLite seeds this wallet once.
No real orders are submitted. Spot only; no leverage or shorting.

Risk profile: moderate-aggressive; planned loss budget up to 7% of equity per trade,
35% maximum exposure per asset, 85% total exposure, five open positions, minimum 2:1
risk/reward. Fees are simulated at 0.10%.

Data sources: Coinbase Exchange public candles for SOL/BTC; Hyperliquid public candle endpoint for
HYPE; RSS feeds for news. FRED key is optional. News feeds are not authoritative event
verification. Validate this paper system over an extended period before considering
real execution.

Render: deploy as a Docker Background Worker and mount a persistent disk at `/data`.
Set `DB_PATH=/data/dombot.sqlite3`.


## Market-data provider update
SOL and BTC candles use Coinbase Exchange public market data (USD pairs) to avoid
Binance HTTP 451 restrictions affecting some Render hosting regions. HYPE uses
Hyperliquid's public candle endpoint. No exchange credentials or trading permissions
are required for these read-only data requests.


## Carteira-base e posições do robô
Os 5 SOL, 5 HYPE, 0,01 BTC e US$ 200 são semeados uma única vez como carteira-base.
Os ativos iniciais permanecem no patrimônio e na exposição total, mas não recebem
stops automáticos e não são vendidos pelo motor. Cada nova compra PAPER cria uma
posição independente em SQLite, com quantidade, preço de entrada, stop e alvo próprios.
Fechamentos parciais reduzem somente a posição criada pelo robô. O monitoramento de
saídas roda a cada 15 minutos; relatórios de carteira são enviados a cada hora.
O relatório diário usa TIMEZONE (padrão America/Sao_Paulo).
