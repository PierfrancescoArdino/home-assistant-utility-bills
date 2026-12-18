"""Offline Edison failure modes. Never contact an account."""
import importlib
from pathlib import Path
import sys
import types
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch, call
import aiohttp


class Renewal(IsolatedAsyncioTestCase):
    def setUp(self):
        package = types.ModuleType("_edison_errors")
        package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
        scope = patch.dict(sys.modules, {package.__name__: package})
        scope.start()
        self.addCleanup(scope.stop)
        self.api = importlib.import_module("_edison_errors.edison_portal")
        self.grant = dict(client_id="demo", token="old", refresh_token="private", portal_renewal=True)
        self.save = AsyncMock()

    async def test_preconnect_only(self):
        failure = aiohttp.ClientConnectorError(None, OSError(111, "connection refused"))
        with patch.object(self.api, "request", side_effect=failure) as req:
            with self.assertRaises(RuntimeError):
                await self.api.renew(self.grant, self.save)
            req.assert_awaited_once()
        self.assertEqual(self.save.await_args_list, [call({}), call(self.grant)])

    async def test_ambiguous_or_rejected_never_restores(self):
        for error, code in [(TimeoutError("private"), "refresh_unconfirmed"),
                            (aiohttp.ServerDisconnectedError(), "refresh_unconfirmed"),
                            (self.api.EdisonAuthError("refresh_400"), "refresh_400")]:
            self.save.reset_mock()
            with patch.object(self.api, "request", side_effect=error):
                with self.assertRaises(self.api.ReauthenticationRequired) as caught:
                    await self.api.renew(self.grant, self.save)
            self.assertEqual(caught.exception.reason, code)
            self.assertNotIn("private", str(caught.exception))
            self.save.assert_awaited_once_with({})

    async def test_missing_rotation(self):
        response = dict(token_type="Bearer", access_token="new", expires_in=600)
        with patch.object(self.api, "request", return_value=response):
            with self.assertRaises(self.api.EdisonAuthError) as caught:
                await self.api.renew(self.grant, self.save)
        self.assertEqual(caught.exception.reason, "refresh_invalid_response")
        self.save.assert_awaited_once_with({})

    def test_client_id_hint(self):
        import base64
        import json
        def token(**claims):
            body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
            return "header." + body + ".signature"
        hint = self.api.client_id_hint
        self.assertEqual(hint(token(iss=self.api.ISSUER, client_id="demo-id")), "demo-id")
        for value in ("opaque", "a.%.c", "a.123.c", "x"*16385, token(client_id="demo"),
                      token(iss=self.api.ISSUER, client_id="invalid value"),
                      token(iss=self.api.ISSUER, client_id=["invalid"]),
                      token(iss=self.api.ISSUER, companyId="wrong")):
            self.assertEqual(hint(value), "")

    def test_failure_codes_do_not_include_values(self):
        client = types.SimpleNamespace(stage="rows")
        for exc, code in [(KeyError("private"), "rows_missing_field"),
                          (ValueError("incomplete page"), "rows_incomplete_page"),
                          (ValueError("private"), "rows_invalid_data"),
                          (TimeoutError("private"), "rows_network")]:
            self.assertEqual(self.api.sync_failure(client, exc), code)

    async def test_partial_download_keeps_failed_item_pending(self):
        portal = importlib.import_module("_edison_errors.portals")
        rows = [portal.RemoteBill("ABC1", "electricity", str(i), str(i)) for i in range(3)]
        async def bills():
            for row in rows:
                yield row
        pdf = b"%PDF-1.4"
        for status, calls, valid in [(404, 3, 2), (410, 3, 2), (422, 3, 2), (500, 3, 2),
                                     (429, 1, 0), (503, 1, 0), (302, 1, 0)]:
            download = AsyncMock(side_effect=[portal.DocumentUnavailable(status), pdf, pdf])
            client = types.SimpleNamespace(provider="edison", bills=bills, download=download,
                                           validate=lambda bill, data: {})
            results = []
            with self.assertRaises(portal.DocumentUnavailable) as caught:
                async for uid, _, _ in portal.pull(client, set(), isolate_invalid=True):
                    results.append(uid)
            self.assertEqual(self.api.sync_failure(client, caught.exception), f"pdf_http_{status}")
            self.assertEqual(download.await_count, calls)
            self.assertEqual(len(results), valid)
            self.assertNotIn(portal.bill_uid("edison", rows[0]), results)
        client.download = AsyncMock(side_effect=portal.DocumentUnavailable(500))
        with self.assertRaises(portal.DocumentUnavailable):
            await anext(portal.pull(client, set(), isolate_invalid=True))
        self.assertEqual(client.download.await_count, 2)

    async def test_multiple_missing_documents_do_not_block_later_invoices(self):
        portal = importlib.import_module("_edison_errors.portals")
        rows = [portal.RemoteBill("ABC1", "electricity", str(i), str(i)) for i in range(5)]
        async def bills():
            for row in rows:
                yield row
        download = AsyncMock(side_effect=[portal.DocumentUnavailable(404),
            portal.DocumentUnavailable(410), b"%PDF-1.4", b"%PDF-1.4", b"%PDF-1.4"])
        client = types.SimpleNamespace(provider="edison", bills=bills, download=download,
                                       validate=lambda bill, data: {})
        results = []
        with self.assertRaises(portal.DocumentUnavailable) as caught:
            async for uid, _, _ in portal.pull(client, set(), limit=4, isolate_invalid=True):
                results.append(uid)
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(download.await_count, 4)
        self.assertEqual(results, [portal.bill_uid("edison", row) for row in rows[2:4]])

    async def test_scan_totals_distinguish_missing_and_already_seen(self):
        portal = importlib.import_module("_edison_errors.portals")
        rows = [portal.RemoteBill("ABC1", "electricity", str(i), str(i)) for i in range(5)]
        async def bills():
            for row in rows:
                yield row
        download = AsyncMock(side_effect=[portal.DocumentUnavailable(404),
            portal.DocumentUnavailable(410), b"%PDF-1.4", b"%PDF-1.4"])
        client = types.SimpleNamespace(provider="edison", bills=bills, download=download,
                                       validate=lambda bill, data: {})
        stats = {"obsolete": True}
        results = []
        seen = {portal.bill_uid("edison", rows[0])}
        with self.assertRaises(portal.DocumentUnavailable):
            async for uid, _, _ in portal.pull(client, seen, limit=3,
                                               isolate_invalid=True, stats=stats):
                results.append(uid)
        self.assertEqual(stats, dict(rows=5, already_seen=1, duplicate_rows=0,
            pdf_attempts=3, pdf_ok=1, pdf_http_errors={"404": 1, "410": 1},
            validation_errors=0, batch_limit=True))
        self.assertEqual(results, [portal.bill_uid("edison", rows[3])])
        self.assertNotIn("ABC1", str(stats))

    async def test_pdf_http_codes_are_redacted_and_auth_is_distinct(self):
        from unittest.mock import MagicMock
        for status in (401, 403, 404, 500, 503):
            with patch.object(self.api.aiohttp, "ClientSession") as factory:
                session = factory.return_value.__aenter__.return_value
                response = MagicMock(status=status)
                session.request = MagicMock()
                session.request.return_value.__aenter__.return_value = response
                error = self.api.EdisonAuthError if status in (401, 403) else self.api.DocumentUnavailable
                with self.assertRaises(error) as caught:
                    await self.api.request("https://example.invalid/private", "fake", pdf=True)
                self.assertNotIn("private", str(caught.exception))
                if status not in (401, 403):
                    self.assertEqual(caught.exception.status, status)
