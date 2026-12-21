"""Offline fixtures only. No account data, cookies or HTTP traffic."""
import importlib.util
import json
from datetime import date
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from tools.windtre_http import summarize

spec = importlib.util.spec_from_file_location(
    "billing", Path(__file__).resolve().parents[1] / "custom_components/utility_bills/windtre_billing.py")
billing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(billing)


class TestBilling(IsolatedAsyncioTestCase):
    async def test_history(self):
        contracts = [{"userPracticeCode": k, "commodity": k, "status": "Attivo",
                      "podPdr": {"identificationCode": k + "point"}} for k in ["LUCE", "GAS"]]
        row = dict(issueDate="2024-02-01", totalAmount=10.05, idLeva="00123")
        post = AsyncMock(side_effect=[
            (200, {"body": {"result": "OK", "contracts": contracts}}),
            (200, {"body": {"result": [row, row, dict(row, issueDate="2021-01-01")]}})])
        result = await billing.history(post, {("gas", "GASpoint")}, date(2024, 2, 29))
        self.assertEqual(result, {("gas", "GASpoint"): {"00123": ("2024-02-01", 1005)}})
        self.assertEqual(post.await_count, 2)
        post.assert_awaited_with(billing.BASE + "/customer/contract/GAS/bill",
                                dict(pod="GASpoint", startDate="2023-02-28", endDate="2024-02-29"))

    async def test_errors_inside_success(self):
        for code, reason in [(429, "rate_limited"), (401, "authorization_required")]:
            post = AsyncMock(return_value=(200, {"error": {"status": code}}))
            with self.assertRaisesRegex(billing.BillingError, reason):
                await billing.search(post, "point", "123")
            post.assert_awaited_once()

    async def test_metadata_requires_both_identifiers(self):
        doc = {"uniqueKey": "reference", "fields": [{"name": "IdNumber", "value": "001"},
                                                     {"name": "PodPdr", "value": "point"}]}
        body = {"documents": [doc], "truncated": False}
        post = AsyncMock(return_value=(200, {"body": body}))
        self.assertEqual(await billing.search(post, "point", "001"), "reference")
        post.assert_awaited_with(billing.BASE + "/document/search/bill", {"idNumber": ["001"]})
        for point, number in [("other", "001"), ("point", "1")]:
            with self.assertRaisesRegex(billing.BillingError, "document_mismatch"):
                await billing.search(post, point, number)
        body["documents"].append(doc)
        with self.assertRaisesRegex(billing.BillingError, "ambiguous_document"):
            await billing.search(post, "point", "001")

    def test_analysis(self):
        def event(obj):
            return {"request": {"method": "POST", "url": billing.BASE + "/document/search/bill",
                                "postData": {"text": json.dumps({"payload": {"idNumber":["private"]}})}},
                    "response": {"status": 200, "content": {"text": json.dumps(obj)}}}
        events = summarize([event({"error":{"status":429}}), event({"body":{"documents":[{"uniqueKey":"private"}]}})], True)["eventi"]
        self.assertEqual(events[0]["segnali"], ["limite_richieste"])
        self.assertEqual(events[1]["tipo"], "metadati_documento")
        self.assertNotIn("private", json.dumps(events))
