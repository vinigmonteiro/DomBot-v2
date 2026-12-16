import os
from dotenv import load_dotenv
load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED = {int(x) for x in os.getenv("TELEGRAM_ALLOWED_USER_IDS","").split(",") if x.strip().isdigit()}
DB = os.getenv("DB_PATH","./data/dombot.sqlite3")
RISK_ENV_VALUE = os.getenv("RISK_PER_TRADE")
RISK_SOURCE = "variável de ambiente RISK_PER_TRADE" if RISK_ENV_VALUE is not None else "padrão do código"
RISK = float(RISK_ENV_VALUE if RISK_ENV_VALUE is not None else "0.10")
if not 0 < RISK <= 0.20:
    raise ValueError("RISK_PER_TRADE deve estar entre 0 e 0.20.")
# O limite máximo de posições é uma regra fixa do projeto: nunca acima de cinco.
MAX_POS = min(5, max(1, int(os.getenv("MAX_OPEN_POSITIONS", "5"))))
RR = max(2.0, float(os.getenv("MIN_RISK_REWARD", "2.0")))
MAX_ALLOCATION = min(0.15, max(0.01, float(os.getenv("MAX_ALLOCATION_PER_TRADE", "0.15"))))
# Hard portfolio-wide stop-risk ceiling across all open PAPER positions.
MAX_AGGREGATE_RISK = min(0.10, max(0.01, float(os.getenv("MAX_AGGREGATE_RISK", "0.05"))))
INITIAL_CASH = 500.0
DAILY_HOUR = int(os.getenv("DAILY_REPORT_HOUR", "20"))
if not 0 <= DAILY_HOUR <= 23:
    raise ValueError("DAILY_REPORT_HOUR deve estar entre 0 e 23.")
