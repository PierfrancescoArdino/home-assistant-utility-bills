import json
from unittest import TestCase
from unittest.mock import patch
from tools import aqp_verifica as check


class Verify(TestCase):
    def test_scoped_signals(self):
        def request(host, path, method="POST"):
            return {"request": {"method": method, "url": "https://" + host + path + "?private"}}
        events = [request("my.aqp.it", "/vforcesite/secur/frontdoor.jsp", "GET"),
                  request("example.salesforce.com", "/services/oauth2/authorize"),
                  request("example.org", "/oauth2/token"), request("my.aqp.it", "/oauth2/token", "OPTIONS")]
        self.assertEqual(check.auth_signals(events), {"authorize": 1, "token": 0, "frontdoor": 1})

    def test_counts_only(self):
        def entry(data, params=None):
            return {"request": {"method": "POST", "url": check.portal.ENDPOINT,
                                "postData": {"text": json.dumps({"params": params})}},
                    "response": {"status": 200, "content": {"text": json.dumps({"returnValue": data})}}}
        entries = [entry([{"c": "456789"}, {"c": "654321"}]),
                   entry(json.dumps([{"ref": "private001", "n": "000123456", "date": "01/01/2026"},
                                     {"ref": "private002", "n": "123457"}])),
                   entry("private", {"doc": "private001", "c": "456789"})]
        record = dict(number="123456", contract_id="456789", issued="2026-01-01",
                      due="2026-01-22", provider="aqp")
        with patch.object(check.portal, "_document", return_value=b"fake"), \
                patch.object(check.parsers, "parse_pdf", return_value=record):
            result = check.verify(entries, 1, 2, 3)
        self.assertEqual(result["storico"][0]["numero_data_e_riferimento"], 1)
        self.assertEqual(result["forniture"][0]["contratto_e_riferimento"], 1)
        for secret in ("private", "123456", "456789", "2026"):
            self.assertNotIn(secret, json.dumps(result))
