import unittest
from unittest.mock import patch
from app import config


class AggregateRiskRemoval2121Tests(unittest.TestCase):
    def test_config_no_longer_exposes_aggregate_risk_ceiling(self):
        self.assertFalse(hasattr(config, "MAX_AGGREGATE_RISK"))


if __name__ == "__main__":
    unittest.main()
