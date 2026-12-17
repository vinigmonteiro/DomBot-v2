import unittest
from datetime import datetime, timezone
from app.macro import _severity, _category, _item, _risk_policy

class MacroClassificationTests(unittest.TestCase):
    def setUp(self):
        # Each test starts with an isolated GDELT breaker/cache state.
        import app.macro as macro
        macro._gdelt_circuit.update(until=0.0, reason=None)
        macro._gdelt_cache.update(at=0.0, items=[])
        macro._gdelt_state_loaded = True

    def test_high_risk_geopolitical_term(self):
        self.assertEqual(_severity("Missile attack escalates conflict"), "ALTO")

    def test_moderate_hawkish_term(self):
        self.assertEqual(_severity("Fed officials signal hawkish stance"), "MODERADO")

    def test_informational_headline(self):
        self.assertEqual(_severity("Federal Reserve publishes meeting schedule"), "BAIXO")

    def test_category_fed(self):
        self.assertEqual(_category("FOMC interest rate decision", "FED"), "POLÍTICA MONETÁRIA")

    def test_gdelt_filters_irrelevant_article(self):
        self.assertIsNone(_item("New Zealand mayor to undergo conflict resolution training after threat to kill journalist", "https://example.com/a", "GDELT"))

    def test_geopolitical_item_requires_financial_transmission_channel(self):
        self.assertIsNone(_item("Military escalation raises regional tensions", "https://example.com/b", "GDELT"))
        item = _item("Military escalation threatens oil shipping through the Strait of Hormuz", "https://example.com/c", "GDELT")
        self.assertEqual(item["category"], "GEOPOLÍTICA / COMÉRCIO / ENERGIA")

    def test_market_relevance_keeps_financial_crypto_events(self):
        from app.macro import is_market_relevant
        self.assertTrue(is_market_relevant("SEC approves spot Bitcoin ETF", "GDELT"))
        self.assertTrue(is_market_relevant("Central bank unexpectedly raises interest rates", "GDELT"))
        self.assertTrue(is_market_relevant("Military escalation threatens oil shipping through Strait of Hormuz", "GDELT"))

    def test_market_relevance_discards_local_crime_and_unrelated_politics(self):
        from app.macro import is_market_relevant
        self.assertFalse(is_market_relevant("Mayor undergoes conflict resolution training after threat to journalist", "BBC World RSS (fallback)"))
        self.assertFalse(is_market_relevant("Health facilities sanctioned over unauthorized insurance charges", "GDELT"))
        self.assertFalse(is_market_relevant("Conscientious objector discharged after refusing military service", "GDELT"))

    def test_official_macro_releases_remain_relevant(self):
        from app.macro import is_market_relevant
        self.assertTrue(is_market_relevant("Federal Reserve issues FOMC statement", "FED"))
        self.assertTrue(is_market_relevant("Consumer Price Index Summary", "BLS"))
        self.assertTrue(is_market_relevant({"source": "BEA", "category": "PCE / PIB — DADO OFICIAL", "title": "PCE price index", "summary": "Official observation"}))

    def test_gdelt_retries_once_before_failing(self):
        from unittest.mock import patch
        import app.macro as macro
        response = type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: {"articles": [{"title": "Missile strike threatens oil shipping through Strait of Hormuz", "url": "https://example.com/a", "seendate": "20261215T120000Z"}]}})()
        with patch.object(macro, "_gdelt_request", side_effect=[TimeoutError("timeout"), response]) as get_call, \
             patch.object(macro.time, "sleep"):
            items = macro._gdelt_geopolitics()
        self.assertEqual(get_call.call_count, 2)
        self.assertEqual(get_call.call_args_list[0].args[1], (15, 20))
        self.assertEqual(macro._gdelt_diagnostics["attempts"], 2)
        self.assertEqual(len(items), 1)
        self.assertIn("2026", items[0]["published_at"] or "")


    def test_gdelt_uses_isolated_request_helper_with_exact_timeout(self):
        from unittest.mock import patch
        import app.macro as macro
        response = type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: {"articles": []}})()
        with patch.object(macro, "_gdelt_request", return_value=response) as request, \
             patch.object(macro.time, "sleep"):
            self.assertEqual(macro._gdelt_geopolitics(), [])
        request.assert_called_once()
        self.assertEqual(request.call_args.args[1], (15, 20))
        self.assertEqual(macro._gdelt_diagnostics["attempts"], 1)

    def test_gdelt_429_opens_breaker_without_retry_or_probe(self):
        from unittest.mock import patch
        import requests
        import app.macro as macro
        response = requests.Response()
        response.status_code = 429
        error = requests.HTTPError("429 rate limited", response=response)
        with patch.object(macro, "_gdelt_request", side_effect=error) as request, \
             patch.object(macro, "_gdelt_connectivity_probe") as probe:
            with self.assertRaises(requests.HTTPError):
                macro._gdelt_geopolitics()
        request.assert_called_once()
        probe.assert_not_called()
        self.assertEqual(macro._gdelt_diagnostics["circuit_breaker"], "OPEN")
        self.assertEqual(macro._gdelt_diagnostics["http_status"], 429)

    def test_gdelt_request_session_passes_timeout_tuple_to_requests(self):
        from unittest.mock import patch, MagicMock
        import app.macro as macro
        fake_response = object()
        with patch.object(macro.requests.Session, "get", return_value=fake_response) as session_get:
            result = macro._gdelt_request({"q": "x"}, (5, 20), 1)
        self.assertIs(result, fake_response)
        self.assertEqual(session_get.call_args.kwargs["timeout"], (5, 20))

    def test_gdelt_transport_adapter_receives_configured_timeout(self):
        from unittest.mock import patch
        from requests.adapters import HTTPAdapter
        import requests
        import app.macro as macro
        fake_response = requests.Response()
        fake_response.status_code = 200
        fake_response._content = b"{}"
        with patch.object(HTTPAdapter, "send", return_value=fake_response) as send:
            result = macro._gdelt_request({"query": "test"}, (5, 20), 1)
        self.assertIs(result, fake_response)
        effective = send.call_args.kwargs["timeout"]
        self.assertEqual(effective.connect_timeout, 5)
        self.assertEqual(effective.read_timeout, 20)
        self.assertEqual(effective.total, None)

    def test_gdelt_exception_redacts_query_string(self):
        import app.macro as macro
        safe = macro._safe_gdelt_exception(RuntimeError("failed https://api.gdeltproject.org/api/v2/doc/doc?query=secret&format=json"))
        self.assertNotIn("query=secret", safe)
        self.assertIn("[query redacted]", safe)

    def test_gdelt_failure_records_actual_attempt_and_transport_exception(self):
        from unittest.mock import patch
        import app.macro as macro
        with patch.object(macro, "_gdelt_request", side_effect=TimeoutError("read timeout=5")), \
             patch.object(macro, "_gdelt_connectivity_probe", return_value={"overall": "ERROR"}), \
             patch.object(macro.time, "sleep"), \
             patch.object(macro, "_gdelt_cache", {"at": 0.0, "items": []}):
            with self.assertRaisesRegex(TimeoutError, "read timeout=5"):
                macro._gdelt_geopolitics()
        self.assertEqual(macro._gdelt_diagnostics["attempts"], 2)
        self.assertEqual(macro._gdelt_diagnostics["timeout_seconds"], {"connect": 15, "read": 20})
        self.assertEqual(macro._gdelt_diagnostics["last_exception_type"], "TimeoutError")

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
            self.assertEqual(result["risk_multiplier"], 1.0)
            self.assertEqual(result["status"], "PARCIAL")
        finally:
            macro._cache.update(old_cache)


    def test_bbc_fatal_florida_jet_crash_is_not_market_relevant(self):
        from app.macro import is_market_relevant, _fallback_geo_severity
        headline = "Pilots were warned of bad weather before fatal Florida jet crash"
        summary = "A new report reveals the Learjet was plummeting before the crash."
        self.assertFalse(is_market_relevant(headline + " " + summary, "BBC World RSS (fallback)"))
        self.assertEqual(_fallback_geo_severity(headline + " " + summary), "BAIXO")

    def test_news_dict_cannot_bypass_relevance_with_market_relevant_flag(self):
        from app.macro import is_market_relevant
        item = {"source": "BBC World RSS (fallback)", "title": "Fatal Florida jet crash",
                "summary": "Pilots were warned about bad weather.", "market_relevant": True}
        self.assertFalse(is_market_relevant(item))

    def test_geopolitical_fallback_rechecks_raw_text_and_excludes_local_accident(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        import app.macro as macro
        item = {"source": "BBC World RSS (fallback)", "title": "Pilots warned before fatal Florida jet crash",
                "summary": "Bad weather preceded the accident.", "url": "https://bbc.example/crash",
                "published_at": datetime.now(timezone.utc).isoformat(), "market_relevant": True}
        with patch.object(macro, "_read_rss", return_value=[item]):
            self.assertEqual(macro._geopolitical_rss_fallback(), [])

    def test_geopolitical_fallback_requires_specific_transmission_channel(self):
        from app.macro import is_market_relevant
        self.assertFalse(is_market_relevant("Russia and Ukraine begin prisoner exchange", "BBC World RSS (fallback)"))
        self.assertTrue(is_market_relevant("Military escalation threatens oil shipping through Strait of Hormuz", "BBC World RSS (fallback)"))

    def test_generic_diplomatic_verbs_do_not_create_moderate_alert(self):
        from app.macro import _fallback_geo_severity
        self.assertEqual(_fallback_geo_severity("Officials announced a prisoner exchange and released detainees"), "BAIXO")
        self.assertEqual(_fallback_geo_severity("Major sanctions imposed on energy exports"), "MODERADO")

    def test_macro_risk_never_increases_risk(self):
        self.assertEqual(_risk_policy(5, 0, 0)[0], 1.0)
        self.assertEqual(_risk_policy(5, 0, 1)[0], 0.75)
        self.assertEqual(_risk_policy(5, 1, 0)[0], 0.50)
        self.assertEqual(_risk_policy(0, 0, 0)[0], 0.0)

    def test_partial_source_coverage_without_alerts_does_not_reduce_risk(self):
        self.assertEqual(_risk_policy(4, 0, 0), (1.0, "SEM ALERTA CLASSIFICADO"))

    def test_partial_source_coverage_with_moderate_alert_reduces_risk(self):
        self.assertEqual(_risk_policy(4, 0, 1), (0.75, "CAUTELA"))

    def test_partial_source_coverage_with_high_alert_uses_stronger_reduction(self):
        self.assertEqual(_risk_policy(4, 1, 1), (0.50, "RISCO ELEVADO"))

    def test_zero_primary_sources_remains_fail_closed(self):
        self.assertEqual(_risk_policy(0, 0, 0), (0.0, "SEM DADOS — NOVAS ENTRADAS BLOQUEADAS"))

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

    def test_gdelt_read_timeout_is_explicitly_at_least_20_seconds(self):
        import app.macro as macro
        self.assertEqual(macro.GDELT_READ_TIMEOUT_SECONDS, 20)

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

class MacroReliability263Tests(unittest.TestCase):
    def test_bls_dash_values_are_skipped_without_discarding_valid_series(self):
        from unittest.mock import patch
        import app.macro as macro
        payload = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [
            {"seriesID": "LNS14000000", "data": [
                {"year": "2026", "period": "M10", "value": "4.1"},
                {"year": "2026", "period": "M11", "value": "-"}]},
            {"seriesID": "CES0000000001", "data": [
                {"year": "2026", "period": "M11", "value": "158000"}]},
        ]}}
        response = type("Response", (), {"raise_for_status": lambda self: None,
                                         "json": lambda self: payload})()
        with patch.object(macro.requests, "post", return_value=response):
            items = macro._bls_latest()
        self.assertEqual(len(items), 2)
        self.assertIn("4,1%", items[0]["title"])
        self.assertIn("158.000 mil", items[1]["title"])

    def test_bea_retries_503_and_masks_key_in_terminal_error(self):
        from unittest.mock import patch
        import requests
        import app.macro as macro
        class Response:
            status_code = 503
            headers = {}
            def raise_for_status(self):
                error = requests.HTTPError("503 Server Error")
                error.response = self
                raise error
        with patch.object(macro, "BEA_API_KEY", "secret-key"), \
             patch.object(macro.requests, "get", return_value=Response()) as get_call, \
             patch.object(macro.time, "sleep") as sleeper:
            with self.assertRaisesRegex(RuntimeError, "BEA HTTP 503") as caught:
                macro._bea_api_request("NIUnderlyingDetail", "U20304", "M", (2025, 2026))
        self.assertEqual(get_call.call_count, 4)
        self.assertEqual(sleeper.call_count, 3)
        self.assertNotIn("secret-key", str(caught.exception))

    def test_gdelt_timeout_can_only_be_configured_at_or_above_15_seconds(self):
        import app.macro as macro
        self.assertGreaterEqual(macro.GDELT_READ_TIMEOUT_SECONDS, 15)

    def test_macro_collection_exposes_individual_source_status(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._cache)
        macro._cache.update(at=0.0, data=None)
        try:
            with patch.object(macro, "_read_rss", side_effect=[[], []]), \
                 patch.object(macro, "_bls_latest", return_value=[{"title":"BLS","source":"BLS API","severity":"INFORMATIVO"}]), \
                 patch.object(macro, "_bea_nipa_items", return_value=[]), \
                 patch.object(macro, "_gdelt_geopolitics", return_value=[]):
                result = macro.collect(force=True)
            self.assertEqual(result["sources_total"], 5)
            self.assertEqual(set(result["source_status"]), {"FED", "BLS RSS", "BLS API", "BEA", "GDELT"})
            self.assertEqual(result["source_status"]["BLS API"]["status"], "OK")
        finally:
            macro._cache.update(old_cache)

    def test_fed_old_releases_are_not_relisted_as_current_events(self):
        from unittest.mock import patch
        from datetime import datetime, timezone, timedelta
        import app.macro as macro
        old_cache = dict(macro._cache)
        macro._cache.update(at=0.0, data=None)
        now = datetime.now(timezone.utc)
        fresh = {"title":"FOMC monetary policy update", "source":"FED", "url":"https://fed.gov/new",
                 "severity":"BAIXO", "published_at":now.isoformat()}
        old = {"title":"FOMC old policy update", "source":"FED", "url":"https://fed.gov/old",
               "severity":"BAIXO", "published_at":(now-timedelta(days=60)).isoformat()}
        try:
            with patch.object(macro, "_read_rss", side_effect=[[fresh, old], []]), \
                 patch.object(macro, "_bls_latest", return_value=[]), \
                 patch.object(macro, "_bea_nipa_items", return_value=[]), \
                 patch.object(macro, "_gdelt_geopolitics", return_value=[]):
                result = macro.collect(force=True)
            fed_titles = [x["title"] for x in result["items"] if x.get("source") == "FED"]
            self.assertEqual(fed_titles, ["FOMC monetary policy update"])
        finally:
            macro._cache.update(old_cache)

    def test_bea_uses_bounded_stale_cache_after_live_failure(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._bea_cache)
        macro._bea_cache.update(at=__import__('time').time(), items=[{
            "title": "PCE cache", "url": "https://bea.gov/data", "source": "BEA",
            "severity": "INFORMATIVO", "summary": "último dado válido"}])
        try:
            with patch.object(macro, "BEA_API_KEY", "test-key"), \
                 patch.object(macro, "_bea_nipa_items_live", side_effect=RuntimeError("HTTP 503")):
                items = macro._bea_nipa_items()
            self.assertTrue(items[0]["stale"])
            self.assertIn("não conta como fonte disponível", items[0]["summary"])
            self.assertIn("cache_age_seconds", items[0])
        finally:
            macro._bea_cache.update(old_cache)

