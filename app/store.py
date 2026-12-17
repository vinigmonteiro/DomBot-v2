import sqlite3
import json
import math
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone
from .config import DB, MAX_POS

INITIAL = {"SOL": 0.0, "HYPE": 19.08, "BTC": 0.0, "USD": 500.0}
INITIAL_HYPE_AVG_COST = 37.89
INITIAL_HYPE_COST_TOTAL = INITIAL["HYPE"] * INITIAL_HYPE_AVG_COST
PORTFOLIO_RESET_MARKER = "portfolio_reset_2110_applied"
FEE = 0.001  # 0.10% por execução


@contextmanager
def db():
    """Yield a SQLite connection and always commit/rollback and close it."""
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=30000")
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
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        c.execute("""CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY, ts TEXT, symbol TEXT, side TEXT,
            qty REAL, price REAL, fee REAL, stop REAL, target REAL,
            rationale TEXT, status TEXT
        )""")
        trade_columns = {row[1] for row in c.execute("PRAGMA table_info(trades)").fetchall()}
        if "position_id" not in trade_columns:
            c.execute("ALTER TABLE trades ADD COLUMN position_id INTEGER")
        if "cost_basis_usd" not in trade_columns:
            c.execute("ALTER TABLE trades ADD COLUMN cost_basis_usd REAL NOT NULL DEFAULT 0")
        if "realized_pnl" not in trade_columns:
            c.execute("ALTER TABLE trades ADD COLUMN realized_pnl REAL NOT NULL DEFAULT 0")
        c.execute("""CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, qty REAL NOT NULL,
            entry_price REAL NOT NULL, stop REAL NOT NULL, target REAL NOT NULL,
            entry_fee_remaining REAL NOT NULL DEFAULT 0,
            rationale TEXT NOT NULL, opened_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'OPEN',
            realized_pnl REAL NOT NULL DEFAULT 0,
            partial_taken INTEGER NOT NULL DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS score_snapshots (
            id INTEGER PRIMARY KEY, ts TEXT NOT NULL, symbol TEXT NOT NULL,
            score INTEGER NOT NULL, strategy TEXT NOT NULL, regime TEXT NOT NULL,
            score_gap INTEGER NOT NULL, eligible INTEGER NOT NULL,
            pre_entry INTEGER NOT NULL DEFAULT 0, volume_ratio REAL,
            momentum_acceleration REAL, bullish_divergence INTEGER NOT NULL DEFAULT 0,
            trend_1h INTEGER NOT NULL DEFAULT 0, trend_4h INTEGER NOT NULL DEFAULT 0
        )""")
        score_columns = {row[1] for row in c.execute("PRAGMA table_info(score_snapshots)").fetchall()}
        if "strategy_mode" not in score_columns:
            c.execute("ALTER TABLE score_snapshots ADD COLUMN strategy_mode TEXT NOT NULL DEFAULT 'SWING'")
        if "details_json" not in score_columns:
            c.execute("ALTER TABLE score_snapshots ADD COLUMN details_json TEXT NOT NULL DEFAULT ''")
        # A partir da 2.8.2 cada horizonte tem sua própria observação por candle.
        c.execute("DROP INDEX IF EXISTS uq_score_snapshots_symbol_ts")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_score_snapshots_symbol_ts_mode ON score_snapshots(symbol, ts, strategy_mode)")
        c.execute("""CREATE TABLE IF NOT EXISTS opportunity_state (
            symbol TEXT PRIMARY KEY, status TEXT NOT NULL, since_ts TEXT NOT NULL,
            last_ts TEXT NOT NULL, score INTEGER NOT NULL, strategy TEXT NOT NULL,
            regime TEXT NOT NULL, details TEXT NOT NULL DEFAULT ''
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS opportunity_events (
            id INTEGER PRIMARY KEY, ts TEXT NOT NULL, candle_time TEXT NOT NULL,
            symbol TEXT NOT NULL, status TEXT NOT NULL, score INTEGER NOT NULL,
            strategy TEXT NOT NULL, regime TEXT NOT NULL, details TEXT NOT NULL DEFAULT ''
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS ix_opportunity_events_symbol_ts ON opportunity_events(symbol, ts DESC)")
        c.execute("""CREATE TABLE IF NOT EXISTS macro_events (
            id INTEGER PRIMARY KEY, source TEXT NOT NULL, category TEXT NOT NULL,
            severity TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL,
            published_at TEXT NOT NULL, first_seen_at TEXT NOT NULL, summary TEXT NOT NULL DEFAULT ''
        )""")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_macro_events_url ON macro_events(url) WHERE url <> ''")
        c.execute("CREATE INDEX IF NOT EXISTS ix_macro_events_seen ON macro_events(first_seen_at DESC)")
        position_columns = {row[1] for row in c.execute("PRAGMA table_info(positions)").fetchall()}
        if "realized_pnl" not in position_columns:
            c.execute("ALTER TABLE positions ADD COLUMN realized_pnl REAL NOT NULL DEFAULT 0")
        if "partial_taken" not in position_columns:
            c.execute("ALTER TABLE positions ADD COLUMN partial_taken INTEGER NOT NULL DEFAULT 0")
        if "strategy_mode" not in position_columns:
            c.execute("ALTER TABLE positions ADD COLUMN strategy_mode TEXT NOT NULL DEFAULT 'SWING'")
        if "timeframe" not in position_columns:
            c.execute("ALTER TABLE positions ADD COLUMN timeframe TEXT NOT NULL DEFAULT '4h'")
        if "last_managed_candle_at" not in position_columns:
            c.execute("ALTER TABLE positions ADD COLUMN last_managed_candle_at TEXT NOT NULL DEFAULT ''")
    # One-time, explicitly versioned PAPER portfolio reset for release 2.11.0.
    # This intentionally discards prior portfolio balances and trading history,
    # but never drops/recreates the SQLite database or its schema. The marker makes
    # subsequent restarts idempotent and prevents repeated resets.
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        marker = c.execute("SELECT v FROM state WHERE k=?", (PORTFOLIO_RESET_MARKER,)).fetchone()
        if not marker:
            chat_row = c.execute("SELECT v FROM state WHERE k='chat_id'").fetchone()
            preserved_chat_id = chat_row["v"] if chat_row else None
            c.execute("DELETE FROM trades")
            c.execute("DELETE FROM positions")
            c.execute("DELETE FROM score_snapshots")
            c.execute("DELETE FROM opportunity_state")
            c.execute("DELETE FROM opportunity_events")
            # Clear stale wallet/runtime state and seed the new test portfolio.
            # Macro event history is retained because it is not wallet/trade history.
            c.execute("DELETE FROM state")
            seed = {
                "bal_USD": INITIAL["USD"],
                "bal_SOL": INITIAL["SOL"],
                "bal_HYPE": INITIAL["HYPE"],
                "bal_BTC": INITIAL["BTC"],
                "wallet_cost_qty_HYPE": INITIAL["HYPE"],
                "wallet_cost_total_HYPE": INITIAL_HYPE_COST_TOTAL,
                "seeded": "1",
                "paused": "0",
                PORTFOLIO_RESET_MARKER: "1",
                "portfolio_reset_at": datetime.now(timezone.utc).isoformat(),
            }
            if preserved_chat_id is not None:
                seed["chat_id"] = preserved_chat_id
            c.executemany("INSERT INTO state(k,v) VALUES(?,?)", [(k, str(v)) for k, v in seed.items()])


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


def open_position(symbol, qty, price, stop, target, rationale, strategy_mode="SWING", timeframe="4h", equity_value=None, risk_per_unit=None, decision_candle_at=None):
    """Open a bot-owned PAPER position; initial wallet holdings are untouched."""
    symbol = symbol.upper()
    if symbol not in ("SOL", "HYPE", "BTC") or qty <= 0 or price <= 0:
        return False
    notional = qty * price
    fee = notional * FEE
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        # Serialize entry validation and ledger mutation. The engine's sizing check is
        # repeated here so concurrent/manual cycles cannot overrun portfolio limits.
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT v FROM state WHERE k='bal_USD'").fetchone()
        cash = float(row["v"]) if row else INITIAL["USD"]
        if notional + fee > cash:
            return False
        active = c.execute("SELECT COUNT(*) AS n FROM positions WHERE status='OPEN' AND qty>0").fetchone()["n"]
        if int(active) >= MAX_POS:
            return False
        if equity_value is not None and risk_per_unit is not None:
            equity_value = float(equity_value)
            proposed_risk = float(qty) * float(risk_per_unit)
            if equity_value <= 0 or proposed_risk <= 0:
                return False
        c.execute("UPDATE state SET v=? WHERE k='bal_USD'", (str(cash - notional - fee),))
        c.execute(
            "INSERT INTO state(k,v) VALUES(?,?) "
            "ON CONFLICT(k) DO UPDATE SET v=CAST(state.v AS REAL)+CAST(excluded.v AS REAL)",
            ("bal_" + symbol, str(qty)),
        )
        cur = c.execute(
            "INSERT INTO positions(symbol,qty,entry_price,stop,target,entry_fee_remaining,rationale,opened_at,status,strategy_mode,timeframe,last_managed_candle_at) "
            "VALUES(?,?,?,?,?,?,?,?, 'OPEN',?,?,?)",
            (symbol, qty, price, stop, target, fee, rationale, now, strategy_mode, timeframe, str(decision_candle_at or "")),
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
    if not math.isfinite(float(qty)) or not math.isfinite(float(price)) or qty <= 0 or price <= 0:
        return False
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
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
        claimed = c.execute(
            "UPDATE positions SET qty=?,entry_fee_remaining=?,status=?,realized_pnl=realized_pnl+? "
            "WHERE id=? AND status='OPEN' AND ABS(qty-?)<1e-9",
            (0.0 if new_status == "CLOSED" else remaining, new_fee_remaining, new_status,
             realized_delta, position_id, float(pos["qty"])),
        )
        if claimed.rowcount != 1:
            raise RuntimeError(f"Posição {position_id} mudou durante o fechamento; transação cancelada.")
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


def sell_wallet_inventory(symbol, qty, price, rationale):
    """Sell unreserved PAPER wallet inventory; never consumes quantity reserved by open positions."""
    symbol = str(symbol).upper()
    if (symbol not in ("SOL", "HYPE", "BTC") or not math.isfinite(float(qty))
            or not math.isfinite(float(price)) or qty <= 0 or price <= 0):
        return False
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        bal = c.execute("SELECT v FROM state WHERE k=?", ("bal_" + symbol,)).fetchone()
        cash = c.execute("SELECT v FROM state WHERE k='bal_USD'").fetchone()
        reserved = c.execute("SELECT COALESCE(SUM(qty),0) AS q FROM positions WHERE symbol=? AND status='OPEN'", (symbol,)).fetchone()["q"]
        total_balance = float(bal["v"]) if bal else 0.0
        available = max(0.0, total_balance - float(reserved or 0.0))
        qty = float(qty)
        if qty <= 1e-10 or qty > available + 1e-10:
            return False
        fee = qty * price * FEE
        gross = qty * price
        cost_basis = 0.0
        realized_pnl = gross - fee
        if symbol == "HYPE":
            basis_qty_row = c.execute("SELECT v FROM state WHERE k='wallet_cost_qty_HYPE'").fetchone()
            basis_total_row = c.execute("SELECT v FROM state WHERE k='wallet_cost_total_HYPE'").fetchone()
            basis_qty = float(basis_qty_row["v"]) if basis_qty_row else 0.0
            basis_total = float(basis_total_row["v"]) if basis_total_row else 0.0
            if basis_qty > 1e-10:
                avg_cost = basis_total / basis_qty
                basis_qty_sold = min(qty, basis_qty)
                cost_basis = basis_qty_sold * avg_cost
                new_basis_qty = max(0.0, basis_qty - basis_qty_sold)
                new_basis_total = max(0.0, basis_total - cost_basis)
                c.execute("INSERT INTO state(k,v) VALUES('wallet_cost_qty_HYPE',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(new_basis_qty),))
                c.execute("INSERT INTO state(k,v) VALUES('wallet_cost_total_HYPE',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(new_basis_total),))
            realized_pnl = gross - fee - cost_basis
        c.execute("UPDATE state SET v=? WHERE k=?", (str(total_balance - qty), "bal_" + symbol))
        current_cash = float(cash["v"]) if cash else 0.0
        c.execute("UPDATE state SET v=? WHERE k='bal_USD'", (str(current_cash + gross - fee),))
        c.execute("INSERT INTO trades(ts,symbol,side,qty,price,fee,stop,target,rationale,status,position_id,cost_basis_usd,realized_pnl) VALUES(?,?,?,?,?,?,0,0,?,'WALLET_SELL',NULL,?,?)",
                  (now, symbol, "SELL", qty, price, fee, rationale, cost_basis, realized_pnl))
        return True

def history(n=15):
    with db() as c:
        return c.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (n,)).fetchall()


def trade_count():
    with db() as c:
        return int(c.execute("SELECT COUNT(*) AS n FROM trades").fetchone()["n"])


def wallet_liquidation_summary(since=None):
    """Return net proceeds and fees from initial-wallet liquidations; never trading P&L."""
    with db() as c:
        sql = "SELECT COALESCE(SUM(qty*price-fee),0) AS proceeds, COALESCE(SUM(fee),0) AS fees FROM trades WHERE status='WALLET_SELL'"
        params = ()
        if since:
            sql += " AND ts>=?"
            params = (since,)
        row = c.execute(sql, params).fetchone()
    return float(row["proceeds"] or 0.0), float(row["fees"] or 0.0)


def wallet_realized_pnl_summary(since=None):
    """Realized P&L for initial-wallet sales, using the recorded average cost basis."""
    with db() as c:
        sql = "SELECT COALESCE(SUM(realized_pnl),0) AS pnl, COALESCE(SUM(cost_basis_usd),0) AS basis FROM trades WHERE status='WALLET_SELL'"
        params = ()
        if since:
            sql += " AND ts>=?"
            params = (since,)
        row = c.execute(sql, params).fetchone()
    return float(row["pnl"] or 0.0), float(row["basis"] or 0.0)


def performance(prices):
    """Return PAPER trading P&L from bot-managed positions only; wallet liquidations are excluded."""
    with db() as c:
        reset_at = c.execute("SELECT v FROM state WHERE k='portfolio_reset_at'").fetchone()
        if reset_at:
            cutoff = reset_at["v"]
            position_realized = float(c.execute(
                "SELECT COALESCE(SUM(realized_pnl),0) AS v FROM positions WHERE opened_at>=?", (cutoff,)
            ).fetchone()["v"])
        else:
            position_realized = float(c.execute(
                "SELECT COALESCE(SUM(realized_pnl),0) AS v FROM positions"
            ).fetchone()["v"])
        rows = c.execute("SELECT * FROM positions WHERE status='OPEN'").fetchall()
    unrealized = 0.0
    for pos in rows:
        qty = float(pos["qty"])
        price = float(prices[pos["symbol"]])
        unrealized += (price - float(pos["entry_price"])) * qty
        unrealized -= float(pos["entry_fee_remaining"]) + qty * price * FEE
    return position_realized, unrealized

def strategy_performance(prices):
    """Return trading P&L by horizon; initial-wallet liquidations are excluded."""
    result = {"DAY": {"realized": 0.0, "unrealized": 0.0},
              "SWING": {"realized": 0.0, "unrealized": 0.0},
              "POSITION": {"realized": 0.0, "unrealized": 0.0},
              "WALLET": {"realized": 0.0, "unrealized": 0.0}}
    with db() as c:
        reset_at = c.execute("SELECT v FROM state WHERE k='portfolio_reset_at'").fetchone()
        cutoff = reset_at["v"] if reset_at else ""
        rows = c.execute("SELECT strategy_mode, realized_pnl FROM positions WHERE status<>'ARCHIVED' AND opened_at>=?", (cutoff,)).fetchall() if cutoff else c.execute("SELECT strategy_mode, realized_pnl FROM positions WHERE status<>'ARCHIVED'").fetchall()
        open_rows = c.execute("SELECT * FROM positions WHERE status='OPEN'").fetchall()
    for row in rows:
        mode = str(row["strategy_mode"] or "SWING").upper()
        if mode in result:
            result[mode]["realized"] += float(row["realized_pnl"] or 0.0)
    result["WALLET"]["realized"] = 0.0
    for pos in open_rows:
        mode = str(pos["strategy_mode"] or "SWING").upper()
        if mode not in result:
            mode = "SWING"
        qty = float(pos["qty"])
        mark = float(prices[pos["symbol"]])
        result[mode]["unrealized"] += (mark - float(pos["entry_price"])) * qty
        result[mode]["unrealized"] -= float(pos["entry_fee_remaining"]) + qty * mark * FEE
    return result


def update_position_management(position_id, stop=None, partial_taken=None, last_managed_candle_at=None):
    """Persist monotonic stop/partial/checkpoint updates under a write lock."""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT stop, partial_taken, last_managed_candle_at FROM positions WHERE id=? AND status='OPEN'", (position_id,)).fetchone()
        if not row:
            return False
        new_stop = max(float(row["stop"]), float(stop)) if stop is not None else float(row["stop"])
        new_partial = max(int(row["partial_taken"]), int(partial_taken)) if partial_taken is not None else int(row["partial_taken"])
        old_checkpoint = str(row["last_managed_candle_at"] or "")
        requested_checkpoint = str(last_managed_candle_at or "")
        # Candle timestamps are stored as normalized ISO-8601 UTC strings; lexical
        # ordering therefore prevents an older concurrent monitor from rewinding it.
        checkpoint = max(old_checkpoint, requested_checkpoint)
        updated = c.execute(
            "UPDATE positions SET stop=?, partial_taken=?, last_managed_candle_at=? "
            "WHERE id=? AND status='OPEN'",
            (new_stop, new_partial, checkpoint, position_id),
        )
        return updated.rowcount == 1


def record_score_snapshot(result, ts=None, update_lifecycle=True):
    """Persist one independent decision snapshot per asset, candle and strategy."""
    ts = ts or result.get("candle_time") or datetime.now(timezone.utc).isoformat()
    fast = result.get("fast", {})
    momentum = result.get("momentum", {})
    with db() as c:
        snapshot_cursor = c.execute(
            """INSERT INTO score_snapshots(
                ts,symbol,score,strategy,regime,score_gap,eligible,pre_entry,
                volume_ratio,momentum_acceleration,bullish_divergence,trend_1h,trend_4h,strategy_mode,details_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT DO NOTHING""",
            (ts, result["asset"], int(result["score"]), result["strategy"],
             result["regime"], int(result.get("score_gap", 0)), int(bool(result.get("eligible"))),
             int(bool(result.get("pre_entry"))), float(fast.get("vol_ratio", 0)),
             float(momentum.get("acceleration", 0)), int(bool(result.get("bullish_divergence"))),
             int(bool(result.get("trend_1h"))), int(bool(result.get("trend_4h"))),
             str(result.get("strategy_mode", "SWING")).upper(),
             json.dumps(result, ensure_ascii=False, separators=(",", ":"),
                        default=lambda value: value.item() if hasattr(value, "item") else str(value))),
        )
        # Both strategy horizons are persisted independently. Only the selected
        # candidate updates the single per-symbol opportunity lifecycle.
        if snapshot_cursor.rowcount == 0 or not update_lifecycle:
            return
        symbol = str(result["asset"]).upper()
        score = int(result["score"])
        if score >= 75 and bool(result.get("eligible")):
            status = "ELEGÍVEL"
        elif score >= 75:
            status = "BLOQUEADA"
        elif bool(result.get("pre_entry")):
            status = "PRÉ-ENTRADA"
        else:
            status = "OBSERVAÇÃO"
        details = "; ".join(result.get("blockers", []) or result.get("reasons", []))[:1200]
        current = c.execute("SELECT * FROM opportunity_state WHERE symbol=?", (symbol,)).fetchone()
        changed = current is None or current["status"] != status
        since_ts = ts if changed else current["since_ts"]
        if changed:
            c.execute("""INSERT INTO opportunity_events(
                ts,candle_time,symbol,status,score,strategy,regime,details
            ) VALUES(?,?,?,?,?,?,?,?)""",
            (datetime.now(timezone.utc).isoformat(), ts, symbol, status, score,
             result["strategy"], result["regime"], details))
        c.execute("""INSERT INTO opportunity_state(
            symbol,status,since_ts,last_ts,score,strategy,regime,details
        ) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET
            status=excluded.status,since_ts=excluded.since_ts,last_ts=excluded.last_ts,
            score=excluded.score,strategy=excluded.strategy,regime=excluded.regime,details=excluded.details""",
            (symbol, status, since_ts, ts, score, result["strategy"], result["regime"], details))


def latest_opportunity_scan():
    """Return the newest complete persisted monitor batch, including full diagnostics."""
    with db() as c:
        latest = c.execute("SELECT MAX(ts) AS ts FROM score_snapshots WHERE details_json <> ''").fetchone()
        scan_ts = latest["ts"] if latest else None
        if not scan_ts:
            return {"ts": None, "results": {}}
        rows = c.execute(
            "SELECT symbol,strategy_mode,details_json FROM score_snapshots WHERE ts=? AND details_json <> '' ORDER BY symbol,strategy_mode",
            (scan_ts,),
        ).fetchall()
    results = {}
    for row in rows:
        try:
            details = json.loads(row["details_json"])
            details["strategy_mode"] = str(row["strategy_mode"]).upper()
            results.setdefault(str(row["symbol"]).upper(), {})[details["strategy_mode"]] = details
        except (TypeError, ValueError, KeyError):
            continue
    return {"ts": scan_ts, "results": results}


def score_history(symbol=None, limit=30):
    with db() as c:
        if symbol:
            return c.execute(
                "SELECT * FROM score_snapshots WHERE symbol=? ORDER BY ts DESC LIMIT ?",
                (symbol.upper(), int(limit)),
            ).fetchall()
        return c.execute(
            "SELECT * FROM score_snapshots ORDER BY ts DESC LIMIT ?", (int(limit),)
        ).fetchall()


def score_statistics():
    with db() as c:
        rows = c.execute(
            """SELECT symbol, COUNT(*) AS samples, MAX(score) AS peak,
                      SUM(CASE WHEN score>=60 THEN 1 ELSE 0 END) AS near_entry,
                      SUM(CASE WHEN score>=75 THEN 1 ELSE 0 END) AS threshold_hits,
                      SUM(CASE WHEN eligible=1 THEN 1 ELSE 0 END) AS eligible_samples
               FROM score_snapshots GROUP BY symbol"""
        ).fetchall()
    result = {row["symbol"]: dict(row) for row in rows}
    with db() as c:
        mode_rows = c.execute(
            """SELECT symbol, strategy_mode, COUNT(*) AS samples, MAX(score) AS peak,
                      SUM(CASE WHEN score>=60 THEN 1 ELSE 0 END) AS near_entry,
                      SUM(CASE WHEN score>=75 THEN 1 ELSE 0 END) AS threshold_hits,
                      SUM(CASE WHEN eligible=1 THEN 1 ELSE 0 END) AS eligible_samples
               FROM score_snapshots GROUP BY symbol, strategy_mode"""
        ).fetchall()
    for row in mode_rows:
        result.setdefault(row["symbol"], {"samples": 0, "peak": 0, "near_entry": 0, "threshold_hits": 0, "eligible_samples": 0})
        result[row["symbol"]].setdefault("by_mode", {})[str(row["strategy_mode"]).upper()] = {
            key: row[key] for key in ("samples", "peak", "near_entry", "threshold_hits", "eligible_samples")
        }
    return result


def opportunity_status(symbol=None):
    with db() as c:
        if symbol:
            row = c.execute("SELECT * FROM opportunity_state WHERE symbol=?", (symbol.upper(),)).fetchone()
            return dict(row) if row else None
        return {row["symbol"]: dict(row) for row in c.execute("SELECT * FROM opportunity_state ORDER BY symbol").fetchall()}


def opportunity_events(symbol, limit=8):
    with db() as c:
        return c.execute("SELECT * FROM opportunity_events WHERE symbol=? ORDER BY id DESC LIMIT ?",
                         (symbol.upper(), int(limit))).fetchall()


def _prune_irrelevant_macro_events(conn):
    """Remove legacy history rows that fail the current market-relevance policy."""
    from .macro import is_market_relevant
    rows = conn.execute("SELECT id,source,category,severity,title,url,published_at,summary FROM macro_events").fetchall()
    stale_ids = []
    for row in rows:
        item = {key: row[key] for key in row.keys()}
        if not is_market_relevant(item):
            stale_ids.append((int(row["id"]),))
    if stale_ids:
        conn.executemany("DELETE FROM macro_events WHERE id=?", stale_ids)
    return len(stale_ids)


def record_macro_events(items):
    """Persist only market-relevant events and prune irrelevant legacy headlines."""
    from .macro import is_market_relevant
    now = datetime.now(timezone.utc).isoformat()
    added = 0
    with db() as c:
        _prune_irrelevant_macro_events(c)
        for item in items or []:
            if not is_market_relevant(item):
                continue
            url = str(item.get("url") or "")
            if not url:
                continue
            cur = c.execute(
                "INSERT OR IGNORE INTO macro_events(source,category,severity,title,url,published_at,first_seen_at,summary) VALUES(?,?,?,?,?,?,?,?)",
                (str(item.get("source", "")), str(item.get("category", "")),
                 str(item.get("severity", "")), str(item.get("title", ""))[:400], url,
                 str(item.get("published_at", now) or now), now, str(item.get("summary", ""))[:800]))
            added += max(0, cur.rowcount)
    return added


def recent_macro_events(limit=20):
    with db() as c:
        _prune_irrelevant_macro_events(c)
        return c.execute("SELECT * FROM macro_events ORDER BY first_seen_at DESC LIMIT ?", (int(limit),)).fetchall()
