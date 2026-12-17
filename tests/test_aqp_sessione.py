"""No network or real customer data."""
import base64
import json
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import patch, Mock

from tools import aqp_sessione as session
from _aqp_local.aqp_schema import BillingSchema, SUPPLIES, HISTORY, PDF
from _aqp_local.portals import pull

CLASSES = {key: "@udd/test" for key in (SUPPLIES, HISTORY, PDF)}
RAW = b"%PDF-1.6\n%%EOF"
RECORD = dict(provider="aqp", utility="water", contract_id="00123", number="000600000")


def data():
    supplies = [{"AQP_Numero_Contratto__c": key, "Account": {
        "ParentId": "parent", "Parent": {"Id": "parent", "AQP_Business_Partner__c": "partner"},
        "AQP_Conto_Contrattuale__c": "account" + key}} for key in ("00123", "00456")]
    history = {"response": [{"T_EC_ITEMS": [{"XBLNR": str(600000+n)} for n in range(37)]}]}
    return [(SUPPLIES, {"accountId": ["private"]}, supplies),
            (HISTORY, dict(numeroContratto="00123", codiceBP="partner", codiceCA="account00123"), history),
            (PDF, dict(contratto="00123", fattura="600000", recordId="parent"),
             {"file": base64.b64encode(RAW).decode()})]


def send(check, items):
    for method, params, result in items:
        req = Mock(method="POST", url=session.portal.ENDPOINT)
        req.post_data = json.dumps(dict(method=method, params=params, classname="@udd/test",
                                        isContinuation=method == PDF))
        req.response.return_value.status = 200
        req.response.return_value.body.return_value = json.dumps({"returnValue": result}).encode()
        check.finished(req)


class Session(TestCase):
    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    def test_browser_events(self, parse):
        check = session.Check()
        read = Mock()
        check.observe({"method": "loginUser"}, 200, read)
        read.assert_not_called()
        self.assertIsNone(check.schema)
        send(check, data())
        self.assertEqual(check.pdf, RAW)
        self.assertEqual(check.report["righe"], 37)
        for value in ("00123", "private", "partner", "parent", "600000"):
            self.assertNotIn(value, json.dumps(check.report))

    def test_invalid_join(self):
        for index, key in [(1, "codiceCA"), (1, "codiceBP"), (2, "recordId"),
                           (2, "fattura"), (2, "contratto")]:
            items = data()
            items[index][1][key] = "00456"
            check = session.Check()
            send(check, items)
            self.assertIsNone(check.pdf)

    def test_duplicate_or_expired(self):
        items = data()
        rows = items[1][2]["response"][0]["T_EC_ITEMS"]
        rows.append(rows[0])
        check = session.Check()
        send(check, items)
        self.assertFalse(check.bills)
        check.observe({"method": SUPPLIES}, 401, None)
        self.assertIsNone(check.schema)
        self.assertEqual(check.report["esito"], "accesso_richiesto")


class Integration(IsolatedAsyncioTestCase):
    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    async def test_native_pull(self, parse):
        class Fake:
            async def read(inner, request, limit):
                method, params, result = next(events)
                self.assertEqual(request["method"], method)
                self.assertEqual(request["params"], params)
                return result
        events = iter(data())
        client = session.portal.MyAQP(Fake(), BillingSchema(["private"], CLASSES), ["00123"])
        records = [row async for row in pull(client, set(), limit=1)]
        self.assertEqual(records[0][1:], (RECORD, RAW))
        retry = data()[:2]
        del retry[1][2]["response"][0]["T_EC_ITEMS"][1:]
        events = iter(retry)
        self.assertEqual([row async for row in pull(client, {records[0][0]})], [])