class MacroReliability264Tests(unittest.TestCase):
    def test_bls_report_labels_units_and_computes_cpi_changes(self):
        from unittest.mock import patch
        import app.macro as macro
        payload = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [
            {"seriesID": "LNS14000000", "data": [{"year": "2026", "period": "M11", "value": "4.0"}]},
            {"seriesID": "CES0000000001", "data": [{"year": "2026", "period": "M11", "value": "159209"}]},
            {"seriesID": "CUUR0000SA0", "data": [
                {"year": "2025", "period": "M11", "value": "320"},
                {"year": "2026", "period": "M10", "value": "335"},
                {"year": "2026", "period": "M11", "value": "336.04"}]},
        ]}}
        response = type("Response", (), {"raise_for_status": lambda self: None, "json": lambda self: payload})()
        with patch.object(macro.requests, "post", return_value=response):
            items = macro._bls_latest()
        self.assertIn("4,0%", items[0]["title"])
        self.assertIn("159.209 mil", items[1]["title"])
        self.assertIn("pontos de índice", items[2]["title"])
        self.assertIn("anual", items[2]["summary"])

    def test_gdelt_timeout_is_reported_even_when_request_fails(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._cache)
        macro._cache.update(at=0.0, data=None)
        try:
            with patch.object(macro, "_read_rss", return_value=[]), \
                 patch.object(macro, "_bls_latest", return_value=[]), \
                 patch.object(macro, "_bea_nipa_items", return_value=[]), \
                 patch.object(macro, "_gdelt_geopolitics", side_effect=TimeoutError("read timeout=15")):
                result = macro.collect(force=True)
            self.assertEqual(result["source_status"]["GDELT"]["status"], "ERROR")
            self.assertEqual(result["source_status"]["GDELT"]["timeout_seconds"]["read"], 20)
        finally:
            macro._cache.update(old_cache)

    def test_macro_source_error_redacts_gdelt_query_string(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._cache)
        macro._cache.update(at=0.0, data=None)
        try:
            with patch.object(macro, "_read_rss", return_value=[]), \
                 patch.object(macro, "_bls_latest", return_value=[]), \
                 patch.object(macro, "_bea_nipa_items", return_value=[]), \
                 patch.object(macro, "_gdelt_geopolitics", side_effect=RuntimeError("https://api.gdeltproject.org/doc?query=private")):
                result = macro.collect(force=True)
            self.assertNotIn("query=private", " ".join(result["errors"]))
            self.assertIn("[query redacted]", " ".join(result["errors"]))
        finally:
            macro._cache.update(old_cache)

    def test_macro_cache_is_reused_until_expiry(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._cache)
        sentinel = {"checked_at": "snapshot-264", "source_status": {}}
        macro._cache.update(at=__import__("time").time(), data=sentinel)
        try:
            with patch.object(macro, "_read_rss") as rss:
                result = macro.collect(force=False)
            self.assertIs(result, sentinel)
            rss.assert_not_called()
        finally:
            macro._cache.update(old_cache)


