"""Synthetic energy portal fixtures. No customer data or network requests."""
import base64
from datetime import date
import sys
import types
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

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

    def test_new_and_existing(self):
        db = dict(properties={"A": dict(name="Casa", active=True)}, supplies={}, invoices={})
        pairs = [("gas", "00000000000001"), ("electricity", "IT001E00000001")]
        maps = {pair: dict(property_id="", percent="0.00", shared_properties={"A":"100.00"})
                for pair in pairs}
        ids = w.link_points(db, pairs, maps)
        self.assertEqual(len(ids), 2)
        self.assertEqual(w.link_points(db, pairs, {}), ids)
        self.assertEqual(len(db["supplies"]), 2)
        self.assertEqual(w.local_points(db), dict(zip(ids, pairs)))

    async def test_discovery(self):
        for value in ('sample', '"sample"', '{"mToken":"sample"}'):
            self.assertEqual(w.session_value(value), "sample")
        for value in ('', 'invalid token', '{"mToken":"sample","other":1}'):
            with self.assertRaisesRegex(w.billing.BillingError, "format"):
                w.session_value(value)
        post = AsyncMock()
        with patch.object(w, "transport") as ctx:
            ctx.return_value.__aenter__.return_value = (post, None)
            for status, data, reason in [
                    (403, {}, "http_403"), (401, {}, "http_401"),
                    (200, {"error": {"status": 401, "description": "session expired"}}, "expired"),
                    (200, {"error": {"status": 401}}, "session"),
                    (200, {"error": {"status": 429}}, "rate_limited")]:
                post.return_value = status, data
                with self.assertRaisesRegex(w.billing.BillingError, reason):
                    await w.discover("sample", "synthetic")
            contract = dict(userPracticeCode="demo", status="Attivo", commodity="GAS",
                            podPdr=dict(identificationCode="00000000000001"))
            post.return_value = 200, {"body": {"result": "OK", "contracts": [
                contract, dict(contract, status="Cessato")]}}
            self.assertEqual(await w.discover("sample", "synthetic"), [("gas", "00000000000001")])

    def test_client_format(self):
        value = "Basic " + base64.b64encode(b"example:synthetic").decode()
        self.assertEqual(w.client_authorization(value), value)
        self.assertEqual(w.client_authorization("Authorization: " + value), value)
        for invalid in [None, "", "Bearer sample", "Basic bad!", value + "\r\nOther: x",
                        "Basic " + base64.b64encode(b"no delimiter").decode()]:
            with self.assertRaisesRegex(w.billing.BillingError, "^client_format$"):
                w.client_authorization(invalid)

    async def test_transport_scope(self):
        client = MagicMock()
        value = "Basic " + base64.b64encode(b"example:synthetic").decode()
        client.ClientSession.return_value.__aenter__.return_value = MagicMock()
        request = client.ClientSession.return_value.__aenter__.return_value.request
        request.return_value.__aenter__.return_value.status = 401
        with patch.dict(sys.modules, {"aiohttp": client}):
            async with w.transport("sample", value) as (post, get):
                self.assertEqual(await post(w.billing.BASE + "/customer/contract", None), (401, {}))
                await get(w.billing.BASE + "/document/download/example", 2048)
                with self.assertRaises(w.billing.BillingError):
                    await post("https://example.invalid/", None)
        self.assertEqual(client.ClientSession.call_args.kwargs["headers"]["Authorization"], value)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[0].kwargs["json"], {"mToken": "sample"})
        self.assertNotIn("json", request.call_args_list[1].kwargs)
        for call in request.call_args_list:
            self.assertFalse(call.kwargs["allow_redirects"])
