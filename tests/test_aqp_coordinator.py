"""Exercise the actual coordinator with isolated Home Assistant dependencies."""
import asyncio
from datetime import datetime, timezone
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
        self.module.dt_util.now.return_value = datetime(2026, 12, 19, 11, 0, tzinfo=timezone.utc)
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

    async def test_daily_multi_profile_and_guard(self):
        import uuid
        providers = importlib.import_module("_aqp_coordinator.providers")
        wind = importlib.import_module("_aqp_coordinator.windtre_portal")
        c = self.c
        original = "windtre_native"
        second = original + "_" + uuid.uuid4().hex
        self.assertTrue(providers.is_windtre(second))
        self.assertFalse(providers.is_windtre(original + "_invalid"))
        c.db["sources"][original] = dict(kind="portal", provider="windtre", selected=["one"])
        store = AsyncMock()
        c.windtre_store = Mock(return_value=store)
        with patch.object(wind, "link_points", return_value=["one"]):
            with self.assertRaises(ValueError):
                await c.configure_windtre("sample", sid=second)
        c.windtre_store.assert_called_once_with(second)
        store.async_save.assert_not_awaited()
        self.assertNotIn(second, c.db["sources"])
        for sid, provider in [(second,"windtre"), ("edison_1","edison"), ("aqp_native","aqp")]:
            source = dict(kind="portal", provider=provider, selected=["one"])
            c.db["source_health"][sid] = dict(state="ok", last_attempt=datetime.now(timezone.utc).isoformat())
            self.assertFalse(c._due(sid, source))
        self.assertTrue(c._due("mail", dict(kind="imap", provider="windtre")))

    async def test_maintenance_does_not_scan(self):
        native = importlib.import_module("_aqp_coordinator.aqp_native")
        c = self.c
        c.db["source_health"]["aqp_native"] = dict(last_attempt="unchanged")
        store = AsyncMock()
        c.aqp_native_store = Mock(return_value=store)
        c.commit = AsyncMock()
        grant = AsyncMock()
        with patch.object(native, "authorize", return_value=grant) as open_session:
            store.async_load.return_value = {"maintain": False}
            await c._maintain_aqp("aqp_native")
            open_session.assert_not_awaited()
            store.async_load.return_value = {"maintain": True}
            await c._maintain_aqp("aqp_native")
            grant.session.close.assert_awaited_once()
            self.assertEqual(c.commit.call_args.args[0]["source_health"]["aqp_native"]["last_attempt"], "unchanged")

    def test_forecast_snapshot(self):
        f = importlib.import_module("_aqp_coordinator.forecast")
        db = dict(forecast_meters={"s":dict(entity="sensor.test", unit="kWh", partial_until="2026-03", samples={})},
                  supplies={"s":dict(active=True)}, invoices={})
        for i, days in enumerate([31,28,31,30],1):
            db["invoices"][i] = dict(status="approved", supply_id="s", consumption=i*10,
                consumption_unit="kWh", amount_cents=1000+i*200, period_start=f"2026-0{i}-01",
                period_end=f"2026-0{i}-{days}")
        h = Mock()
        meter = h.states.get.return_value
        meter.attributes = dict(unit_of_measurement="kWh")
        meter.state = "20"
        now = datetime(2026,4,16)
        data = f.forecasts(db,h,now,capture=True)["s"]
        self.assertEqual((data["fixed"],data["rate"],data["snapshot"]), (1000,20,1800))
        meter.state = "30"
        self.assertEqual(f.forecasts(db,h,now,capture=True)["s"]["snapshot"],1800)
        self.assertEqual(f.forecasts(db,h,datetime(2026,5,3))["s"]["checks"][0]["actual"],1800)

    async def test_daily_windtre_and_explicit_sync(self):
        from datetime import timedelta
        c = self.c
        sid = "windtre_native"
        source = c.db["sources"][sid] = dict(kind="portal", provider="windtre", active=True)
        c.exporter = Mock()
        c.poll = AsyncMock()
        c.commit = AsyncMock()
        now = datetime.now(timezone.utc)
        self.assertTrue(c._due(sid, source))
        health = c.db["source_health"][sid] = dict(state="ok", last_attempt=now.isoformat())
        await c._async_update_data()
        c.poll.assert_awaited_once_with(self.sid, c.db["sources"][self.sid])
        c.poll.reset_mock()
        await c.sync_source(sid)
        c.poll.assert_awaited_once_with(sid, source)
        c.poll.reset_mock()
        await c.sync_source()
        c.poll.assert_any_await(sid, source)
        health.update(state="error", last_attempt=(now - timedelta(hours=23, minutes=59)).isoformat())
        self.assertFalse(c._due(sid, source))
        health["last_attempt"] = (now - timedelta(days=1)).isoformat()
        self.assertTrue(c._due(sid, source))
        health["state"] = "auth_required"
        self.assertFalse(c._due(sid, source))
        source["active"] = False
        c.poll.reset_mock()
        await c.sync_source(sid)
        c.poll.assert_not_awaited()

    async def test_windtre_pause_keeps_mail_and_documents(self):
        c = self.c
        sid = "windtre_native"
        c.db["sources"] = {
            sid: dict(kind="portal", provider="windtre", active=True, selected=["electricity", "gas"]),
            "legacy": dict(active=True, name="Primary mailbox"),
        }
        c.db["supplies"] = {key: dict(provider="windtre", active=True, utility=key)
                            for key in ("electricity", "gas")}
        c.db["source_health"][sid] = dict(state="error", sync_reason="gateway_failed")
        c.exporter = Mock()
        c.poll = AsyncMock()
        c.connection_issue = Mock()
        await c.set_source_active(sid, False)
        c.connection_issue.assert_called_once_with(sid, False)
        self.assertEqual(c.db["source_health"][sid]["state"], "paused")
        for check in (c._async_update_data, c.sync_source):
            await check()
            c.poll.assert_awaited_once_with("legacy", c.db["sources"]["legacy"])
            c.poll.reset_mock()
        await c.sync_source(sid)
        c.poll.assert_not_awaited()
        self.assertTrue(all(s["active"] for s in c.db["supplies"].values()))
        self.assertEqual(c.db["invoices"]["old"]["document"], "saved.pdf")
        await c.set_source_active(sid, True)
        self.assertEqual(c.db["sources"][sid]["selected"], ["electricity", "gas"])
        self.assertEqual(c.db["source_health"][sid]["state"], "not_checked")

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

    async def test_native_scope_restart_and_expiry(self):
        import json
        n = importlib.import_module("_aqp_coordinator.aqp_native")
        classes = {k: "@udd/demo" for k in (n.SUPPLIES, n.HISTORY, n.PDF)}
        values = dict(mapping=json.dumps(dict(accounts=["fake"], classes=classes)),
                      session="fake-session-string", csrf="fake-csrf")
        secret = n.credentials(values)
        with self.assertRaises(ValueError):
            n.credentials(dict(values, session="bad\r\nheader: bad"))
        c, store = self.c, AsyncMock()
        c.aqp_native_store = Mock(return_value=store)
        store.async_load.return_value = None
        choices = {"water": self.aqp.Supply("00123", None)}
        with self.assertRaises(ValueError):
            await c.configure_native(secret, choices, ["water"], False)
        store.async_save.assert_not_awaited()
        await c.configure_native(secret, choices, ["water"], True)
        self.assertNotIn("fake-", repr(c.db))
        with self.assertRaises(ValueError):
            await c.configure_native(secret, choices, ["water"], True, sid="aqp_native_" + "a"*32)
        await c.set_source_active(n.SOURCE, False)
        self.assertFalse(c.db["sources"][n.SOURCE]["active"])
        await c.set_source_active(n.SOURCE, True)
        self.assertTrue(c.db["sources"][n.SOURCE]["active"])
        store.async_load.return_value = store.async_save.await_args.args[0]
        source = c.db["sources"][n.SOURCE]
        async def poll():
            await c.poll(n.SOURCE, source)
            return c.db["source_health"][n.SOURCE]["state"]
        with patch.object(n, "_session_remaining", new_callable=AsyncMock) as timer, \
                patch.object(n.Access, "_read_once", new_callable=AsyncMock) as read:
            timer.return_value = 7100
            supplies = [{"AQP_Numero_Contratto__c": "00123", "Account": {
                "Parent": {"Id": "owner", "AQP_Business_Partner__c": "BP"},
                "AQP_Conto_Contrattuale__c": "CA"}}]
            read.side_effect = [supplies, {"response": [{"T_EC_ITEMS": []}]}]
            self.assertEqual(await poll(), "ok")
            self.assertFalse(c.portal_clients)
            c.db["supplies"]["water"]["contract_id"] = "999"
            self.assertEqual(await poll(), "error")
            timer.assert_awaited_once()
            c.db["supplies"]["water"]["contract_id"] = "00123"
            timer.side_effect = OSError("transient")
            self.assertEqual(await poll(), "error")
            store.async_save.assert_awaited_once()
            timer.side_effect = n.ReauthenticationRequired()
            self.assertEqual(await poll(), "auth_required")
            store.async_load.return_value = store.async_save.await_args.args[0]
            self.assertEqual(set(store.async_load.return_value), {"accounts", "classes"})
            self.assertEqual(await poll(), "auth_required")
            self.notice.async_create.assert_called_once()
            self.assertEqual(timer.await_count, 3)
        await c.configure_native(None)
        store.async_remove.assert_awaited_once()
        self.assertIn("old", c.db["invoices"])

    async def test_native_renewal_must_be_confirmed(self):
        n = importlib.import_module("_aqp_coordinator.aqp_native")
        secret = dict(accounts=["fake"], classes={}, session="fake", csrf="fake", maintain=True)
        for times, success in [([3000, 7100, 7099], True), ([3000, 7100, 2999], False)]:
            with patch.object(n, "_session_remaining", side_effect=times) as timer, \
                    patch.object(n.Access, "_read_once", return_value=True):
                async with n.client(secret).access as access:
                    if success:
                        self.assertTrue(await access.check_authenticated())
                    else:
                        with self.assertRaises(RuntimeError):
                            await access.check_authenticated()
                self.assertEqual(timer.await_count, 3)
                self.assertTrue(timer.await_args_list[1].kwargs["renew"])
                self.assertTrue(timer.await_args.args[0].closed)

    async def test_native_mapping_ignores_headers_and_rejects_mixed_accounts(self):
        import json
        from tools.aqp_mapping import mapping, METHODS
        def entry(method, account):
            body = dict(method=method, classname="@udd/demo", params={"accountId": [account]})
            return dict(request=dict(method="POST", url=self.aqp.ENDPOINT,
                headers=[dict(name="Cookie", value="never-copy")],
                postData=dict(text=json.dumps(body))), response={"status": 200})
        entries = [entry(k, "example") for k in METHODS]
        self.assertEqual(mapping(entries), dict(accounts=["example"],
            classes={k: "@udd/demo" for k in METHODS}))
        with self.assertRaises(ValueError):
            mapping(entries + [entry(METHODS[0], "other")])
