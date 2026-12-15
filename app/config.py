import os
from dotenv import load_dotenv
load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED = {int(x) for x in os.getenv("TELEGRAM_ALLOWED_USER_IDS","").split(",") if x.strip().isdigit()}
DB = os.getenv("DB_PATH","./data/dombot.sqlite3")
RISK = float(os.getenv("RISK_PER_TRADE","0.07"))
ASSET_CAP = float(os.getenv("MAX_ASSET_EXPOSURE","0.35"))
TOTAL_CAP = float(os.getenv("MAX_TOTAL_EXPOSURE","0.85"))
MAX_POS = int(os.getenv("MAX_OPEN_POSITIONS","5"))
RR = float(os.getenv("MIN_RISK_REWARD","2.0"))
DAILY_HOUR = int(os.getenv("DAILY_REPORT_HOUR","20"))
