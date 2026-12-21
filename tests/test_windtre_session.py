"""No network or real credentials."""
import asyncio
import importlib.util
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

spec = importlib.util.spec_from_file_location(
    "windtre_session", Path(__file__).resolve().parents[1] / "custom_components/utility_bills/windtre_session.py")
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

REPLY = dict(token_type="Bearer", expires_in=3599, access_token="synthetic", refresh_token="replacement")


class TestSession(IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = {"refresh_token": "initial"}
        self.session = w.Session(self.load, self.save)

    async def load(self):
        return dict(self.state)

    async def save(self, data):
        self.state = dict(data)

    async def test_parallel_rotation_and_restart(self):
        with patch.object(w, "exchange", return_value=REPLY) as send:
            results = await asyncio.gather(*(self.session.access() for _ in range(5)))
            self.assertEqual(results, ["synthetic"] * 5)
            self.assertEqual(self.state["refresh_token"], "replacement")
            restored = w.Session(self.load, self.save)
            self.assertEqual(await restored.access(), "synthetic")
            send.assert_awaited_once_with("initial")
            self.state["expires_at"] = 0
            send.return_value = dict(REPLY, refresh_token="third")
            await restored.access()
            send.assert_awaited_with("replacement")

    async def test_ambiguous_request_never_replayed(self):
        with patch.object(w, "exchange", side_effect=TimeoutError("secret")) as send:
            for _ in range(2):
                with self.assertRaises(w.AuthorizationRequired) as exc:
                    await self.session.access()
                self.assertNotIn("secret", str(exc.exception))
            self.assertEqual(send.await_count, 1)
            self.assertEqual(self.state, {"renewal_pending": True})

    async def test_unreachable(self):
        with patch.object(w, "exchange", side_effect=aiohttp.ClientConnectorError(None, OSError())):
            with self.assertRaises(w.ServiceUnavailable):
                await self.session.access()
            self.assertEqual(self.state, {"refresh_token": "initial"})

    async def test_keep_explicit_rejection(self):
        with patch.object(w, "exchange", side_effect=w.AuthorizationRequired("renewal_rejected")) as send:
            with self.assertRaisesRegex(w.AuthorizationRequired, "renewal_rejected"):
                await self.session.access()
            with self.assertRaisesRegex(w.AuthorizationRequired, "renewal_unconfirmed"):
                await self.session.access()
            send.assert_awaited_once()

    async def test_invalid_response(self):
        for bad in [None, {}, dict(REPLY, token_type="other"), dict(REPLY, refresh_token="initial"),
                    dict(REPLY, expires_in=True), dict(REPLY, access_token="bad\r\nheader")]:
            self.state = {"refresh_token": "initial"}
            with patch.object(w, "exchange", return_value=bad):
                with self.assertRaises(w.AuthorizationRequired):
                    await self.session.access()
                self.assertNotIn("refresh_token", self.state)

    async def test_storage_failure_does_not_release_token(self):
        self.session.save = AsyncMock(side_effect=[None, OSError()])
        with patch.object(w, "exchange", return_value=REPLY):
            with self.assertRaises(OSError):
                await self.session.access()

    async def test_http_contract(self):
        response = MagicMock(status=200)
        response.json = AsyncMock(return_value=REPLY)
        client = MagicMock()
        client.post.return_value.__aenter__.return_value = response
        with patch.object(w.aiohttp, "ClientSession") as factory:
            factory.return_value.__aenter__.return_value = client
            self.assertEqual(await w.exchange("example"), REPLY)
            client.post.assert_called_once_with("https://apigw.windtre.it/oauth2/token",
                headers=w.HEADERS, allow_redirects=False,
                data={"grant_type":"refresh_token", "refresh_token":"example"})
            self.assertNotIn("Cookie", w.HEADERS)

    async def test_throttled_before_rotation(self):
        client = MagicMock()
        client.post.return_value.__aenter__.return_value = MagicMock(status=429)
        with patch.object(w.aiohttp, "ClientSession") as factory:
            factory.return_value.__aenter__.return_value = client
            with self.assertRaises(w.ServiceUnavailable):
                await self.session.access()
        self.assertEqual(self.state, {"refresh_token": "initial"})
        client.post.assert_called_once()
