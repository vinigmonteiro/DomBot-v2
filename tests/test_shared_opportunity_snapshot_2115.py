import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import store


class SharedOpportunitySnapshot2115Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "paper.sqlite3"
        self.patch_db = patch.object(store, "DB", str(self.db_path))
        self.patch_db.start()
        store.init()

    def tearDown(self):
        self.patch_db.stop()
        self.tmp.cleanup()

    @staticmethod
    def result(asset, mode, score):
        return {
            "asset": asset,
            "strategy_mode": mode,
            "score": score,
            "strategy": "TENDÊNCIA",
            "regime": "ALTA",
            "score_gap": max(0, 75-score),
            "eligible": score >= 75,
            "pre_entry": False,
            "fast": {"vol_ratio": 1.3, "ema9": 11.0, "ema21": 10.0},
            "momentum": {"acceleration": 0.2, "histogram": 0.1},
            "scores": {"TENDÊNCIA": score, "ROMPIMENTO": 30, "REVERSÃO": 20},
            "score_parts": {"TENDÊNCIA": {"estrutura EMA": 25}},
            "blockers": [],
            "reasons": ["teste"],
        }

    def test_persists_full_payload_and_reads_exact_shared_batch(self):
        scan_ts = "2026-12-16T20:00:00+00:00"
        for asset in ("SOL", "HYPE", "BTC"):
            store.record_score_snapshot(self.result(asset, "SWING", 76), ts=scan_ts, update_lifecycle=False)
            store.record_score_snapshot(self.result(asset, "POSITION", 68), ts=scan_ts, update_lifecycle=False)

        snapshot = store.latest_opportunity_scan()
        self.assertEqual(snapshot["ts"], scan_ts)
        self.assertEqual(set(snapshot["results"]), {"SOL", "HYPE", "BTC"})
        self.assertEqual(snapshot["results"]["SOL"]["SWING"]["score"], 76)
        self.assertEqual(snapshot["results"]["SOL"]["POSITION"]["score"], 68)
        self.assertEqual(snapshot["results"]["SOL"]["SWING"]["score_parts"]["TENDÊNCIA"]["estrutura EMA"], 25)

    def test_latest_batch_does_not_mix_older_strategy_rows(self):
        old_ts = "2026-12-16T19:00:00+00:00"
        new_ts = "2026-12-16T20:00:00+00:00"
        store.record_score_snapshot(self.result("SOL", "SWING", 70), ts=old_ts, update_lifecycle=False)
        store.record_score_snapshot(self.result("SOL", "POSITION", 71), ts=old_ts, update_lifecycle=False)
        store.record_score_snapshot(self.result("SOL", "SWING", 72), ts=new_ts, update_lifecycle=False)

        snapshot = store.latest_opportunity_scan()
        self.assertEqual(snapshot["ts"], new_ts)
        self.assertEqual(set(snapshot["results"]["SOL"]), {"SWING"})
        # The caller can detect this partial batch and must not mix it with old rows.

    def test_additive_schema_migration_keeps_existing_wallet_and_snapshots(self):
        # Recreate the 2.11.4 score table without details_json, with the reset marker
        # already present so init() must migrate in place rather than reseed the wallet.
        with store.db() as con:
            con.execute("DROP TABLE score_snapshots")
            con.execute("""CREATE TABLE score_snapshots (
                id INTEGER PRIMARY KEY, ts TEXT NOT NULL, symbol TEXT NOT NULL,
                score INTEGER NOT NULL, strategy TEXT NOT NULL, regime TEXT NOT NULL,
                score_gap INTEGER NOT NULL, eligible INTEGER NOT NULL,
                pre_entry INTEGER NOT NULL DEFAULT 0, volume_ratio REAL,
                momentum_acceleration REAL, bullish_divergence INTEGER NOT NULL DEFAULT 0,
                trend_1h INTEGER NOT NULL DEFAULT 0, trend_4h INTEGER NOT NULL DEFAULT 0,
                strategy_mode TEXT NOT NULL DEFAULT 'SWING'
            )""")
            con.execute("INSERT INTO score_snapshots(ts,symbol,score,strategy,regime,score_gap,eligible,strategy_mode) VALUES('old','SOL',61,'TENDÊNCIA','ALTA',14,0,'SWING')")
        store.put("bal_USD", "321.45")
        store.init()
        with store.db() as con:
            columns = {row[1] for row in con.execute("PRAGMA table_info(score_snapshots)")}
            row = con.execute("SELECT score FROM score_snapshots WHERE ts='old' AND symbol='SOL'").fetchone()
        self.assertIn("details_json", columns)
        self.assertEqual(row["score"], 61)
        self.assertEqual(store.balances()["USD"], 321.45)
        self.assertEqual(store.get(store.PORTFOLIO_RESET_MARKER), "1")


if __name__ == "__main__":
    unittest.main()
