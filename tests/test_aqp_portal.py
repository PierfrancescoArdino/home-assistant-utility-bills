"""Offline portal tests. Load the package without Home Assistant startup."""
import base64
import json
from pathlib import Path
import sys
import types
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

package = types.ModuleType("_aqp_test")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
sys.modules[package.__name__] = package
from _aqp_test import aqp_portal as aqp, portals

PDF = b"%PDF-1.7\nSynthetic\n%%EOF"
CONTENT = base64.b64encode(PDF).decode()
BILL = portals.RemoteBill("123456", "water", "000126", "doc1", supplier_paid=True)


class Response:
    content_type = "application/json"

    def __init__(self, value=None, status=200):
        self.status = status
        self.content = self
        self.raw = json.dumps({"returnValue": value}).encode()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def iter_chunked(self, size):
        yield self.raw[:5]
        yield self.raw[5:]


def client(*responses, selected=("123456",)):
    session = Mock(closed=False, close=AsyncMock())
    session.post.side_effect = responses
    authorize = AsyncMock(return_value=session)
    schema = Mock()
    schema.supplies.return_value = [aqp.Supply("123456", True), aqp.Supply("654321", False)]
    schema.page.return_value = ([BILL], None)
    return aqp.MyAQP(aqp.Access(authorize), schema, selected), session, authorize


