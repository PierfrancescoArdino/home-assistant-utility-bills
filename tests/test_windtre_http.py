import base64
import json
from unittest import TestCase

from tools.windtre_http import summarize


def sample(body, status=200):
    return {"request": {"method": "POST", "url": "https://apigw.windtre.it/oauth2/token",
                        "postData": {"text": "grant_type=refresh_token&refresh_token=secret-old"}},
            "response": {"status": status, "content": {"text": json.dumps(body)}}}


class TestWindtre(TestCase):
    def test_rotation_and_redaction(self):
        item = sample(dict(access_token="secret-access", refresh_token="secret-new",
                           expires_in="3600", private="secret-field"))
        result = summarize([item])
        self.assertNotIn("secret", json.dumps(result))
        row = result["eventi"][0]
        self.assertEqual(row["rotazione"], "cambiato")
        self.assertEqual(row["expires_in"], 3600)

    def test_missing_and_failed(self):
        rows = summarize([sample({}), sample({"access_token": "[redacted]"}),
                          sample({"error": "secret", "error_description": "secret"}, 400)])["eventi"]
        self.assertNotIn("secret", json.dumps(rows))
        self.assertEqual([r["esito"] for r in rows], ["non_dimostrato", "non_dimostrato", "errore"])

    def test_analytics_and_unrelated_ignored(self):
        items = []
        for url in ["https://apigw.windtre.it/api/v0/analytics/token/WEB",
                    "https://apigw.windtre.it.example.org/oauth2/token",
                    "https://api.buy.shop.windtre.it/accesstoken/check"]:
            item = sample({"data": {"tokenValue": "secret"}})
            item["request"]["url"] = url
            items.append(item)
        self.assertEqual(summarize(items)["eventi"], [])

    def test_same_token_and_encoded_response(self):
        item = sample({"data": {"access_token": "secret-access", "refresh_token": "secret-old"}})
        content = item["response"]["content"]
        content.update(encoding="base64", text=base64.b64encode(content["text"].encode()).decode())
        self.assertEqual(summarize([item])["eventi"][0]["rotazione"], "invariato")

    def test_invoice_metadata_only(self):
        item = sample({"data": [{"commodity":"GAS"}, {"utility":"electricity"}, {"utility":"secret"}]})
        item["request"]["url"] = "https://apigw.windtre.it/api/bills/secret?customer=secret"
        self.assertEqual(summarize([item])["eventi"], [{"indice": 0, "http": 200, "gateway": "apigw", "metodo": "POST", "tipo": "possibile_storico", "utenze_riconosciute": ["gas", "luce"]}])

    def test_pdf_and_malformed(self):
        item = sample({})
        item["request"]["url"] = "https://apigw.windtre.it/api/document/secret"
        item["response"]["content"] = {"mimeType": "application/pdf; charset=binary", "text": "secret"}
        self.assertEqual(summarize([None, {}, item])["eventi"], [{"indice": 2, "http": 200, "gateway": "apigw", "metodo": "POST", "tipo": "pdf"}])

    def test_details_separate_document_history_and_preflight(self):
        def event(path, body, method="POST"):
            row = sample(body)
            row["request"].update(url="https://apigw.windtre.it/api/v1/" + path, method=method)
            return row
        items = [event("customer/contract", [{"pod":"secret", "pdr":"secret"}]),
                 event("contract/secret/bill", {"data":[{"billId":"secret","totalAmount":1}]}),
                 event("document/secret/bill", {"status":"KO","messages":["La bolletta non è ancora disponibile."]}),
                 event("document/secret/bill", {}, "OPTIONS"),
                 event("document/secret/bill", {"data":{"secret-key":"JVBERi0secret"}})]
        rows = summarize(items, details=True)["eventi"]
        self.assertEqual([r["tipo"] for r in rows], ["contratti","righe_bollette","documento","preflight","pdf_rilevato"])
        self.assertEqual(rows[0]["utenze_riconosciute"], ["gas","luce"])
        self.assertIn("messaggio_non_disponibile", rows[2]["segnali"])
        self.assertNotIn("secret", json.dumps(rows))

    def test_details_no_false_pdf_or_login(self):
        item = sample({})
        item["request"]["url"] = "https://apigw.windtre.it/document/secret/bill"
        for content,expected in [({}, "corpo_assente"), ({"text":"<html>secret</html>"}, "markup"),
                                 ({"text":"not JSON"}, "non_json")]:
            item["response"]["content"] = content
            event = summarize([item], True)["eventi"][0]
            self.assertEqual(event["formato"], expected)
            self.assertEqual(event["segnali"], [])
            self.assertNotIn("secret", json.dumps(event))
