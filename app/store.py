import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from .config import DB

INITIAL = {"SOL":5.0,"HYPE":5.0,"BTC":0.01,"USD":200.0}
FEE = 0.001

def db():
    Path(DB).parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    return c

def init():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY,v TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY,ts TEXT,symbol TEXT,side TEXT,qty REAL,price REAL,fee REAL,stop REAL,target REAL,rationale TEXT,status TEXT)")
    if get("seeded","0")!="1":
        for k,v in INITIAL.items(): put("bal_"+k,v)
        put("seeded","1"); put("paused","0")

def get(k,d=""):
    with db() as c:
        r=c.execute("SELECT v FROM state WHERE k=?",(k,)).fetchone()
        return r["v"] if r else str(d)

def put(k,v):
    with db() as c: c.execute("INSERT INTO state VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",(k,str(v)))

def balances(): return {k:float(get("bal_"+k,v)) for k,v in INITIAL.items()}
def paused(): return get("paused","0")=="1"
def set_paused(v): put("paused","1" if v else "0")

def equity(prices):
    b=balances()
    return b["USD"]+sum(b[a]*prices[a] for a in ("SOL","HYPE","BTC"))

def trade(symbol,side,qty,price,stop,target,rationale):
    b=balances(); n=qty*price; fee=n*FEE
    if side=="BUY":
        if n+fee>b["USD"]: return False
        b["USD"]-=n+fee; b[symbol]+=qty; status="OPEN"
    else:
        if qty>b[symbol]: return False
        b["USD"]+=n-fee; b[symbol]-=qty; status="CLOSED"
    for k,v in b.items(): put("bal_"+k,v)
    with db() as c:
        c.execute("INSERT INTO trades(ts,symbol,side,qty,price,fee,stop,target,rationale,status) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (datetime.now(timezone.utc).isoformat(),symbol,side,qty,price,fee,stop,target,rationale,status))
        if side == "SELL":
            c.execute("UPDATE trades SET status='CLOSED' WHERE id=(SELECT id FROM trades WHERE symbol=? AND side='BUY' AND status='OPEN' ORDER BY id DESC LIMIT 1)", (symbol,))
    return True

def open_trades():
    with db() as c: return c.execute("SELECT * FROM trades WHERE status='OPEN'").fetchall()

def history(n=15):
    with db() as c: return c.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?",(n,)).fetchall()
