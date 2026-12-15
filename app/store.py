import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone
from .config import DB

INITIAL = {"SOL": 5.0, "HYPE": 5.0, "BTC": 0.01, "USD": 200.0}
FEE = 0.001  # 0.10% por execução


@contextmanager
def db():
    """Yield a SQLite connection and always commit/rollback and close it."""
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        c.execute("""CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY, ts TEXT, symbol TEXT, side TEXT,
            qty REAL, price REAL, fee REAL, stop REAL, target REAL,
            rationale TEXT, status TEXT
        )""")
        trade_columns = {row[1] for row in c.execute("PRAGMA table_info(trades)").fetchall()}
        if "position_id" not in trade_columns:
            c.execute("ALTER TABLE trades ADD COLUMN position_id INTEGER")
        c.execute("""CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, qty REAL NOT NULL,
            entry_price REAL NOT NULL, stop REAL NOT NULL, target REAL NOT NULL,
            entry_fee_remaining REAL NOT NULL DEFAULT 0,
            rationale TEXT NOT NULL, opened_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'OPEN',
            realized_pnl REAL NOT NULL DEFAULT 0,
            partial_taken INTEGER NOT NULL DEFAULT 0
        )""")
        position_columns = {row[1] for row in c.execute("PRAGMA table_info(positions)").fetchall()}
        if "realized_pnl" not in position_columns:
            c.execute("ALTER TABLE positions ADD COLUMN realized_pnl REAL NOT NULL DEFAULT 0")
        if "partial_taken" not in position_columns:
            c.execute("ALTER TABLE positions ADD COLUMN partial_taken INTEGER NOT NULL DEFAULT 0")
    # A carteira-base é semeada uma única vez e nunca é convertida em posições
    # controladas pelo robô. Ela permanece no saldo patrimonial de referência.
    if get("seeded", "0") != "1":
        for key, value in INITIAL.items():
            put("bal_" + key, value)
        put("seeded", "1")
        put("paused", "0")


def get(key, default=""):
    with db() as c:
        row = c.execute("SELECT v FROM state WHERE k=?", (key,)).fetchone()
        return row["v"] if row else str(default)


def put(key, value):
    with db() as c:
        c.execute(
            "INSERT INTO state(k,v) VALUES(?,?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (key, str(value)),
        )


def balances():
    return {key: float(get("bal_" + key, value)) for key, value in INITIAL.items()}


def paused():
    return get("paused", "0") == "1"


def set_paused(value):
    put("paused", "1" if value else "0")


def equity(prices):
    b = balances()
    return b["USD"] + sum(b[asset] * prices[asset] for asset in ("SOL", "HYPE", "BTC"))


def open_positions():
    with db() as c:
        return c.execute(
            "SELECT * FROM positions WHERE status='OPEN' AND qty>0 ORDER BY id"
        ).fetchall()


def open_position(symbol, qty, price, stop, target, rationale):
    """Open a bot-owned PAPER position; initial wallet holdings are untouched."""
    symbol = symbol.upper()
    if symbol not in ("SOL", "HYPE", "BTC") or qty <= 0 or price <= 0:
        return False
    notional = qty * price
    fee = notional * FEE
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        row = c.execute("SELECT v FROM state WHERE k='bal_USD'").fetchone()
        cash = float(row["v"]) if row else INITIAL["USD"]
        if notional + fee > cash:
            return False
        c.execute("UPDATE state SET v=? WHERE k='bal_USD'", (str(cash - notional - fee),))
        c.execute(
            "INSERT INTO state(k,v) VALUES(?,?) "
            "ON CONFLICT(k) DO UPDATE SET v=CAST(state.v AS REAL)+CAST(excluded.v AS REAL)",
            ("bal_" + symbol, str(qty)),
        )
        cur = c.execute(
            "INSERT INTO positions(symbol,qty,entry_price,stop,target,entry_fee_remaining,rationale,opened_at,status) "
            "VALUES(?,?,?,?,?,?,?,?, 'OPEN')",
            (symbol, qty, price, stop, target, fee, rationale, now),
        )
        position_id = int(cur.lastrowid)
        c.execute(
            "INSERT INTO trades(ts,symbol,side,qty,price,fee,stop,target,rationale,status,position_id) "
            "VALUES(?,?,?,?,?,?,?,?,?, 'OPEN', ?)",
            (now, symbol, "BUY", qty, price, fee, stop, target, rationale, position_id),
        )
        return position_id


