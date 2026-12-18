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
