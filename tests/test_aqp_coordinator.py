"""Exercise the actual coordinator with isolated Home Assistant dependencies."""
import asyncio
from aiohttp import web, ClientSession
from aiohttp.test_utils import TestServer
import importlib
from pathlib import Path
import sys
import types
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch


class Lifecycle(IsolatedAsyncioTestCase):
    def setUp(self):
        package = types.ModuleType("_aqp_coordinator")
        package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
        self.notice = Mock()
        modules = {package.__name__: package,
                   "homeassistant.helpers.storage": types.SimpleNamespace(Store=Mock()),
                   "homeassistant.util": types.SimpleNamespace(dt=Mock()),
                   "homeassistant.components": types.SimpleNamespace(persistent_notification=self.notice),
                   "homeassistant.helpers.update_coordinator": types.SimpleNamespace(
                       DataUpdateCoordinator=object, UpdateFailed=RuntimeError)}
        context = patch.dict(sys.modules, modules)
        context.start()
        self.addCleanup(context.stop)
        self.module = importlib.import_module("_aqp_coordinator.coordinator")
        self.aqp = importlib.import_module("_aqp_coordinator.aqp_portal")
        cls = self.module.BillsCoordinator
        c = self.c = cls.__new__(cls)
        c.hass = Mock()
        c.directory = Path("unused")
        c.config_entry = types.SimpleNamespace(entry_id="entry")
        c.lock, c.sync_lock = asyncio.Lock(), asyncio.Lock()
        c.portal_clients = {}
        c.store = AsyncMock()
        c.snapshot = Mock(return_value={})
        c.async_set_updated_data = Mock()
        self.sid = "private-account"
        c.db = dict(errors={}, candidates={}, sources={self.sid: dict(kind="portal", provider="aqp", active=True,
                                            name="private", selected=["water"])},
                    supplies={"water": dict(provider="aqp", utility="water", active=True,
                                            contract_id="00123")},
                    source_health={self.sid: dict(state="ok", last_success="previous")},
                    invoices={"old": {"document": "saved.pdf"}}, seen=[self.sid + ":old"])

    def client(self):
        return types.SimpleNamespace(provider="aqp", access=AsyncMock(), selected={"00123"},
                                     confirmed_history=set())

    async def poll(self):
        await self.c.poll(self.sid, self.c.db["sources"][self.sid])

    async def test_expire_reselect_and_recover(self):
        c = self.c
        client = self.client()
        c.portal_clients[self.sid] = client

        async def expired():
            raise self.module.portals.ReauthenticationRequired()
            yield

        client.bills = expired
        await self.poll()
        await self.poll()
        self.notice.async_create.assert_called_once()
        self.assertNotIn("private", str(self.notice.async_create.call_args))
        notice_id = self.notice.async_create.call_args.kwargs["notification_id"]
        self.assertNotIn(self.sid, c.portal_clients)
        client.access.close.assert_awaited_once()
        self.assertEqual(c.db["source_health"][self.sid]["state"], "auth_required")
        fresh = self.client()
        await c.bind_portal(self.sid, "private", fresh)
        self.assertFalse(c.db["sources"][self.sid]["active"])
        self.assertEqual(c.db["sources"][self.sid]["selected"], ["water"])
        self.assertFalse(fresh.selected)
        with self.assertRaises(ValueError):
            await c.select_aqp(self.sid, fresh, {"water": self.aqp.Supply("999", True)}, ["water"], True)
        self.notice.async_dismiss.assert_not_called()
        choices = {"water": self.aqp.Supply("00123", None)}
        with self.assertRaises(ValueError):
            await c.select_aqp(self.sid, fresh, choices, ["water"], False)
        await c.select_aqp(self.sid, fresh, choices, ["water"], True)
        self.notice.async_dismiss.assert_called_once_with(c.hass, notice_id)
        self.assertEqual(c.db["source_health"][self.sid]["last_success"], "previous")
        self.assertTrue(c.db["sources"][self.sid]["active"])
        self.assertEqual(fresh.confirmed_history, {"00123"})

        async def empty():
            for bill in ():
                yield bill

        fresh.bills = empty
        await self.poll()
        self.assertEqual(c.db["source_health"][self.sid]["state"], "ok")
        self.assertEqual(c.db["invoices"], {"old": {"document": "saved.pdf"}})
        self.assertEqual(c.db["seen"], [self.sid + ":old"])

    async def test_close_only_aqp(self):
        c = self.c
        old, fresh, other = self.client(), self.client(), self.client()
        other.provider = "edison"
        c.portal_clients = {self.sid: old, "other": other}
        await c.bind_portal(self.sid, "private", fresh)
        old.access.close.assert_awaited_once()
        await c.close_aqp_clients()
        await c.close_aqp_clients()
        fresh.access.close.assert_awaited_once()
        other.access.close.assert_not_awaited()
        self.assertEqual(c.portal_clients, {"other": other})

    async def test_missing_session_after_restart(self):
        await self.poll()
        await self.poll()
        self.notice.async_create.assert_called_once()
        self.assertEqual(self.c.db["source_health"][self.sid]["last_success"], "previous")

    async def test_transient_error_keeps_client(self):
        client = self.client()
        client.bills = Mock(side_effect=RuntimeError("offline"))
        self.c.portal_clients[self.sid] = client
        await self.poll()
        self.assertEqual(self.c.db["source_health"][self.sid]["state"], "error")
        self.assertIs(self.c.portal_clients[self.sid], client)
        self.notice.async_create.assert_not_called()

    async def test_http_expiry_rebind_and_duplicate_suppression(self):
        import base64
        schema = importlib.import_module("_aqp_coordinator.aqp_schema")
        calls = []
        raw = b"%PDF-1.6\n%%EOF"
        responses = {
            schema.SUPPLIES: [{"AQP_Numero_Contratto__c": "00123", "Account": {
                "Parent": {"Id": "parent", "AQP_Business_Partner__c": "partner"},
                "AQP_Conto_Contrattuale__c": "account"}}],
            schema.HISTORY: {"response": [{"T_EC_ITEMS": [{"XBLNR": "600000"}]}]},
            schema.PDF: {"file": base64.b64encode(raw).decode()},
        }

        async def handler(request):
            body = await request.json()
            method = body["method"]
            calls.append(method)
            if len(calls) == 1:
                return web.Response(status=401)
            return web.json_response({"returnValue": responses[method]})

        async def authorize():
            return ClientSession()

        def client():
            mapping = schema.BillingSchema(["test"], dict.fromkeys(responses, "@udd/test"))
            return self.aqp.MyAQP(self.aqp.Access(authorize), mapping, ["00123"])

        app = web.Application()
        app.router.add_post("/execute", handler)
        c = self.c
        c.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn,*args: fn(*args))
        record = dict(provider="aqp", utility="water", contract_id="00123", number="600000")
        async with TestServer(app) as server:
            with patch.object(self.aqp, "ENDPOINT", str(server.make_url("/execute"))), \
                 patch.object(self.module.portals, "parse_pdf", return_value=record), \
                 patch.object(self.module.intake, "reconcile") as reconcile:
                c.portal_clients[self.sid] = client()
                await self.poll()
                self.assertEqual(calls, [schema.SUPPLIES])
                self.notice.async_create.assert_called_once()
                fresh = client()
                await c.bind_portal(self.sid, "private", fresh)
                try:
                    choices = {"water": (await fresh.discover())[0]}
                    await c.select_aqp(self.sid, fresh, choices, ["water"], True)
                    await self.poll()
                    await self.poll()
                    self.assertEqual(calls.count(schema.PDF), 1)
                    self.assertEqual(calls.count(schema.HISTORY), 2)
                    reconcile.assert_called_once()
                    self.assertEqual(len(c.db["seen"]), 2)
                    self.assertEqual(c.db["source_health"][self.sid]["state"], "ok")
                    self.notice.async_dismiss.assert_called_once()
                finally:
                    await c.close_aqp_clients()

    async def test_local_worker_handoff(self):
        import hashlib
        import time
        from tempfile import TemporaryDirectory
        manager = importlib.import_module("_aqp_coordinator.aqp_manager")
        c = self.c
        c.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn,*args: fn(*args))
        record = dict(provider="aqp", utility="water", contract_id="00123", number="600000")
        key = manager.fingerprint(record["contract_id"])
        with TemporaryDirectory() as tmp, patch.object(self.module.intake, "reconcile") as reconcile, \
                patch("_aqp_coordinator.parsers.parse_pdf", return_value=record):
            c.inbox = Path(tmp)
            self.assertEqual(await c.aqp_connection(), ("waiting_worker", []))
            def report(state):
                manager.save_json(c.aqp_directory / "connection.json",
                                  dict(checked=time.time(), available=[key], state=state))
            report("waiting_selection")
            await c.configure_aqp_http(["water"])
            source = c.db["sources"]["aqp_http"]
            raw = b"%PDF-test\n%%EOF"
            uid = hashlib.sha256(raw).hexdigest()
            manager.write_private(c.aqp_directory / f"{key}-{uid}.pdf", raw)
            report("ok")
            for _ in range(2):
                await c.poll("aqp_http", source)
            reconcile.assert_called_once()
            self.assertIn("aqp_http:" + uid, c.db["seen"])
            report("auth_required")
            for _ in range(2):
                await c.poll("aqp_http", source)
            self.notice.async_create.assert_called_once()
            self.notice.async_dismiss.reset_mock()
            report("ok")
            await c.poll("aqp_http", source)
            self.notice.async_dismiss.assert_called_once()
            await c.configure_aqp_http([])
            self.assertFalse(c.db["sources"]["aqp_http"]["active"])

    async def test_edison_keeps_first_auth_reason_until_success(self):
        edison = importlib.import_module("_aqp_coordinator.edison_portal")
        c = self.c
        sid = "edison_test"
        source = dict(kind="portal", provider="edison", selected=[], active=True, name="Test")
        c.db["sources"][sid] = source
        c.db["source_health"][sid] = {"last_success": "prior"}
        fresh = types.SimpleNamespace(secret={}, renewed=False)
        rejected = types.SimpleNamespace(secret={}, renewed=True)
        rejected.bills = Mock(side_effect=edison.EdisonAuthError("refresh_400"))
        async def nothing():
            for bill in ():
                yield bill
        fresh.bills = nothing
        c._edison_client = AsyncMock(side_effect=[rejected, None, fresh])
        c.edison_store = Mock(return_value=AsyncMock())
        await c.poll(sid, source)
        health = c.db["source_health"][sid]
        self.assertEqual(health["auth_reason"], "refresh_400")
        await c.poll(sid, source)
        again = c.db["source_health"][sid]
        self.assertEqual(again["auth_reason"], "refresh_400")
        self.assertEqual(again["auth_detected_at"], health["auth_detected_at"])
        self.assertEqual(again["last_success"], "prior")
        await c.poll(sid, source)
        self.assertNotIn("auth_reason", c.db["source_health"][sid])
