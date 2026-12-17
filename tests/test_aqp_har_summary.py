from base64 import b64encode
import json
from unittest import TestCase

from tools.aqp_har_riepilogo import access_summary, compare_documents, login_events, summarize


PORTAL = "https://my.aqp.it"


class TestAqpHarSummary(TestCase):
    def test_only_exports_allowed_metadata(self):
        rows = summarize([
            {
                "_resourceType": "xhr",
                "request": {
                    "url": PORTAL + "/api/private-id/bollette?token=private-query",
                    "method": "POST",
                    "headers": [{"name": "Authorization", "value": "private-token"}],
                    "postData": {"text": '{"contractId":"private-contract","private-key":"hidden"}'},
                },
                "response": {
                    "status": 200,
                    "content": {
                        "mimeType": "application/json",
                        "encoding": "base64",
                        "text": b64encode(b'{"invoices":[{"url":"https://example.test/private-pdf"}]}').decode(),
                    },
                },
            },
            {
                "_resourceType": "fetch",
                "request": {"url": PORTAL + "/document/private-invoice/download", "method": "GET"},
                "response": {"status": 200, "content": {
                    "mimeType": "application/octet-stream", "encoding": "base64",
                    "text": b64encode(b"%PDF-1.7 private-document").decode(),
                }},
            },
            {
                "_resourceType": "xhr",
                "request": {"url": "https://example.test/collect", "method": "POST"},
                "response": {"status": 200, "content": {"mimeType": "application/json", "text": "{}"}},
            },
        ])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["rotta"], "my.aqp.it/api/*/bollette")
        self.assertEqual(rows[0]["campi_richiesta"], ["contractid"])
        self.assertEqual(rows[0]["campi_risposta"], ["invoices", "url"])
        self.assertEqual(rows[1]["risposta"], "pdf")
        self.assertNotIn("private", json.dumps(rows))

    def test_masks_locations_keeps_har_order_and_missing_bodies(self):
        rows = summarize([
            {
                "_resourceType": "document",
                "request": {"url": PORTAL + "/private-login", "method": "GET"},
                "response": {"status": 302, "redirectURL": PORTAL + "/bollette?token=sensitive"},
            },
            {
                "_resourceType": "document",
                "request": {"url": PORTAL + "/bollette", "method": "GET"},
                "response": {"status": 200},
            },
        ])
        self.assertEqual(rows[0]["redirect"], "my.aqp.it/bollette")
        self.assertEqual(rows[1]["ordine"], 2)
        self.assertFalse(rows[1]["corpo_registrato"])
        self.assertNotIn("sensitive", json.dumps(rows))

    def test_detects_json_wrapped_pdfs_and_redacts_external_download(self):
        pdf = b64encode(b"%PDF-1.7 " + b"private-document-text"*10).decode()
        rows = summarize([
            {"request": {"method": "POST", "url": PORTAL + "/api/documents"},
             "response": {"status": 200, "content": {
                "mimeType": "application/json",
                "text": json.dumps({"returnValue": {"pdf": pdf, "invoiceNumber": "secret-number"}}),
             }}},
            {"request": {"method": "GET", "url": "https://private-host.test/my-file?token=secret"},
             "response": {"status": 200, "headers": [
                {"name": "Content-Disposition", "value": 'attachment; filename="private-doc.pdf"'}
             ], "content": {"mimeType": "application/octet-stream"}}},
        ])
        self.assertEqual(rows[0]["indizio_pdf"], "base64_pdf_nel_json")
        self.assertEqual(rows[0]["campi_risposta"], ["invoicenumber", "pdf", "returnvalue"])
        self.assertEqual(rows[1]["rotta"], "esterno")
        self.assertEqual(rows[1]["indizio_pdf"], "nome_allegato_pdf")
        for value in (pdf, "private", "secret"):
            self.assertNotIn(value, json.dumps(rows))

    def test_verifies_pdf_signatures_in_nested_return_value(self):
        pdf = b64encode(b"%PDF-1.7\n" + b"private-document-text"*10 + b"\n%%EOF\n").decode()
        wrapped = json.dumps({"returnValue": json.dumps({"pdf": "data:application/pdf;base64,"+pdf})})
        rows = summarize([
            {"request": {"method": "POST", "url": PORTAL + "/webruntime/api/apex/execute"},
             "response": {"status": 200, "content": {
                "mimeType": "application/json", "text": wrapped,
             }}},
        ])
        self.assertEqual(rows[0]["indizio_pdf"], "pdf_base64_verificato")
        self.assertEqual(rows[0]["rotta"], "my.aqp.it/webruntime/api/apex/execute")
        self.assertNotIn(pdf, json.dumps(rows))

    def test_phase_hints_are_fixed_labels_only(self):
        def entry(payload, result):
            return {
                "request": {"method": "POST", "url": PORTAL + "/webruntime/api/apex/execute",
                            "postData": {"text": json.dumps(payload)}},
                "response": {"status": 200, "content": {
                    "mimeType": "application/json", "text": json.dumps(result)}},
            }

        rows = summarize([
            entry({"params": {"email": "private", "password": "private"}},
                  {"returnValue": {"sessionTimeout": "private"}}),
            entry({"methodName": "getDashboardPrivate"},
                  {"returnValue": json.dumps({"contratti": [], "bollette": []})}),
            entry({"params": {"note": "login"}}, {"success": True, "expiresIn": 100}),
            entry({"method": "downloadPrivate"}, {}),
        ])
        self.assertEqual(rows[0]["fasi_possibili"], ["accesso"])
        self.assertTrue(rows[0]["campo_scadenza_sessione"])
        self.assertEqual(rows[1]["fasi_possibili"], ["bollette", "dashboard", "forniture"])
        self.assertNotIn("fasi_possibili", rows[2])
        self.assertNotIn("campo_scadenza_sessione", rows[2])
        self.assertEqual(rows[3]["fasi_possibili"], ["download"])
        self.assertNotIn("private", json.dumps(rows).lower())

    def test_bill_list_in_wrapped_response(self):
        items = [{"Importo__c": "private", "Data_Scadenza__c": "private", "NumeroFattura": 123}]
        rows = summarize([{
            "request": {"method": "POST", "url": PORTAL + "/api"},
            "response": {"status": 200, "content": {"mimeType": "application/json",
                         "text": json.dumps({"returnValue": {"wrapper": json.dumps(items)}})}},
        }])
        self.assertEqual(rows[0]["lista"], {"righe": 1, "indizi": ["documento", "importo", "scadenza"]})
        self.assertIn("bollette", rows[0]["fasi_possibili"])
        self.assertNotIn("private", json.dumps(rows))

    def test_does_not_merge_fields_or_report_request_lists(self):
        items = [{"amount": 1}, {"dueDate": "private"}]
        rows = summarize([{
            "request": {"method": "POST", "url": PORTAL + "/api",
                        "postData": {"text": '[{"amount":1,"dueDate":"private"}]'}},
            "response": {"status": 200, "content": {"mimeType": "application/json",
                         "text": json.dumps(items)}},
        }])
        self.assertEqual(rows[0]["lista"], {"righe": 2, "indizi": ["importo"]})
        self.assertNotIn("bollette", rows[0].get("fasi_possibili", []))

    def test_compare_documents_reports_only_counts(self):
        def entry(data, params=None):
            return {
                "request": {"method": "POST", "url": PORTAL + "/api",
                            "postData": {"text": json.dumps({"params": params})}},
                "response": {"status": 200, "content": {"mimeType": "application/json",
                             "text": json.dumps({"returnValue": json.dumps(data)})}},
            }

        items = [{"ref": "private123", "n": "1234567", "common": "shared123"},
                 {"ref": "private456", "n": "7654321", "common": "shared123"}]
        pdf = b64encode(b"%PDF-1.7\n" + b"x"*50 + b"\n%%EOF").decode()
        entries = [entry(items), entry(items), entry({"pdf": pdf}, {
            "id": "private123", "customer": "shared123", "token": "private456"})]
        output = compare_documents(entries, summarize(entries), "1234567")
        self.assertIn("riferimenti confrontabili 2", output[0])
        self.assertIn("riferimento univoco 1", output[1])
        self.assertIn("condivisi 1", output[1])
        self.assertIn("coincidenze 1", output[1])
        self.assertIn("lista identica a 1", output[2])
        for raw in ("private", "1234567", "shared", pdf):
            self.assertNotIn(raw, str(output))

        from unittest.mock import patch
        with patch("tools.aqp_har_riepilogo.pdf_labels", return_value=("1234567", "7654321", "testo AQP")):
            preview = compare_documents(entries, summarize(entries), preview=True)
        self.assertEqual(len(preview), 3)
        self.assertIn("R1=1 R2=2", preview[2])
        self.assertIn("numero 1 · stessa riga 1", preview[2])
        self.assertIn("contratto 1 · stessa riga 0", preview[2])
        for raw in ("private", "1234567", "shared", "7654321", pdf):
            self.assertNotIn(raw, str(preview))

    def test_preview_does_not_expose_parse_errors(self):
        from tools.aqp_har_riepilogo import pdf_labels
        number, contract, state = pdf_labels({"text": "PRIVATE"})
        self.assertEqual((number, contract), ("", ""))
        self.assertNotIn("PRIVATE", state)

    def test_no_verified_download(self):
        self.assertEqual(compare_documents([], []), ["Nessun PDF JSON verificato"])

    def test_access_diagnostics_scope_and_privacy(self):
        def login(ok):
            return {"request": {"method": "POST", "url": PORTAL + "/api?secret",
                                "postData": {"text": '{"params":{"username":"secret","password":"secret"}}'}},
                    "response": {"status": 200, "content": {"mimeType": "application/json",
                                 "text": json.dumps({"success": ok, "returnValue": "secret"})}}}
        entries = [login(False),
                   {"request": {"url": "https://example.test/", "method": "GET"},
                    "response": {"cookies": [{"value": "secret"}]}},
                   login(True),
                   {"request": {"url": PORTAL + "/", "method": "GET"},
                    "response": {"headers": [{"name": "Set-Cookie", "value": "secret"}]}},
                   {"request": {"url": PORTAL + "/api", "method": "GET",
                                "headers": [{"name": "Cookie", "value": "secret"}]},
                    "response": {"status": 200, "content": {"mimeType": "application/json",
                                 "text": '{"sessionTimeout":123,"contracts":[]}'}}}]
        first, second = access_summary(entries, summarize(entries))
        self.assertEqual(first["success_json"], "false")
        self.assertEqual(first["osservati"], [])
        self.assertEqual(second["success_json"], "true")
        self.assertEqual(second["osservati"], ["campo_scadenza_sessione", "cookie_richiesta",
                                               "cookie_risposta", "possibili_forniture"])
        self.assertNotIn("secret", json.dumps([first, second]))
        self.assertEqual(second["rinnovo"], "non_verificato")

    def test_missing_login_is_not_success(self):
        self.assertEqual(access_summary([], []), [{"accesso": "non_identificato"}])

    def test_login_timeline_redacts_values_and_preserves_positions(self):
        def event(method, value):
            return {"request": {"method": "POST", "url": PORTAL + "/webruntime/api/apex/execute?private",
                                "postData": {"text": json.dumps({"method": method, "params": {"private": "private"}})}},
                    "response": {"status": 200, "content": {"encoding": "base64",
                        "text": b64encode(json.dumps({"returnValue": value}).encode()).decode()}}}

        report = login_events([event("isloggedin", False), {}, event("verifyRecaptcha", "private"),
                               event("loginUser", {"redirectUrl": "private"}), event("isLoggedIn", True)])
        self.assertEqual(report["conteggi"], {"isLoggedIn": 2, "verifyRecaptcha": 1, "loginUser": 1})
        self.assertEqual([r["ordine"] for r in report["eventi"]], [1, 3, 4, 5])
        self.assertEqual([r["fase"] for r in report["eventi"]], ["prima", "prima", "login", "dopo"])
        self.assertEqual([r["returnValue"] for r in report["eventi"]],
                         ["booleano", "stringa", "oggetto", "booleano"])
        self.assertNotIn("private", json.dumps(report))

    def test_timeline_missing_bodies_and_multiple_logins(self):
        def entry(name):
            return {"request": {"url": PORTAL + "/webruntime/api/apex/execute", "method": "POST",
                                "postData": {"text": json.dumps({"method": name})}}}
        check = entry("isLoggedIn")
        login = entry("loginUser")
        missing = login_events([check, entry(None)])
        self.assertEqual(missing["post_apex_non_classificabili"], 1)
        self.assertEqual(missing["eventi"][0]["fase"], "login_non_osservato")
        self.assertEqual(missing["eventi"][0]["returnValue"], "non_disponibile")
        self.assertEqual(login_events([login, check, login])["eventi"][1]["fase"], "tra_login")