def close_position(position_id, qty, price, rationale):
    """Close all or part of one bot-owned position, never touching base holdings."""
    if qty <= 0 or price <= 0:
        return False
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        pos = c.execute(
            "SELECT * FROM positions WHERE id=? AND status='OPEN'", (position_id,)
        ).fetchone()
        if not pos or qty > float(pos["qty"]) + 1e-10:
            return False
        qty = min(qty, float(pos["qty"]))
        symbol = pos["symbol"]
        fee = qty * price * FEE
        remaining = max(0.0, float(pos["qty"]) - qty)
        # A venda só debita a quantidade atribuída a esta posição do bot.
        bal_row = c.execute("SELECT v FROM state WHERE k=?", ("bal_" + symbol,)).fetchone()
        cash_row = c.execute("SELECT v FROM state WHERE k='bal_USD'").fetchone()
        asset_balance = float(bal_row["v"]) if bal_row else 0.0
        cash = float(cash_row["v"]) if cash_row else 0.0
        if qty > asset_balance + 1e-9:
            raise RuntimeError(f"Saldo agregado insuficiente para fechar posição {position_id}.")
        c.execute("UPDATE state SET v=? WHERE k=?", (str(asset_balance - qty), "bal_" + symbol))
        c.execute("UPDATE state SET v=? WHERE k='bal_USD'", (str(cash + qty * price - fee),))
        fee_remaining = float(pos["entry_fee_remaining"])
        allocated_entry_fee = fee_remaining * (qty / float(pos["qty"]))
        new_fee_remaining = max(0.0, fee_remaining - allocated_entry_fee)
        new_status = "CLOSED" if remaining <= 1e-10 else "OPEN"
        realized_delta = qty * (price - float(pos["entry_price"])) - allocated_entry_fee - fee
        c.execute(
            "UPDATE positions SET qty=?,entry_fee_remaining=?,status=?,realized_pnl=realized_pnl+? WHERE id=?",
            (0.0 if new_status == "CLOSED" else remaining, new_fee_remaining, new_status, realized_delta, position_id),
        )
        c.execute(
            "INSERT INTO trades(ts,symbol,side,qty,price,fee,stop,target,rationale,status,position_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (now, symbol, "SELL", qty, price, fee, pos["stop"], pos["target"], rationale,
             "CLOSED" if new_status == "CLOSED" else "PARTIAL", position_id),
        )
        c.execute(
            "UPDATE trades SET status=? WHERE position_id=? AND side='BUY'",
            ("CLOSED" if new_status == "CLOSED" else "PARTIAL", position_id),
        )
        return True


def history(n=15):
    with db() as c:
        return c.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (n,)).fetchall()


def trade_count():
    with db() as c:
        return int(c.execute("SELECT COUNT(*) AS n FROM trades").fetchone()["n"])


def performance(prices):
    """Return realized and estimated unrealized P&L for bot-owned positions only."""
    with db() as c:
        realized = float(c.execute("SELECT COALESCE(SUM(realized_pnl),0) AS v FROM positions").fetchone()["v"])
        rows = c.execute("SELECT * FROM positions WHERE status='OPEN'").fetchall()
    unrealized = 0.0
    for pos in rows:
        qty = float(pos["qty"])
        price = float(prices[pos["symbol"]])
        unrealized += (price - float(pos["entry_price"])) * qty
        unrealized -= float(pos["entry_fee_remaining"]) + qty * price * FEE
    return realized, unrealized


def update_position_management(position_id, stop=None, partial_taken=None):
    """Persist monotonic stop updates and one-time partial-profit state."""
    with db() as c:
        row = c.execute("SELECT stop, partial_taken FROM positions WHERE id=? AND status='OPEN'", (position_id,)).fetchone()
        if not row:
            return False
        new_stop = max(float(row["stop"]), float(stop)) if stop is not None else float(row["stop"])
        new_partial = int(partial_taken) if partial_taken is not None else int(row["partial_taken"])
        c.execute("UPDATE positions SET stop=?, partial_taken=? WHERE id=?", (new_stop, new_partial, position_id))
        return True
