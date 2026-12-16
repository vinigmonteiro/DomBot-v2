import unittest
from app.engine import _aggregate_stop_risk


class AggregateRisk290Tests(unittest.TestCase):
    def test_aggregate_stop_risk_includes_price_loss_and_remaining_fees(self):
        positions = [
            {"qty": 2.0, "entry_price": 100.0, "stop": 90.0, "entry_fee_remaining": 0.2},
            {"qty": 1.0, "entry_price": 50.0, "stop": 45.0, "entry_fee_remaining": 0.05},
        ]
        # (2*10 + 0.2 + 2*90*0.001) + (1*5 + .05 + 45*.001)
        self.assertAlmostEqual(_aggregate_stop_risk(positions), 25.475)


if __name__ == "__main__":
    unittest.main()
