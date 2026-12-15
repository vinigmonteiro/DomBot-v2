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
        self.assertEqual(get_call.call_args_list[0].kwargs["timeout"], (5, 15))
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
                 patch.object(macro, "_bea_nipa_items", return_value=[]), \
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

    def test_bls_cpi_monthly_and_annual_changes_are_computed(self):
        from unittest.mock import patch
        import app.macro as macro
        series = []
        for sid, values in (
            ("CUSR0000SA0", [("2025", "M11", "300"), ("2026", "M10", "309"), ("2026", "M11", "312")]),
            ("CUSR0000SA0L1E", [("2025", "M11", "310"), ("2026", "M10", "319"), ("2026", "M11", "322")]),
        ):
            series.append({"seriesID": sid, "data": [{"year": y, "period": m, "value": v} for y, m, v in values]})
        payload = {"status": "REQUEST_SUCCEEDED", "Results": {"series": series}}
        response = type("Response", (), {"raise_for_status": lambda self: None, "json": lambda self: payload})()
        with patch.object(macro.requests, "post", return_value=response):
            items = macro._bls_latest()
        self.assertEqual(len(items), 2)
        self.assertIn("mensal +0.97%", items[0]["summary"])
        self.assertIn("anual +4.00%", items[0]["summary"])

    def test_bea_requires_api_key_instead_of_counting_calendar_as_data(self):
        from unittest.mock import patch
        import app.macro as macro
        with patch.object(macro, "BEA_API_KEY", ""):
            with self.assertRaisesRegex(RuntimeError, "BEA_API_KEY não configurada"):
                macro._bea_nipa_items()

    def test_bea_nipa_items_use_real_observations(self):
        from unittest.mock import patch
        import app.macro as macro
        pce = [
            {"LineNumber": "1", "LineDescription": "Personal consumption expenditures", "TimePeriod": "2025M11", "DataValue": "125.0"},
            {"LineNumber": "1", "LineDescription": "Personal consumption expenditures", "TimePeriod": "2026M10", "DataValue": "130.0"},
            {"LineNumber": "1", "LineDescription": "Personal consumption expenditures", "TimePeriod": "2026M11", "DataValue": "130.5"},
            {"LineNumber": "25", "LineDescription": "PCE excluding food and energy", "TimePeriod": "2025M11", "DataValue": "126.0"},
            {"LineNumber": "25", "LineDescription": "PCE excluding food and energy", "TimePeriod": "2026M10", "DataValue": "130.5"},
            {"LineNumber": "25", "LineDescription": "PCE excluding food and energy", "TimePeriod": "2026M11", "DataValue": "131.2"},
        ]
        gdp = [{"LineNumber": "1", "LineDescription": "Gross domestic product", "TimePeriod": "2026Q3", "DataValue": "2.8"}]
        with patch.object(macro, "BEA_API_KEY", "test-key"), \
             patch.object(macro, "_bea_api_request", side_effect=[pce, gdp]):
            items = macro._bea_nipa_items()
        self.assertEqual(len(items), 3)
        self.assertIn("Índice de preços PCE", items[0]["title"])
        self.assertIn("mensal +0.38%", items[0]["summary"])
        self.assertIn("anual +4.40%", items[0]["summary"])
        self.assertIn("Núcleo do PCE", items[1]["title"])
        self.assertIn("2.80%", items[2]["title"])
        self.assertTrue(all(item["event_type"] == "OBSERVATION" for item in items))

    def test_gdelt_read_timeout_is_explicitly_15_seconds(self):
        import app.macro as macro
        self.assertEqual(macro.GDELT_READ_TIMEOUT_SECONDS, 15)

    def test_bea_api_request_targets_official_dataset_and_table(self):
        from unittest.mock import patch
        import app.macro as macro
        payload = {"BEAAPI": {"Results": {"Data": [{"LineNumber": "1", "TimePeriod": "2026M11", "DataValue": "100"}]}}}
        response = type("Response", (), {"raise_for_status": lambda self: None, "json": lambda self: payload})()
        with patch.object(macro, "BEA_API_KEY", "x" * 36), patch.object(macro.requests, "get", return_value=response) as get_call:
            rows = macro._bea_api_request("NIUnderlyingDetail", "U20304", "M", (2025, 2026))
        self.assertEqual(rows[0]["DataValue"], "100")
        params = get_call.call_args.kwargs["params"]
        self.assertEqual(params["datasetname"], "NIUnderlyingDetail")
        self.assertEqual(params["TableName"], "U20304")
        self.assertEqual(params["Frequency"], "M")

if __name__ == "__main__":
    unittest.main()
