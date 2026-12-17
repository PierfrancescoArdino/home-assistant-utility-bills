"""Offline schema diagnostics. Synthetic values must stay out of the report."""
import base64
import json
from unittest import TestCase
from unittest.mock import patch

from tools import aqp_mappa as mapping


def operation(method, params, result):
    return {"request": {"method": "POST", "url": mapping.portal.ENDPOINT + "?private",
                        "postData": {"text": json.dumps({"method": method, "params": params})}},
            "response": {"status": 200, "content": {"text": json.dumps({"returnValue": result})}}}


def capture(pdf=b"%PDF-1.6\n%%EOF"):
    supplies = [{"contract": "998877", "account": "private55", "ref": "private19", "active": False},
                {"contract": "123456", "account": "private55", "ref": "private20", "active": True}]
    rows = [{"number": f"{600000+n}", "key": "private"+str(n+100),
             "accessToken": "private100", "123456": "private100"} for n in range(37)]
    return [operation("getSupplies", {}, {"accounts": supplies}),
            operation("getBills", {"code": "private20"}, json.dumps({"items": rows})),
            operation("getDocument", {"doc": "private100", "contractRef": "private20",
                                       "accountId": "private55", "session": "private55"},
                      {"pdf": base64.b64encode(pdf).decode()})]


class Mapping(TestCase):
    def setUp(self):
        record = dict(provider="aqp", utility="water", contract_id="123456", number="000600000")
        mocked = patch.object(mapping.parsers, "parse_pdf", return_value=record)
        mocked.start()
        self.addCleanup(mocked.stop)
        validation = patch("_aqp_local.portals.parse_pdf", return_value=record)
        validation.start()
        self.addCleanup(validation.stop)

    def test_links_without_values(self):
        result = mapping.analyze(capture(), [1, 2, 3])
        self.assertEqual(result["esito"], "contratto_e_numero_pdf_verificati")
        self.assertEqual(result["origine_storico"], {"$.code": ["fornitura.ref"]})
        self.assertEqual(result["origine_pdf"]["$.doc"], ["bolletta.key"])
        self.assertEqual(result["storico"][0]["righe"], 37)
        self.assertEqual(result["forniture"][0]["possibile_stato"], ["$.active"])
        self.assertEqual(result["forniture"][0]["riferimenti_univoci"], ["$.ref"])
        for value in ("private", "600000", "123456", "session", "Token", "JVBER"):
            self.assertNotIn(value, json.dumps(result))

    def test_ambiguity_fails_closed(self):
        for key in ("key", "number"):
            data = capture()
            rows = [{"number": "600000", "key": "private100"}, {"number": "600001", "key": "private101"}]
            rows[1][key] = rows[0][key]
            data[1] = operation("getBills", {}, rows)
            self.assertEqual(mapping.analyze(data, [1, 2, 3])["esito"], "associazione_non_univoca")

    def test_reject_auth_unrelated_origin_and_indices(self):
        for method in ("loginUser", "verifyRecaptcha", "accessToken", "getSecret"):
            data = capture()
            data[0] = operation(method, {}, [])
            with self.assertRaises(ValueError):
                mapping.analyze(data, [1, 2, 3])
        data = capture()
        data[0]["request"]["url"] = "https://example.org/"
        for indices in ([1, 2, 3], [0, 2, 3], [1, 3, 2]):
            with self.assertRaises(ValueError):
                mapping.analyze(data, indices)

    def test_nested_statement_uses_only_invoice_rows(self):
        data = capture()
        rows = [{"XBLNR": str(600000 + n)} for n in range(37)]
        data[1] = operation("getEstrattoConto", {}, {"response": [{"T_EC_ITEMS": rows}]})
        data[2] = operation("getDocument", {"contratto": "123456", "fattura": "600000"},
                            {"pdf": base64.b64encode(b"%PDF-1.6\n%%EOF").decode()})
        result = mapping.analyze(data, [1, 2, 3])
        self.assertEqual(result["esito"], "contratto_e_numero_pdf_verificati")
        self.assertEqual([(m["lista"], m["righe"]) for m in result["storico"]],
                         [("$.response[].T_EC_ITEMS", 37)])
        self.assertEqual(result["origine_pdf"]["$.fattura"], ["bolletta.XBLNR"])

        # A duplicate in the inner list must not match via its single parent.
        rows[1]["XBLNR"] = rows[0]["XBLNR"]
        data[1] = operation("getEstrattoConto", {}, {"response": [{"T_EC_ITEMS": rows}]})
        self.assertEqual(mapping.analyze(data, [1, 2, 3])["esito"], "associazione_non_univoca")