class TestPortal(IsolatedAsyncioTestCase):
    async def test_pull_and_validate(self):
        portal, session, authorize = client(Response([]), Response([]),
                                             Response(json.dumps({"data": CONTENT})), Response([]))
        portal.schema.page.side_effect = [([BILL], "second"), ([BILL], None)]
        parsed = dict(provider="aqp", utility="water", contract_id="123456", number="126")
        with patch.object(portals, "parse_pdf", return_value=parsed):
            items = [item async for item in portals.pull(portal, set())]
        self.assertEqual(len(items), 1)
        uid, record, pdf = items[0]
        self.assertEqual(pdf, PDF)
        self.assertTrue(record["portal_paid_at_import"])
        self.assertNotIn("reimbursed", record)
        portal.schema.bills_request.assert_called_with("123456", "second")
        self.assertEqual(session.post.call_count, 4)
        authorize.assert_awaited_once()
        for call in session.post.call_args_list:
            self.assertEqual(call.args, (aqp.ENDPOINT,))
            self.assertFalse(call.kwargs["allow_redirects"])
        await portal.access.close()
        session.close.assert_awaited_once()
        again, session, _ = client(Response([]), Response([]))
        self.assertEqual([x async for x in portals.pull(again, {uid})], [])
        self.assertEqual(session.post.call_count, 2)

    async def test_no_selection(self):
        portal, _, authorize = client(selected=())
        self.assertEqual([item async for item in portal.bills()], [])
        authorize.assert_not_awaited()

    async def test_explicit_closed_supply(self):
        portal, _, _ = client(Response([]), Response([]), selected=("654321",))
        portal.schema.page.return_value = ([], None)
        self.assertEqual([item async for item in portal.bills()], [])
        portal.schema.bills_request.assert_called_once_with("654321", None)
        with self.assertRaises(aqp.ParseError):
            await portal.download(BILL, max_bytes=100)

    async def test_other_supply_stops_before_download(self):
        portal, session, _ = client(Response([]), Response([]), selected=("654321",))
        with self.assertRaises(aqp.ParseError):
            await anext(portal.bills())
        self.assertEqual(session.post.call_count, 2)

    async def test_expiry_blocks_further_calls(self):
        for status in (302, 401, 403):
            portal, session, _ = client(Response(status=status))
            for _ in range(2):
                with self.assertRaises(portals.ReauthenticationRequired):
                    await portal.discover()
            session.close.assert_awaited_once()
            session.post.assert_called_once()

    async def test_transient_error_does_not_invalidate(self):
        portal, _, _ = client(Response(status=503), Response([]))
        with self.assertRaises(aqp.ParseError):
            await portal.discover()
        self.assertEqual(len(await portal.discover()), 2)

    async def test_limits_and_response_shape(self):
        portal, _, _ = client(Response("a" * 100))
        with self.assertRaises(aqp.ParseError):
            await portal.access.read({}, 10)
        for raw in (b'{"success":false,"returnValue":[]}', b'{}', b'not-json'):
            with self.assertRaises(aqp.ParseError):
                aqp._result(raw)

    def test_pdf_limits(self):
        for value in ([], [CONTENT, CONTENT], "JVBERi0!", CONTENT[:-4]):
            with self.assertRaises(aqp.ParseError):
                aqp._document(value, 200)
        with self.assertRaises(aqp.ParseError):
            aqp._document(CONTENT, len(PDF) - 1)
        self.assertEqual(aqp._document("data:application/pdf;base64," + CONTENT, len(PDF)), PDF)

    async def test_pagination_loop(self):
        portal, _, _ = client(Response([]), Response([]), Response([]))
        portal.schema.page.return_value = ([], "same")
        with self.assertRaises(aqp.ParseError):
            await anext(portal.bills())

    async def test_real_http_session_replacement_is_serialized(self):
        import asyncio
        import aiohttp
        from aiohttp import web
        from aiohttp.test_utils import TestServer

        calls = []

        async def handler(request):
            calls.append(request.headers["X-Test-Generation"])
            if calls[-1] == "old":
                return web.Response(status=401)
            return web.json_response({"returnValue": [1]})

        app = web.Application()
        app.router.add_post("/read", handler)
        async with TestServer(app) as server:
            async def session(generation):
                return aiohttp.ClientSession(headers={"X-Test-Generation": generation})
            renew = AsyncMock(side_effect=lambda: None)
            async def replace():
                await renew()
                return await session("new")
            async with aqp.Access(lambda: session("old"), renew=replace) as access:
                with patch.object(aqp, "ENDPOINT", str(server.make_url("/read"))):
                    results = await asyncio.gather(access.read({}, 128), access.read({}, 128))
                self.assertEqual(results, [[1], [1]])
                self.assertTrue(access.renewed)
                renew.assert_awaited_once()
                self.assertEqual(calls, ["old", "new", "new"])

    async def test_failed_renewal_never_loops(self):
        for status in (401, 403, 302):
            initial = Mock(closed=False, close=AsyncMock(), post=Mock(return_value=Response(status=status)))
            replacement = Mock(closed=False, close=AsyncMock(), post=Mock(return_value=Response(status=401)))
            renew = AsyncMock(return_value=replacement)
            access = aqp.Access(AsyncMock(return_value=initial), renew=renew)
            for _ in range(2):
                with self.assertRaises(portals.ReauthenticationRequired):
                    await access.read({}, 128)
            self.assertFalse(access.renewed)
            self.assertEqual(renew.await_count, int(status == 401))
            initial.close.assert_awaited_once()
            if status == 401:
                replacement.close.assert_awaited_once()

    async def test_check_selected_supply_only(self):
        portal, session, _ = client(Response({"success": True}))
        report = await portal.check_access()
        self.assertEqual(report, {"state": "supply_access_verified", "supplies": 2,
                                  "selected": 1, "selected_active": 1,
                                  "selected_closed": 0, "selected_unknown": 0})
        session.post.assert_called_once()
        portal.schema.bills_request.assert_not_called()
        portal.schema.document_request.assert_not_called()

    async def test_check_requires_explicit_matching_selection(self):
        portal, _, authorize = client(selected=())
        self.assertEqual(await portal.check_access(), {"state": "selection_required"})
        authorize.assert_not_awaited()
        portal, _, _ = client(Response([]), selected=("444444",))
        self.assertEqual(await portal.check_access(), {"state": "selection_mismatch"})

    async def test_check_rejects_nested_errors_and_handoffs(self):
        for result, state in (({"success": False}, "invalid_response"),
                              ({"success": True, "redirectUrl": "private"}, "auth_required")):
            for body in (result, json.dumps(result)):
                portal, _, _ = client(Response(body))
                self.assertEqual(await portal.check_access(), {"state": state})
                portal.schema.supplies.assert_not_called()

    async def test_no_false_success_on_auth_denial_or_ambiguous_status(self):
        portal, _, _ = client(Response(status=401))
        self.assertEqual(await portal.check_access(), {"state": "auth_required"})
        portal, _, _ = client(Response([]))
        portal.schema.supplies.return_value = [aqp.Supply("123456", "false")]
        self.assertEqual(await portal.check_access(), {"state": "invalid_response"})


