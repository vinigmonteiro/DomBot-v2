import unittest
from app.macro import _severity, _category, _item, _risk_policy

class MacroClassificationTests(unittest.TestCase):
    def test_high_risk_geopolitical_term(self):
        self.assertEqual(_severity("Missile attack escalates conflict"), "ALTO")

    def test_moderate_hawkish_term(self):
        self.assertEqual(_severity("Fed officials signal hawkish stance"), "MODERADO")

    def test_informational_headline(self):
        self.assertEqual(_severity("Federal Reserve publishes meeting schedule"), "BAIXO")

    def test_category_fed(self):
        self.assertEqual(_category("FOMC interest rate decision", "FED"), "POLÍTICA MONETÁRIA")

    def test_gdelt_filters_irrelevant_article(self):
        self.assertIsNone(_item("Bitcoin rises after ETF inflows", "https://example.com/a", "GDELT"))

    def test_geopolitical_item(self):
        item = _item("Military escalation raises regional tensions", "https://example.com/b", "GDELT")
        self.assertEqual(item["category"], "GEOPOLÍTICA")

    def test_macro_risk_never_increases_risk(self):
        self.assertEqual(_risk_policy(5, 0, 0)[0], 1.0)
        self.assertEqual(_risk_policy(5, 0, 1)[0], 0.75)
        self.assertEqual(_risk_policy(5, 1, 0)[0], 0.50)
        self.assertEqual(_risk_policy(0, 0, 0)[0], 0.0)

    def test_partial_source_coverage_reduces_risk(self):
        self.assertEqual(_risk_policy(4, 0, 0)[0], 0.75)

if __name__ == "__main__":
    unittest.main()
