"""Offline WINDTRE renewal diagnostics must not disclose session values."""
import json
from unittest import TestCase

from tools.windtre_http import renewal_summary, energy_shape


class RenewalTest(TestCase):
    def test_stages(self):
        def event(path, data):
            return {"request": {"method": "POST", "url": "https://apigw.windtre.it" + path,
                                "postData": {"text": "grant_type=refresh_token&refresh_token=private"}},
                    "response": {"status": 200, "content": {"text": json.dumps(data)}}}

        oauth = event("/oauth2/token", {"access_token": "private", "refresh_token": "private2"})
        bills = event("/api/v2/customer/partner/store/W3_ENERGY_BILLS",
                      {"data": {"url": "private", "private": "private"}})
        result = renewal_summary([oauth, bills])
        self.assertTrue(result["rotazione_osservata"])
        self.assertTrue(result["risposta_bollette_json"])
        self.assertEqual(result["eventi"][1]["campi"], ["data", "data.url"])
        self.assertEqual(result["rinnovo_energia"], "non_dimostrato")
        self.assertNotIn("private", json.dumps(result))

    def test_missing_body_and_untrusted_inputs(self):
        self.assertEqual(energy_shape({"size": 370}), {"formato": "corpo_assente"})
        self.assertFalse(renewal_summary([{}, None, {"request": {}, "response": {}}])["rotazione_osservata"])
        self.assertEqual(energy_shape({"text": "private"}), {"formato": "non_classificabile"})