class TestAqpReconciliation(IsolatedAsyncioTestCase):
    def setUp(self):
        self.record = dict(provider="aqp", utility="water", number="000126",
                           contract_id="123456", amount_cents=6400, issued="2026-11-02",
                           due="2026-11-30", period_start="2026-09-01", period_end="2026-10-31")
        self.existing = dict(self.record, number="126", document="existing.pdf",
                             supply_id="water", property_id="rental", status="approved",
                             percent=50, share_cents=3200, reimbursed_cents=1000)
        self.db = {"invoices": {"legacy": self.existing}}
        self.write = Mock(side_effect=AssertionError("Existing document must not be overwritten"))

    async def test_repeat_pull_keeps_approval_document_and_reimbursement(self):
        portal, _, _ = client(Response([]), Response([]), Response(CONTENT))
        with patch.object(portals, "parse_pdf", return_value=self.record.copy()):
            items = [item async for item in portals.pull(portal, set())]
        self.assertEqual(len(items), 1)
        before = self.existing.copy()
        for _ in range(2):
            key = portals.store_bill(self.db, "aqp_account", items[0], self.write)
            self.assertEqual(key, "legacy")
        self.assertEqual(list(self.db["invoices"]), ["legacy"])
        self.assertEqual(self.existing, dict(before, source_refs=[
            {"source_id": "aqp_account", "uid": items[0][0]}]))
        self.write.assert_not_called()

    def test_conflicting_total_requires_review_without_changes(self):
        before = self.existing.copy()
        with self.assertRaises(ValueError):
            portals.store_bill(self.db, "aqp_account", ("uid", dict(self.record, amount_cents=6500), PDF),
                               self.write)
        self.assertEqual(self.existing, before)
        self.write.assert_not_called()

    def test_same_number_on_old_contract_does_not_match(self):
        from _aqp_test.registry import invoice_identity
        key, match = invoice_identity(self.db, dict(self.record, contract_id="654321"))
        self.assertIsNone(match)
        self.assertNotEqual(key, "legacy")


class TestAqpSetup(IsolatedAsyncioTestCase):
    def setUp(self):
        from _aqp_test import aqp_setup
        self.setup = aqp_setup
        self.db = {"supplies": {
            sid: dict(contract_id=contract, active=True, provider="aqp", utility="water")
            for sid, contract in [("home", "123456"), ("previous", "654321")]},
            "invoices": {}}
        self.remote = [aqp.Supply("123456", True), aqp.Supply("654321", False)]
        self.choices = self.setup.available(self.db, self.remote)

    def test_exact_and_rechecked_selection(self):
        select = self.setup.selected_contracts
        self.assertEqual(select(self.db, self.choices, ["home"]), {"123456"})
        with self.assertRaises(ValueError):
            select(self.db, self.choices, ["previous"])
        self.assertEqual(select(self.db, self.choices, ["previous"], True), {"654321"})
        self.db["supplies"]["home"]["active"] = False
        with self.assertRaises(ValueError):
            select(self.db, self.choices, ["home"], True)
        self.assertEqual(set(self.setup.available(self.db, self.remote)), {"previous"})

    def test_unknown_status_and_ambiguous_mappings(self):
        choices = self.setup.available(self.db, [aqp.Supply("123456", None)])
        with self.assertRaises(ValueError):
            self.setup.selected_contracts(self.db, choices, ["home"])
        self.db["supplies"]["duplicate"] = self.db["supplies"]["home"].copy()
        self.assertNotIn("home", self.setup.available(self.db, self.remote))

    async def test_unconfirmed_closure_stops_download(self):
        portal, _, _ = client(Response([]))
        portal.confirmed_history = frozenset()
        portal.schema.supplies.return_value = [aqp.Supply("123456", False)]
        with self.assertRaises(aqp.ParseError):
            await anext(portal.bills())
        portal.schema.bills_request.assert_not_called()

    def test_local_check_no_writes(self):
        from copy import deepcopy
        row = dict(number="123456", utility="water", provider="aqp", contract_id="123456",
                   amount_cents=500, supply_id="home", document="test.pdf", status="approved")
        self.db["invoices"]["row"] = row
        before = deepcopy(self.db)
        with patch.object(self.setup, "read_original", return_value=PDF), patch.object(
                self.setup, "parse_pdf", return_value=row.copy()):
            counts = self.setup.check_local(self.db, None, ["home", "previous"])
        self.assertEqual(counts, {"matched": "1", "missing": "1", "review": "0"})
        self.assertEqual(self.db, before)
        with patch.object(self.setup, "read_original", return_value=PDF), patch.object(
                self.setup, "parse_pdf", return_value=dict(row, contract_id="654321")):
            self.assertEqual(self.setup.check_local(self.db, None, ["home"])["review"], "1")
        self.assertEqual(self.db, before)


