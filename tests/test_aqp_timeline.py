import json
from unittest import TestCase
from tools.aqp_timeline import timeline


def call(method, minute=0, status=200, value=None, host="my.aqp.it"):
    return dict(startedDateTime=f"2026-01-01T10:{minute:02}:00Z",
                request=dict(method="POST", url=f"https://{host}/api/apex/execute?secret",
                             postData=dict(text=json.dumps(dict(method=method, params={"secret": 1})))),
                response=dict(status=status, content=dict(text=json.dumps(dict(returnValue=value)))))


class Timeline(TestCase):
    def test_timing_and_privacy(self):
        rows = [{"AQP_Numero_Contratto__c": "secret"}]
        bridge = call("secret", status=302)
        bridge["request"]["url"] = "https://my.aqp.it/secur/frontdoor.jsp?secret"
        result = timeline([call("loginUser"), bridge, call("getCustomerContractsList", 1, value=rows),
                           call("refreshSession", 3, value=json.dumps({"sessionTimeout": "secret"})),
                           call("getCustomerContractsList", 5, value=json.dumps(rows))])
        self.assertEqual(result["intervallo_letture_forniture_s"], 240)
        self.assertEqual(result["eventi"][1]["evento"], "frontdoor")
        self.assertEqual(result["eventi"][3]["campi_durata"], ["sessiontimeout"])
        self.assertEqual(result["rinnovo"], "non_dimostrato")
        for value in ("secret", "2026", "my.aqp.it"):
            self.assertNotIn(value, json.dumps(result))

    def test_no_false_success(self):
        result = timeline([call("loginUser", host="my.aqp.it.invalid"),
                           call("getCustomerContractsList", value={"redirectUrl": "secret"}),
                           call("secret", status=401)])
        self.assertEqual(len(result["eventi"]), 2)
        self.assertFalse(result["eventi"][0]["dati_presenti"])
        self.assertIsNone(result["intervallo_letture_forniture_s"])
        self.assertNotIn("secret", json.dumps(result))