class MacroReliability266Tests(unittest.TestCase):
    def test_gdelt_transport_converts_timeout_to_explicit_urllib3_object(self):
        from unittest.mock import patch
        import requests
        import app.macro as macro
        from requests.adapters import HTTPAdapter
        response = requests.Response()
        response.status_code = 200
        response._content = b"{}"
        with patch.object(HTTPAdapter, "send", return_value=response) as send:
            macro._gdelt_request({"query": "x"}, (5, 20), 1)
        actual = send.call_args.kwargs["timeout"]
        self.assertEqual(actual.connect_timeout, 5)
        self.assertEqual(actual.read_timeout, 20)
        self.assertEqual(macro._gdelt_diagnostics["transport_timeout_seconds"]["connect"], 5.0)
        self.assertEqual(macro._gdelt_diagnostics["transport_timeout_seconds"]["read"], 20.0)

    def test_proxy_diagnostics_never_expose_proxy_credentials(self):
        from unittest.mock import patch
        import app.macro as macro
        session = type("Session", (), {"trust_env": True})()
        with patch.object(macro.requests.utils, "get_environ_proxies", return_value={"https": "http://user:secret@proxy.example:8080"}):
            result = macro._proxy_diagnostics(session, macro.GDELT_API)
        self.assertTrue(result["proxy_configured"])
        self.assertEqual(result["proxy_hosts"], ["http://proxy.example:8080"])
        self.assertNotIn("secret", str(result))

    def test_bbc_fallback_filters_non_geopolitical_and_old_items(self):
        from unittest.mock import patch
        import app.macro as macro
        now = datetime.now(timezone.utc).isoformat()
        candidates = [
            {"title": "Military escalation threatens oil shipping", "summary": "Conflict disrupts energy supply", "published_at": now, "source": "BBC World RSS (fallback)"},
            {"title": "Bitcoin rises", "summary": "Market update", "published_at": now, "source": "BBC World RSS (fallback)"},
            {"title": "Old war report", "summary": "Conflict", "published_at": "2020-01-01T00:00:00+00:00", "source": "BBC World RSS (fallback)"},
        ]
        with patch.object(macro, "_read_rss", return_value=candidates):
            items = macro._geopolitical_rss_fallback()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Military escalation threatens oil shipping")
        self.assertIn("FONTE ALTERNATIVA", items[0]["summary"])

    def test_fallback_does_not_count_as_primary_coverage_or_remove_caution(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._cache)
        macro._cache.update(at=0.0, data=None)
        with patch.object(macro, "_read_rss", side_effect=[[], [], [{"title": "Military escalation threatens oil shipping", "summary": "Energy supply disruption", "published_at": datetime.now(timezone.utc).isoformat(), "source": "BBC World RSS (fallback)", "severity": "ALTO", "category": "GEOPOLÍTICA", "url": "https://bbc.example/news"}]]), \
             patch.object(macro, "_bls_latest", return_value=[{"title": "BLS", "source": "BLS API", "severity": "INFORMATIVO"}]), \
             patch.object(macro, "_bea_nipa_items", return_value=[{"title": "BEA", "source": "BEA", "severity": "INFORMATIVO"}]), \
             patch.object(macro, "_gdelt_geopolitics", side_effect=TimeoutError("read timeout=5")), \
             patch.object(macro.time, "sleep"):
            try:
                result = macro.collect(force=True)
            finally:
                macro._cache.update(old_cache)
        self.assertEqual(result["source_status"]["GDELT"]["status"], "ERROR")
        self.assertEqual(result["source_status"]["GDELT fallback"]["role"], "CONTEXT_ONLY_NOT_PRIMARY_COVERAGE")
        self.assertFalse(result["source_status"]["GDELT fallback"]["counts_as_available"])
        self.assertEqual(result["risk_multiplier"], 0.50)
        self.assertEqual(result["sources_ok"], 4)