class TestDelegatedAccess(IsolatedAsyncioTestCase):
    def grant(self, expiry, account="account-a", status=200):
        session = Mock(closed=False, close=AsyncMock(), post=Mock(return_value=Response([1], status)))
        return aqp.DelegatedSession(session, account, expiry)

    async def test_preemptive_single_refresh_for_concurrent_requests(self):
        import asyncio
        old, fresh = self.grant(1050), self.grant(1500)
        renew = AsyncMock(return_value=fresh)
        async with aqp.Access(AsyncMock(return_value=old), renew=renew) as access:
            with patch.object(aqp.time, "time", return_value=1000):
                self.assertEqual(await access.read({}, 128), [1])
                renew.assert_not_awaited()
            with patch.object(aqp.time, "time", return_value=1020):
                results = await asyncio.gather(*(access.read({}, 128) for _ in range(3)))
                self.assertEqual(results, [[1]] * 3)
            renew.assert_awaited_once()
            old.session.post.assert_called_once()
            old.session.close.assert_awaited_once()
            self.assertEqual(fresh.session.post.call_count, 3)
        fresh.session.close.assert_awaited_once()

    async def test_reject_wrong_account_expired_or_unbound_replacement(self):
        for replacement in [self.grant(4e9, "account-b"), self.grant(1),
                            self.grant(float("nan")), self.grant(4e9).session]:
            old = self.grant(1)
            renew = AsyncMock(return_value=replacement)
            async with aqp.Access(AsyncMock(return_value=old), renew=renew) as access:
                for _ in range(2):
                    with self.assertRaises(portals.ReauthenticationRequired):
                        await access.read({}, 128)
            renew.assert_awaited_once()
            old.session.post.assert_not_called()
            session = replacement.session if isinstance(replacement, aqp.DelegatedSession) else replacement
            session.post.assert_not_called()
            session.close.assert_awaited_once()

    async def test_no_second_attempt_when_new_grant_is_denied(self):
        old = self.grant(1)
        fresh = self.grant(4e9, status=401)
        renew = AsyncMock(return_value=fresh)
        async with aqp.Access(AsyncMock(return_value=old), renew=renew) as access:
            with self.assertRaises(portals.ReauthenticationRequired):
                await access.read({}, 128)
        renew.assert_awaited_once()
        fresh.session.post.assert_called_once()

    async def test_expired_without_renewal(self):
        expired = self.grant(1)
        async with aqp.Access(AsyncMock(return_value=expired)) as access:
            with self.assertRaises(portals.ReauthenticationRequired):
                await access.read({}, 128)
        expired.session.post.assert_not_called()
        expired.session.close.assert_awaited_once()

    async def test_revocation_blocks_future_polling(self):
        expired = self.grant(1)
        renew = AsyncMock(side_effect=portals.ReauthenticationRequired("private"))
        async with aqp.Access(AsyncMock(return_value=expired), renew=renew) as access:
            for _ in range(2):
                with self.assertRaises(portals.ReauthenticationRequired) as error:
                    await access.read({}, 128)
                self.assertNotIn("private", str(error.exception))
        renew.assert_awaited_once()

    async def test_network_failure_does_not_revoke_authorization(self):
        expired, fresh = self.grant(1), self.grant(4e9)
        authorize = AsyncMock(side_effect=[expired, fresh])
        renew = AsyncMock(side_effect=OSError("private"))
        async with aqp.Access(authorize, renew=renew) as access:
            with self.assertRaisesRegex(RuntimeError, "^MyAQP unavailable$"):
                await access.read({}, 128)
            self.assertEqual(await access.read({}, 128), [1])
        renew.assert_awaited_once()


