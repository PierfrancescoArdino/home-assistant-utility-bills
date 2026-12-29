"""Offline renewal checks. No portal connections or real account data."""
from datetime import date
from http.cookies import SimpleCookie
import json
from pathlib import Path
import sys
import types
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

package = types.ModuleType("energy_fixture")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
sys.modules[package.__name__] = package
from energy_fixture import windtre_renewal as r, providers, windtre_portal

ACCOUNT = dict(capabilities=["ENERGY_W3"], customers=[{"id": "10"}],
               telcoAsset={"contracts": [{"id": "12", "customerId": "10"}]},
               energyAssetW3=[{"customerId": "11"}])
UID = "00000000-0000-4000-8000-000000000001"
LINK = r.ORIGIN + "/ac/bollette.sso?token=sample&uuid=" + UID + "&source=web"
HANDOFF = dict(token="sample", id=UID, redirectUrl=LINK)
REPLY = dict(token_type="Bearer", expires_in=3599, access_token="synthetic", refresh_token="replacement")


def response(data):
    async def stream(size):
        yield json.dumps({"status": "OK", "data": data}).encode()
    ctx = MagicMock()
    ctx.__aenter__.return_value = MagicMock(status=200, content=MagicMock(iter_chunked=stream))
    return ctx


class EnergySession(IsolatedAsyncioTestCase):
    def test_bulk_check_defers_only_protected_wind_accounts(self):
        step = dict(redirect="other_host", dns_suffix="perfdrive.com")
        health = dict(state="error", last_scan=dict(gateway=[{}, step]))
        for sid in ("windtre_native", "windtre_native_" + "a" * 32):
            self.assertTrue(providers.defer_bulk_check(sid, health))
            self.assertFalse(providers.defer_bulk_check(sid, dict(health, state="ok")))
            self.assertFalse(providers.defer_bulk_check(sid, {"state": "error"}))
        self.assertFalse(providers.defer_bulk_check("legacy", health))
        step["dns_suffix"] = "example.org"
        self.assertFalse(providers.defer_bulk_check("windtre_native", health))


    def setUp(self):
        self.secret = dict(token="old", authorization="synthetic", points=[["gas", "point"]],
                           oauth={"refresh_token": "initial"})
        self.store = AsyncMock()
        self.store.async_load.return_value = self.secret

    def test_account_boundaries(self):
        self.assertEqual(r.account_link(ACCOUNT), ("10", {"contractId": "12", "customerId": "11"}))
        for bad in [dict(ACCOUNT, customers=[]), dict(ACCOUNT, capabilities=[]),
                    dict(ACCOUNT, energyAssetW3=[{"customerId": "11"}, {"customerId": "12"}])]:
            with self.assertRaises(r.oauth.AuthorizationRequired):
                r.account_link(bad)
        for link in (LINK + "&other=x", LINK.replace(".it/", ".it.invalid/"),
                     LINK.replace("sample", "mismatch"), LINK.replace("https:", "http:")):
            with self.assertRaises(r.oauth.AuthorizationRequired):
                r.checked_link(dict(HANDOFF, redirectUrl=link))

    def test_redirect_categories(self):
        for location, expected in [
            (None, "missing"), ("/login?secret=x", "sign_in"), ("?private=y", "same_path"),
            ("//ac.windtre.it/dashboard", "customer_area"), ("https://oa.windtre.it/", "sign_in"),
            ("https://my.windtrelucegas.it/ac/bollette.sso", "energy"),
            ("https://ac.windtre.it.invalid/login", "other_host"), ("https://[", "invalid"),
            ("https://user@ac.windtre.it", "invalid"), ("http://ac.windtre.it", "non_https"),
            ("/other?next=/login", "gateway"), ("https://www.windtre.it/", "website")]:
            self.assertEqual(r.redirect_category(location, r.ACCOUNT), expected)

    def test_external_redirect_privacy(self):
        for location in ("https://127.0.0.1/x", "https://[::1]/", "https://local/",
                         "https://xn--example.org/", "https://bad%20host.example.org/"):
            self.assertNotIn("dns_suffix", r.redirect_summary(location, r.ACCOUNT))
        self.assertEqual(r.redirect_summary("https://user@secret.example.org/", r.ACCOUNT),
                         {"redirect": "invalid"})
        self.assertEqual(r.redirect_summary("//private.example.org/path?next=/login", r.ACCOUNT),
                         {"redirect": "other_host", "dns_suffix": "example.org"})

    async def test_external_redirect_no_follow(self):
        client = MagicMock()
        client.get.return_value.__aenter__.return_value = MagicMock(
            status=302, headers={"Location": "https://private.example.org/challenge/private?secret=x#private"})
        trace = []
        with self.assertRaises(r.oauth.ServiceUnavailable):
            await r.gateway(client, "private", diagnostics=trace)
        client.get.assert_called_once()
        self.assertFalse(client.get.call_args.kwargs["allow_redirects"])
        self.assertEqual(trace, [{"stage": "account", "http": 302, "result": "http_error",
                                  "redirect": "other_host", "dns_suffix": "example.org",
                                  "purpose": "challenge"}])

    async def test_no_follow_or_location_disclosure(self):
        for account, stage in [(None, "account"), (ACCOUNT, "W3_ENERGY_BILLS")]:
            client = MagicMock()
            request = client.get if account is None else client.post
            request.return_value.__aenter__.return_value = MagicMock(
                status=302, headers={"Location":"/login?secret=private#hidden", "Set-Cookie":"private"})
            trace = []
            with self.assertRaises(r.oauth.ServiceUnavailable):
                await r.gateway(client, "private", account, diagnostics=trace)
            request.assert_called_once()
            self.assertFalse(request.call_args.kwargs["allow_redirects"])
            self.assertEqual(trace, [{"stage":stage, "http":302, "result":"http_error", "redirect":"sign_in"}])

    async def test_gateway_diagnostics(self):
        client = MagicMock()
        client.get.return_value = response(ACCOUNT)
        client.post.return_value = response(HANDOFF)
        client.post.return_value.__aenter__.return_value.status = 502
        trace = []
        with patch.object(r.aiohttp, "ClientSession") as factory:
            factory.return_value.__aenter__.return_value = client
            with self.assertRaises(r.oauth.ServiceUnavailable):
                await r.energy_session("synthetic", diagnostics=trace)
        self.assertEqual(trace, [{"stage":"account", "http":200, "result":"ok"},
                                 {"stage":"W3_ENERGY_BILLS", "http":502, "result":"http_error"}])

    async def test_gateway_redacts_body(self):
        client = MagicMock()
        client.get.return_value = response(ACCOUNT)
        for raw, cause in [(b"private", "invalid_json"), (b'{"status":"private"}', "status_not_ok"),
                           (b'{"status":"OK","errorCodes":["private"]}', "error_codes"),
                           (b'{"status":"OK","data":"private"}', "missing_data")]:
            async def stream(size):
                yield raw
            client.get.return_value.__aenter__.return_value.content.iter_chunked = stream
            trace = []
            with self.assertRaises(r.oauth.ServiceUnavailable):
                await r.gateway(client, "synthetic", diagnostics=trace)
            self.assertEqual(trace, [{"stage":"account", "http":200, "result":cause}])

    async def test_isolated_headers_and_redirect(self):
        client = MagicMock()
        redirect = MagicMock()
        redirect.__aenter__.return_value = MagicMock(
            status=302, headers={"Location": r.ORIGIN + r.DESTINATION},
            cookies=SimpleCookie("mToken=example; Path=/; Secure"))
        client.get.side_effect = [response(ACCOUNT), redirect]
        client.post.return_value = response(HANDOFF)
        with patch.object(r.aiohttp, "ClientSession") as factory:
            factory.return_value.__aenter__.return_value = client
            self.assertEqual(await r.energy_session("synthetic"), "example")
        client.get.assert_called_with(LINK, allow_redirects=False)
        self.assertEqual(client.post.call_args.kwargs["headers"]["Customer-Id"], "10")
        self.assertEqual(client.post.call_args.kwargs["json"]["customerId"], "11")
        self.assertFalse(client.post.call_args.kwargs["allow_redirects"])

    async def test_rotation_persisted_before_failed_handoff(self):
        with patch.object(r.oauth, "exchange", return_value=REPLY) as exchange, \
                patch.object(r, "energy_session", side_effect=r.oauth.ServiceUnavailable):
            for _ in range(2):
                with self.assertRaises(r.oauth.ServiceUnavailable):
                    await r.renew(self.store, self.secret)
            exchange.assert_awaited_once_with("initial")
        saved = self.store.async_save.call_args.args[0]
        self.assertEqual(saved["oauth"]["refresh_token"], "replacement")
        self.assertEqual(saved["token"], "old")
        self.assertEqual(saved["points"], self.secret["points"])

    async def test_protection_after_refresh_and_cache_hit(self):
        client = MagicMock()
        client.get.return_value.__aenter__.return_value = MagicMock(
            status=302, headers={"Location": "https://validate.perfdrive.com/?private=hidden"})
        coordinator = MagicMock()
        coordinator.windtre_store.return_value = self.store
        denial = r.billing.BillingError("authorization_required")
        with patch.dict(sys.modules, {"homeassistant.util": MagicMock()}), \
                patch.object(windtre_portal, "sync", side_effect=denial) as sync, \
                patch.object(r.oauth, "exchange", return_value=REPLY) as exchange, \
                patch.object(r.aiohttp, "ClientSession") as factory:
            factory.return_value.__aenter__.return_value = client
            for source in ("refreshed", "cached"):
                scan = await providers.scan_windtre(coordinator, windtre_portal.SID, {})
                self.assertEqual((scan.state, scan.sync_reason), ("error", "portal_protected"))
                self.assertIsNone(scan.last_renewal)
                self.assertIsNone(scan.auth_reason)
                self.assertEqual(scan.stats["gateway"], [
                    {"stage": "oauth", "result": source},
                    {"stage": "account", "http": 302, "result": "http_error",
                     "redirect": "other_host", "dns_suffix": "perfdrive.com"},
                ])
                self.assertTrue(providers.defer_bulk_check(
                    windtre_portal.SID, {"state": scan.state, "last_scan": scan.stats}))
            exchange.assert_awaited_once()
            self.assertEqual(sync.await_count, 2)
            self.assertEqual(client.get.call_count, 2)
            client.post.assert_not_called()
            for call in client.get.call_args_list:
                self.assertEqual(call.args, (r.ACCOUNT,))
                self.assertFalse(call.kwargs["allow_redirects"])

    async def test_protected_energy_redirect_never_requests_a_new_login(self):
        client = MagicMock()
        redirect = MagicMock()
        redirect.__aenter__.return_value = MagicMock(
            status=302, headers={"Location": "https://validate.perfdrive.com/?private=hidden"},
            cookies=SimpleCookie("mToken=hidden; Path=/; Secure"))
        client.get.side_effect = [response(ACCOUNT), redirect]
        client.post.return_value = response(HANDOFF)
        trace = []
        with patch.object(r.aiohttp, "ClientSession") as factory:
            factory.return_value.__aenter__.return_value = client
            with self.assertRaisesRegex(r.oauth.ServiceUnavailable, "^portal_protected$"):
                await r.energy_session("synthetic", diagnostics=trace)
        self.assertEqual(client.get.call_count, 2)
        self.assertEqual(trace[-1], {"stage": "energy_sso", "result": "http_error",
                                    "http": 302, "redirect": "other_host", "dns_suffix": "perfdrive.com"})
        self.assertNotIn("hidden", json.dumps(trace))

    async def test_handoff_does_not_follow_protected_redirect(self):
        client = MagicMock()
        client.post.return_value.__aenter__.return_value = MagicMock(
            status=302, headers={"Location": "https://validate.perfdrive.com/"})
        trace = []
        with self.assertRaisesRegex(r.oauth.ServiceUnavailable, "^portal_protected$"):
            await r.gateway(client, "synthetic", ACCOUNT, diagnostics=trace)
        self.assertEqual(trace[0]["stage"], "W3_ENERGY_BILLS")
        client.post.assert_called_once()
        client.get.assert_not_called()

    async def test_successful_scan_keeps_the_renewal_trace(self):
        coordinator = MagicMock()
        coordinator.windtre_store.return_value = self.store
        async def scan_bills(coordinator, source, secret, today, stats, *, sid):
            stats.clear()  # portals.pull starts each scan with new counters
            if secret["token"] == "old":
                raise r.billing.BillingError("authorization_required")
            stats["rows"] = 2

        with patch.dict(sys.modules, {"homeassistant.util": MagicMock()}), \
                patch.object(windtre_portal, "sync", side_effect=scan_bills), \
                patch.object(r.oauth, "exchange", return_value=REPLY), \
                patch.object(r, "energy_session", return_value="renewed"), \
                patch.object(r, "discover", return_value=[("gas", "point")]):
            scan = await providers.scan_windtre(coordinator, windtre_portal.SID, {})
        self.assertEqual(scan.state, "ok")
        self.assertTrue(scan.last_renewal)
        self.assertEqual(scan.stats, {"rows": 2, "gateway": [{"stage": "oauth", "result": "refreshed"}]})

    async def test_mismatch_never_commits_energy_session(self):
        with patch.object(r.oauth, "exchange", return_value=REPLY), \
                patch.object(r, "energy_session", return_value="renewed"), \
                patch.object(r, "discover", return_value=[("gas", "different")]):
            with self.assertRaises(r.oauth.AuthorizationRequired):
                await r.renew(self.store, self.secret)
        self.assertEqual(self.store.async_save.call_args.args[0]["token"], "old")

    def test_existing_auth_failure_is_not_guessed(self):
        self.assertEqual(providers.previous_wind_failure(None), "credentials_missing")
        self.assertEqual(providers.previous_wind_failure(self.secret), "stage_unknown")
        self.secret["oauth"] = {"renewal_pending": True}
        self.assertEqual(providers.previous_wind_failure(self.secret), "renewal_unconfirmed")

    async def test_safe_reason(self):
        c = MagicMock()
        c.windtre_store.return_value = self.store
        with patch.dict(sys.modules, {"homeassistant.util": MagicMock()}), \
                patch.object(windtre_portal, "sync", side_effect=r.billing.BillingError("authorization_required")), \
                patch.object(r, "renew") as renew:
            for reason, expected in [("account_denied", "account_denied"), ("private text", "stage_unknown")]:
                renew.side_effect = r.oauth.AuthorizationRequired(reason)
                scan = await providers.scan_windtre(c, windtre_portal.SID, {})
                self.assertEqual(scan.auth_reason, expected)

    async def test_retry_once(self):
        coordinator = MagicMock()
        coordinator.windtre_store.return_value = self.store
        dt = MagicMock()
        dt.now.return_value.date.return_value = date(2026, 12, 21)
        with patch.dict(sys.modules, {"homeassistant.util": types.SimpleNamespace(dt=dt)}), \
                patch.object(r.oauth, "exchange", return_value=REPLY), \
                patch.object(r, "energy_session", return_value="renewed"), \
                patch.object(r, "discover", return_value=[("gas", "point")]), \
                patch.object(windtre_portal, "sync") as sync:
            denied = r.billing.BillingError("authorization_required")
            sync.side_effect = [denied, None]
            scan = await providers.scan_windtre(coordinator, windtre_portal.SID, {})
            self.assertEqual(scan.state, "ok")
            self.assertTrue(scan.last_renewal)
            self.assertEqual(sync.call_args.args[2]["token"], "renewed")
            sync.reset_mock()
            sync.side_effect = [denied, denied]
            scan = await providers.scan_windtre(coordinator, windtre_portal.SID, {})
            self.assertEqual(scan.state, "auth_required")
            self.assertEqual(sync.await_count, 2)
            sync.reset_mock()
            sync.side_effect = r.billing.BillingError("rate_limited")
            scan = await providers.scan_windtre(coordinator, windtre_portal.SID, {})
            self.assertEqual(scan.sync_reason, "rate_limited")
            sync.assert_awaited_once()
