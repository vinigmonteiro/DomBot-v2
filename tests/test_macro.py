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

    def test_gdelt_retries_once_before_failing(self):
        from unittest.mock import patch
        import app.macro as macro
        response = type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: {"articles": [{"title": "Missile attack reported", "url": "https://example.com/a", "seendate": "20261215T120000Z"}]}})()
        with patch.object(macro.requests, "get", side_effect=[TimeoutError("timeout"), response]) as get_call, \
             patch.object(macro.time, "sleep"):
            items = macro._gdelt_geopolitics()
        self.assertEqual(get_call.call_count, 2)
        self.assertEqual(len(items), 1)
        self.assertIn("2026", items[0]["published_at"] or "")

    def test_stale_gdelt_cache_keeps_macro_coverage_partial(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._cache)
        macro._cache.update(at=0.0, data=None)
        try:
            with patch.object(macro, "_read_rss", return_value=[]), \
                 patch.object(macro, "_bls_latest", return_value=[]), \
                 patch.object(macro, "_bea_schedule_items", return_value=[]), \
                 patch.object(macro, "_gdelt_geopolitics", return_value=[{"title": "cached", "url": "https://example.com", "source": "GDELT", "severity": "BAIXO", "category": "GEOPOLÍTICA", "stale": True}]):
                result = macro.collect(force=True)
            self.assertEqual(result["sources_ok"], 4)
            self.assertEqual(result["risk_multiplier"], 0.75)
            self.assertEqual(result["status"], "PARCIAL")
        finally:
            macro._cache.update(old_cache)

    def test_macro_risk_never_increases_risk(self):
        self.assertEqual(_risk_policy(5, 0, 0)[0], 1.0)
        self.assertEqual(_risk_policy(5, 0, 1)[0], 0.75)
        self.assertEqual(_risk_policy(5, 1, 0)[0], 0.50)
        self.assertEqual(_risk_policy(0, 0, 0)[0], 0.0)

    def test_partial_source_coverage_reduces_risk(self):
        self.assertEqual(_risk_policy(4, 0, 0)[0], 0.75)

if __name__ == "__main__":
    unittest.main()
