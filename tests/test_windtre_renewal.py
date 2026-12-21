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

    def test_sso_does_not_prove_renewal(self):
        uid = "00000000-0000-4000-8000-000000000001"
        url = "https://my.windtrelucegas.it/ac/bollette.sso?token=private&uuid=" + uid + "&source=web"

        def check(link):
            body = {"status": "OK", "errorCodes": [], "data": {
                "token": "private", "id": uid, "redirectUrl": link}}
            result = energy_shape({"text": json.dumps(body)})
            for secret in ("private", uid, "https:"):
                self.assertNotIn(secret, json.dumps(result))
            return result["sso_coerente"]

        self.assertTrue(check(url))
        for bad in (url.replace("https:", "http:"), url.replace(".it/", ".it.invalid/"),
                    url.replace("private", "other"), url.replace(uid, "other"),
                    url + "&source=web", url + "#fragment", url.replace("web", "app"),
                    url.replace("bollette.sso", "other"), url.replace("my.", "user@my.")):
            self.assertFalse(check(bad))
