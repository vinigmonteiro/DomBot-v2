import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app import store


class LedgerAtomicity21211Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "ledger.sqlite3")
        self.db_patch = patch.object(store, "DB", self.db_path)
        self.db_patch.start()
        store.init()

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def _race(self, fn_a, fn_b):
        barrier = threading.Barrier(2)
        results = []
        def run(fn):
            barrier.wait()
            results.append(fn())
        a = threading.Thread(target=run, args=(fn_a,))
        b = threading.Thread(target=run, args=(fn_b,))
        a.start(); b.start(); a.join(10); b.join(10)
        self.assertFalse(a.is_alive())
        self.assertFalse(b.is_alive())
        return results

    def test_two_concurrent_closures_cannot_close_same_position_twice(self):
        position_id = store.open_position("SOL", 1.0, 100.0, 90.0, 120.0, "atomic test")
        self.assertTrue(position_id)
        results = self._race(
            lambda: store.close_position(position_id, 1.0, 110.0, "close A"),
            lambda: store.close_position(position_id, 1.0, 110.0, "close B"),
        )
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len(store.open_positions()), 0)
        sells = [row for row in store.history(10) if row["side"] == "SELL"]
        self.assertEqual(len(sells), 1)


    def test_concurrent_stop_updates_never_widen_the_stop(self):
        position_id = store.open_position("SOL", 1.0, 100.0, 90.0, 120.0, "stop monotonicity")
        self.assertTrue(position_id)
        results = self._race(
            lambda: store.update_position_management(position_id, stop=95.0),
            lambda: store.update_position_management(position_id, stop=92.0),
        )
        self.assertEqual(results, [True, True])
        position = store.open_positions()[0]
        self.assertEqual(float(position["stop"]), 95.0)


    def test_position_management_checkpoint_and_partial_flag_are_monotonic(self):
        position_id = store.open_position("SOL", 1.0, 100.0, 90.0, 120.0, "checkpoint monotonicity")
        self.assertTrue(position_id)
        self.assertTrue(store.update_position_management(
            position_id, stop=95.0, partial_taken=1,
            last_managed_candle_at="2026-12-17T12:15:00+00:00"))
        self.assertTrue(store.update_position_management(
            position_id, stop=92.0, partial_taken=0,
            last_managed_candle_at="2026-12-17T12:00:00+00:00"))
        position = store.open_positions()[0]
        self.assertEqual(float(position["stop"]), 95.0)
        self.assertEqual(int(position["partial_taken"]), 1)
        self.assertEqual(position["last_managed_candle_at"], "2026-12-17T12:15:00+00:00")

    def test_concurrent_wallet_sales_cannot_oversell_inventory(self):
        results = self._race(
            lambda: store.sell_wallet_inventory("HYPE", 12.0, 50.0, "sale A"),
            lambda: store.sell_wallet_inventory("HYPE", 12.0, 50.0, "sale B"),
        )
        self.assertEqual(sorted(results), [False, True])
        self.assertAlmostEqual(store.balances()["HYPE"], 7.08, places=8)


if __name__ == "__main__":
    unittest.main()