class MacroReliability267Tests(unittest.TestCase):
    def test_fallback_requires_recent_geopolitical_event_and_deduplicates_tracking_urls(self):
        from unittest.mock import patch
        import app.macro as macro
        now = datetime.now(timezone.utc).isoformat()
        candidates = [
            {"title": "Ukraine war: leaders discuss diplomacy", "summary": "A meeting took place", "published_at": now,
             "url": "https://bbc.example/story/1", "source": "BBC World RSS (fallback)"},
            {"title": "Missile strike threatens oil shipping near Strait of Hormuz", "summary": "Military escalation disrupts energy supply", "published_at": now,
             "url": "https://bbc.example/story/2?utm_source=rss", "source": "BBC World RSS (fallback)"},
            {"title": "Missile strike threatens oil shipping near Strait of Hormuz", "summary": "Military escalation disrupts energy supply", "published_at": now,
             "url": "https://bbc.example/story/2?utm_medium=feed", "source": "BBC World RSS (fallback)"},
            {"title": "Old invasion reported", "summary": "Troops advanced", "published_at": "2020-01-01T00:00:00+00:00",
             "url": "https://bbc.example/old", "source": "BBC World RSS (fallback)"},
        ]
        with patch.object(macro, "_read_rss", return_value=candidates):
            items = macro._geopolitical_rss_fallback()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Missile strike threatens oil shipping near Strait of Hormuz")
        self.assertEqual(items[0]["severity"], "ALTO")
        self.assertEqual(macro._gdelt_diagnostics["fallback_filter_counts"]["feed_items"], 4)
        self.assertEqual(macro._gdelt_diagnostics["fallback_filter_counts"]["selected"], 1)

    def test_fallback_accepts_concrete_diplomatic_actions_and_keeps_freshness_gate(self):
        from unittest.mock import patch
        import app.macro as macro
        now = datetime.now(timezone.utc).isoformat()
        candidates = [
            {"title": "Russia warns of response after new financial sanctions on oil exports", "summary": "Officials warned that measures would disrupt energy trade.", "published_at": now, "url": "https://bbc.example/a", "source": "BBC World RSS (fallback)"},
            {"title": "Ukraine war discussed by analysts", "summary": "A historical overview of the conflict.", "published_at": now, "url": "https://bbc.example/b", "source": "BBC World RSS (fallback)"},
            {"title": "Iran signs regional ceasefire agreement", "summary": "Officials signed an agreement today.", "published_at": "2020-01-01T00:00:00+00:00", "url": "https://bbc.example/c", "source": "BBC World RSS (fallback)"},
        ]
        with patch.object(macro, "_read_rss", return_value=candidates):
            items = macro._geopolitical_rss_fallback()
        self.assertEqual([x["url"] for x in items], ["https://bbc.example/a"])
        counts = macro._gdelt_diagnostics["fallback_filter_counts"]
        self.assertEqual(counts["geopolitical_matches"], 3)
        self.assertEqual(counts["action_matches"], 1)
        self.assertEqual(counts["recent_matches"], 1)

    def test_rss_parser_reads_dublin_core_date(self):
        from unittest.mock import patch
        import app.macro as macro
        body = b"<?xml version=\"1.0\"?><rss xmlns:dc=\"http://purl.org/dc/elements/1.1/\"><channel><item><title>Russia warns after financial sanctions on oil exports</title><link>https://bbc.example/item</link><dc:date>2026-12-15T15:00:00Z</dc:date><description>Officials warned of energy trade disruption.</description></item></channel></rss>"
        response = type("Response", (), {"content": body, "raise_for_status": lambda self: None})()
        with patch.object(macro.requests, "get", return_value=response):
            items = macro._read_rss("https://example.test/rss", "BBC World RSS (fallback)")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["published_at"], "2026-12-15T15:00:00+00:00")

    def test_gdelt_timeout_adapter_records_effective_read_timeout(self):
        from unittest.mock import patch
        import requests
        import app.macro as macro
        fake_response = requests.Response()
        fake_response.status_code = 200
        fake_response._content = b"{}"
        with patch.object(macro.HTTPAdapter, "send", return_value=fake_response) as send:
            macro._gdelt_request({"query": "test"}, (5, 20), 1)
        effective = send.call_args.kwargs["timeout"]
        self.assertEqual(effective.read_timeout, 20)
        self.assertEqual(macro._gdelt_diagnostics["transport_timeout_seconds"]["read"], 20)

    def test_generic_geopolitical_reference_does_not_raise_fallback_severity(self):
        import app.macro as macro
        self.assertEqual(macro._fallback_geo_severity("Ukraine war discussion at summit"), "BAIXO")
        self.assertEqual(macro._fallback_geo_severity("Troops deployed after border clashes"), "MODERADO")
        self.assertEqual(macro._fallback_geo_severity("Missile strike reported"), "ALTO")

    def test_gdelt_connectivity_probe_reports_stage_results(self):
        from unittest.mock import patch
        import app.macro as macro
        fake_tls = type("TLS", (), {"version": lambda self: "TLSv1.3", "cipher": lambda self: ("TLS_AES_128_GCM_SHA256", "TLSv1.3", 128),
                                    "settimeout": lambda self, x: None, "do_handshake": lambda self: None,
                                    "getpeercert": lambda self: {"subject": ((('commonName', 'api.gdeltproject.org'),),)},
                                    "sendall": lambda self, data: None,
                                    "recv": lambda self, n: b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}",
                                    "close": lambda self: None})()
        fake_socket = type("Socket", (), {"settimeout": lambda self, x: None, "close": lambda self: None})()
        with patch.object(macro.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]), \
             patch.object(macro.socket, "create_connection", return_value=fake_socket), \
             patch.object(macro.ssl, "create_default_context", return_value=type("Ctx", (), {"wrap_socket": lambda self, sock, server_hostname, do_handshake_on_connect=False: fake_tls,
                                                "set_alpn_protocols": lambda self, protocols: None})()):
            result = macro._gdelt_connectivity_probe()
        self.assertEqual(result["overall"], "OK")
        self.assertEqual(result["stages"]["tls"]["status"], "OK")
        self.assertEqual(result["stages"]["http"]["status_code"], 200)

    def test_tls_handshake_failure_is_not_mislabeled_as_http_failure(self):
        from unittest.mock import patch
        import app.macro as macro
        fake_tls = type("TLS", (), {"settimeout": lambda self, x: None,
                                    "do_handshake": lambda self: (_ for _ in ()).throw(TimeoutError("handshake timeout")),
                                    "close": lambda self: None})()
        fake_socket = type("Socket", (), {"settimeout": lambda self, x: None, "close": lambda self: None})()
        with patch.object(macro.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]), \
             patch.object(macro.socket, "create_connection", return_value=fake_socket), \
             patch.object(macro.ssl, "create_default_context", return_value=type("Ctx", (), {"wrap_socket": lambda self, sock, server_hostname, do_handshake_on_connect=False: fake_tls,
                                                "set_alpn_protocols": lambda self, protocols: None})()):
            result = macro._gdelt_connectivity_probe()
        self.assertEqual(result["stages"]["tls"]["status"], "ERROR")
        self.assertNotIn("http", result["stages"])


