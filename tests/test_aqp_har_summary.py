from base64 import b64encode
import json
from unittest import TestCase

from tools.aqp_har_riepilogo import summarize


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