class TestSessionMaintenance(IsolatedAsyncioTestCase):
    @staticmethod
    def timer(seconds, status=200):
        response = Response(status=status)
        response.content_type = "text/plain"
        response.raw = b"while(1);\n" + json.dumps({"sp": max(0, seconds - 30),
                                                    "sr": seconds}).encode()
        return response

    def grant(self, *responses, expiry=4e9):
        session = Mock(closed=False, close=AsyncMock(),
                       post=Mock(return_value=Response([1])))
        session.get.side_effect = responses
        return aqp.DelegatedSession(session, "account-a", expiry)

    async def test_disabled_by_default(self):
        grant = self.grant()
        async with aqp.Access(AsyncMock(return_value=grant)) as access:
            self.assertEqual(await access.read({}, 128), [1])
            grant.session.get.assert_not_called()

    async def test_requires_delegated_grant(self):
        grant = self.grant()
        async with aqp.Access(AsyncMock(return_value=grant.session),
                              session_maintenance=True) as access:
            with self.assertRaises(portals.ReauthenticationRequired):
                await access.read({}, 128)
            grant.session.get.assert_not_called()
            grant.session.post.assert_not_called()

    async def test_check_throttled_and_renewal_confirmed_in_place(self):
        import asyncio
        grant = self.grant(self.timer(5000), self.timer(3600),
                           self.timer(7200), self.timer(7199))
        async with aqp.Access(AsyncMock(return_value=grant),
                              session_maintenance=True) as access:
            self.assertEqual(await access.read({}, 128), [1])
            self.assertEqual(await access.read({}, 128), [1])
            self.assertEqual(grant.session.get.call_count, 1)
            access._next_session_check = 0
            self.assertEqual(await asyncio.gather(*(access.read({}, 128) for _ in range(3))),
                             [[1], [1], [1]])
            self.assertEqual(grant.session.get.call_count, 4)
            self.assertEqual(access._expires_at, grant.expires_at)
            self.assertTrue(access.renewed)
            grant.session.close.assert_not_awaited()
            for index, call in enumerate(grant.session.get.call_args_list):
                self.assertEqual(call.args, (aqp.SESSION_ENDPOINT,))
                self.assertFalse(call.kwargs["allow_redirects"])
                params = call.kwargs["params"]
                self.assertTrue(params["buster"].isdigit())
                if index == 2:
                    self.assertEqual(params["updateTimedOutSession"], "true")
                else:
                    self.assertNotIn("updateTimedOutSession", params)

    async def test_denial_or_expired_timer_never_attempts_maintenance_renewal(self):
        for response in (self.timer(0), self.timer(5000, 401),
                         self.timer(5000, 403), self.timer(5000, 302)):
            grant = self.grant(response)
            async with aqp.Access(AsyncMock(return_value=grant),
                                  session_maintenance=True) as access:
                for _ in range(2):
                    with self.assertRaises(portals.ReauthenticationRequired):
                        await access.read({}, 128)
                grant.session.get.assert_called_once()
                grant.session.post.assert_not_called()

    async def test_expired_delegation_not_extended_by_idle_timer(self):
        grant = self.grant(expiry=1)
        async with aqp.Access(AsyncMock(return_value=grant),
                              session_maintenance=True) as access:
            with self.assertRaises(portals.ReauthenticationRequired):
                await access.read({}, 128)
            grant.session.get.assert_not_called()
            grant.session.post.assert_not_called()

    async def test_no_false_success_if_renewal_not_persistent(self):
        grant = self.grant(self.timer(3000), self.timer(7200), self.timer(2999))
        async with aqp.Access(AsyncMock(return_value=grant),
                              session_maintenance=True) as access:
            with self.assertRaisesRegex(RuntimeError, "renewal not confirmed"):
                await access.read({}, 128)
            self.assertFalse(access.renewed)
            self.assertEqual(grant.session.get.call_count, 3)
            grant.session.post.assert_not_called()
            grant.session.close.assert_not_awaited()

    async def test_malformed_and_oversized_timers(self):
        for raw in (b"not-json", b'while(1); {"sr":true}', b'{"sr":"7200"}',
                    b" " * (aqp.SESSION_RESPONSE_LIMIT + 1)):
            response = self.timer(5000)
            response.raw = raw
            grant = self.grant(response)
            async with aqp.Access(AsyncMock(return_value=grant),
                                  session_maintenance=True) as access:
                with self.assertRaises(aqp.ParseError):
                    await access.read({}, 128)
                grant.session.get.assert_called_once()
                grant.session.post.assert_not_called()

    async def test_transient_network_failure_recovers(self):
        grant = self.grant(OSError("private"), self.timer(5000))
        async with aqp.Access(AsyncMock(return_value=grant),
                              session_maintenance=True) as access:
            with self.assertRaisesRegex(RuntimeError, "^MyAQP unavailable$"):
                await access.read({}, 128)
            self.assertEqual(await access.read({}, 128), [1])
            grant.session.close.assert_not_awaited()