class MacroReliability270Tests(unittest.TestCase):
    def test_gdelt_connect_and_probe_timeouts_have_tls_handshake_floor(self):
        import app.macro as macro
        self.assertGreaterEqual(macro.GDELT_CONNECT_TIMEOUT_SECONDS, 15)
        self.assertGreaterEqual(macro.GDELT_PROBE_TIMEOUT_SECONDS, 10)

    def test_bea_partial_table_failure_preserves_successful_pce_observations(self):
        from unittest.mock import patch
        import app.macro as macro
        pce_rows = [
            {"LineNumber": "1", "TimePeriod": "2026M10", "DataValue": "132.7"},
            {"LineNumber": "25", "TimePeriod": "2026M10", "DataValue": "131.3"},
        ]
        with patch.object(macro, "BEA_API_KEY", "test-key"), \
             patch.object(macro, "_bea_api_request", side_effect=[pce_rows, RuntimeError("BEA HTTP 503 em T10101")]):
            items = macro._bea_nipa_items_live()
        self.assertEqual(len(items), 2)
        self.assertTrue(all("_source_warning" in item for item in items))
        self.assertTrue(all("T10101" in item["_source_warning"] for item in items))

    def test_bea_partial_warning_is_exposed_as_partial_source_status(self):
        from unittest.mock import patch
        import app.macro as macro
        old_cache = dict(macro._cache)
        macro._cache.update(at=0.0, data=None)
        bea_items = [{"title": "PCE", "source": "BEA", "severity": "INFORMATIVO",
                      "_source_warning": "Consulta parcial: NIPA/T10101 HTTP 503"}]
        try:
            with patch.object(macro, "_read_rss", return_value=[]), \
                 patch.object(macro, "_bls_latest", return_value=[]), \
                 patch.object(macro, "_bea_nipa_items", return_value=bea_items), \
                 patch.object(macro, "_gdelt_geopolitics", return_value=[]):
                result = macro.collect(force=True)
            self.assertEqual(result["source_status"]["BEA"]["status"], "PARTIAL")
            self.assertTrue(result["source_status"]["BEA"]["counts_as_available"])
            self.assertIn("T10101", " ".join(result["source_status"]["BEA"]["partial_errors"]))
        finally:
            macro._cache.update(old_cache)


class MacroHistoryRelevanceTests(unittest.TestCase):
    def test_history_prunes_irrelevant_legacy_rows_and_keeps_market_events(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from app import store
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "macro-test.sqlite3")
            with patch.object(store, "DB", db_path):
                store.init()
                with store.db() as conn:
                    conn.execute("INSERT INTO macro_events(source,category,severity,title,url,published_at,first_seen_at,summary) VALUES(?,?,?,?,?,?,?,?)",
                                 ("BBC World RSS (fallback)", "GEOPOLÍTICA", "MODERADO", "Mayor conflict resolution training after threat to journalist", "https://example.com/local", "2026-12-17", "2026-12-17", "Local political story"))
                    conn.execute("INSERT INTO macro_events(source,category,severity,title,url,published_at,first_seen_at,summary) VALUES(?,?,?,?,?,?,?,?)",
                                 ("FED", "POLÍTICA MONETÁRIA", "BAIXO", "Federal Reserve issues FOMC statement", "https://example.com/fomc", "2026-12-17", "2026-12-17", "Monetary policy statement"))
                rows = store.recent_macro_events(10)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["url"], "https://example.com/fomc")
