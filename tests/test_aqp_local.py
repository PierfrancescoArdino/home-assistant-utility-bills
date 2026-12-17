"""Offline diagnostic tests with synthetic MyAQP responses."""
import base64
import json
from unittest import TestCase
from unittest.mock import patch

from tools import aqp_test_locale as local


def entry(data):
    return {"request": {"method": "POST", "url": local.portal.ENDPOINT + "?private",
                        "postData": {"text": "private"}},
            "response": {"status": 200, "content": {"text": json.dumps(data)}}}


class LocalTest(TestCase):
    def test_only_safe_flags(self):
        login = entry({"returnValue": json.dumps({"success": False, "id": "private"})})
        report = local.run([login, entry({"returnValue": "private"})], 1, 2)
        self.assertIs(report["risposta_accesso"]["success_interno"], False)
        self.assertNotIn("private", json.dumps(report))
        self.assertEqual(report["pdf"], "formato_risposta_non_riconosciuto")

    def test_real_decoder(self):
        pdf = b"%PDF-1.7\nSynthetic\n%%EOF"
        document = entry({"returnValue": {"data": base64.b64encode(pdf).decode()}})
        with patch.object(local, "inspect_pdf", return_value={"parser": "aqp"}) as inspect:
            result = local.run([entry({"success": "private"}), document], 1, 2)
        inspect.assert_called_once_with(pdf)
        self.assertEqual(result["risposta_accesso"]["success_esterno"], "testo")
        self.assertNotIn("private", json.dumps(result))

    def test_wrong_entry(self):
        other = entry({})
        other["request"]["url"] = "https://example.test/"
        with self.assertRaises(ValueError):
            local.run([other, entry({})], 1, 2)
