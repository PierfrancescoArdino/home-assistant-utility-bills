"""Synthetic energy portal fixtures. No customer data or network requests."""
import base64
from datetime import date
import sys
import types
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

package = types.ModuleType("windtre_fixture")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
sys.modules[package.__name__] = package
from windtre_fixture import windtre_portal as w, portals, providers

PDF = b"%PDF-1.6\n%%EOF\n"
FILE = {"type": "application/pdf", "base64Content": base64.b64encode(PDF).decode()}
BODY = {"truncated": False, "attachments": [FILE]}


class WindtrePortalTest(IsolatedAsyncioTestCase):
    def test_attachment(self):
        self.assertEqual(w.attachment(BODY, len(PDF)), PDF)
        for files in ([], [FILE, FILE], [dict(FILE, type="text/html")],
                      [dict(FILE, base64Content="!!!!")], [dict(FILE, base64Content="YWJj")]):
            with self.assertRaises(portals.DocumentContentUnavailable):
                w.attachment(dict(BODY, attachments=files), 100)
        with self.assertRaises(portals.DocumentContentUnavailable):
            w.attachment(BODY, len(PDF)-1)
        with self.assertRaises(portals.DocumentContentUnavailable):
            w.attachment(dict(BODY, truncated=True), 100)

    async def test_download(self):
        post = AsyncMock()
        get = AsyncMock(return_value=(200, {"body": BODY}))
        client = w.Windtre(post, get, [], date.today())
        bill = portals.RemoteBill("p", "gas", "01", "01")
        doc = {"uniqueKey": "ref", "fields": [{"name": "IdNumber", "value": "01"},
                                               {"name": "PodPdr", "value": "p"}]}
        post.return_value = (200, {"body": {"truncated": False, "documents": [doc]}})
        self.assertEqual(await client.download(bill, max_bytes=100), PDF)
        get.assert_awaited_once_with(w.billing.BASE + "/document/download/ref", 100)
        doc["uniqueKey"] = "../bad"
        with self.assertRaises(w.billing.BillingError):
            await client.download(bill, max_bytes=100)
        post.return_value = (200, {"error": {"status": 429}})
        with self.assertRaisesRegex(w.billing.BillingError, "rate_limited"):
            await client.download(bill, max_bytes=100)
        get.assert_awaited_once()

    async def test_skip_mail_and_reject_wrong_date(self):
        row = dict(provider="windtre", utility="gas", number="001", contract_id="P",
                   issued="2026-03-01", amount_cents=500, document="file")
        known = w.existing(dict(invoices={"a": row}))
        data = {("gas", "P"): {"001": ("2026-03-01", 500), "002": ("2026-03-02", 500)}}
        with patch.object(w.billing, "history", AsyncMock(return_value=data)):
            client = w.Windtre(None, None, set(data), date.today(), known)
            bills = [b async for b in client.bills()]
        self.assertEqual([b.number for b in bills], ["002"])
        with patch.object(portals, "parse_pdf", return_value=dict(row, number="002")):
            with self.assertRaisesRegex(portals.ParseError, "issue dates"):
                portals.validate_document("windtre", bills[0], PDF)

    def test_routing(self):
        source = dict(kind="portal", provider="windtre")
        self.assertIs(providers.adapter(w.SID, source), providers.scan_windtre)
        self.assertIs(providers.adapter("other", source), providers.scan_portal)
