"""Offline tests for the MyAQP authenticated HTTP diagnostic."""
import json
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock

from tools import aqp_http_probe as probe

portal = probe.portal


def response(raw, status=200, mime="application/json"):
    return Mock(status=status, headers={"content-type": mime}, body=Mock(return_value=raw))


def result(value):
    return response(json.dumps({"returnValue": value, "cacheable": False}).encode())


def timer(seconds):
    return response(b"while(1);\n" + json.dumps({"sr": seconds}).encode(), mime="text/plain")


def supplies_schema():
    return probe.BillingSchema(["synthetic"], {probe.SUPPLIES: "@udd/synthetic"})


class TestProbe(TestCase):
    def test_strict_scope(self):
        url = portal.ENDPOINT + "?language=it&asGuest=false&htmlEncode=false"
        self.assertTrue(probe.authenticated_apex(url))
        self.assertFalse(probe.authenticated_apex(url.replace("asGuest=false", "asGuest=true")))
        self.assertFalse(probe.authenticated_apex(url.replace("my.aqp.it", "other.invalid")))
        self.assertFalse(probe.authenticated_apex(url + "&extra=1"))
        body = supplies_schema().supplies_request()
        self.assertIsNotNone(probe.supply_schema(body))
        self.assertIsNone(probe.supply_schema(dict(body, method="loginUser")))
        self.assertIsNone(probe.supply_schema(dict(body, extra="unexpected")))

    def test_http_success_with_verified_renewal(self):
        client = Mock()
        client.post.side_effect = [result(True), result([])]
        client.get.side_effect = [timer(5000), timer(4900), timer(7200), timer(7199)]
        report = probe.probe(client, "synthetic-token", supplies_schema(), renew=True)
        self.assertTrue(report["autenticato"])
        self.assertEqual(report["forniture"], 0)
        self.assertTrue(report["rinnovo_confermato"])
        self.assertEqual(report["sr_verifica"], 7199)
        self.assertNotIn("synthetic", json.dumps(report))
        self.assertEqual(client.post.call_count, 2)
        self.assertEqual(client.get.call_count, 4)
        for call in client.post.call_args_list + client.get.call_args_list:
            self.assertEqual(call.kwargs["max_redirects"], 0)
        self.assertEqual(client.post.call_args_list[0].kwargs["data"],
                         portal.login_status_request())
        self.assertNotIn("updateTimedOutSession", client.get.call_args_list[0].kwargs["params"])
        self.assertEqual(client.get.call_args_list[2].kwargs["params"]["updateTimedOutSession"], "true")

    def test_no_renewal_by_default(self):
        client = Mock()
        client.post.side_effect = [result(True), result([])]
        client.get.return_value = timer(5000)
        probe.probe(client, "synthetic-token", supplies_schema())
        client.get.assert_called_once()

    def test_rejected_or_non_boolean_status(self):
        for value, error in ((False, portal.ReauthenticationRequired),
                             (1, portal.ParseError), ("true", portal.ParseError)):
            client = Mock()
            client.post.return_value = result(value)
            with self.assertRaises(error):
                probe.probe(client, "synthetic-token", supplies_schema(), renew=True)
            client.post.assert_called_once()
            client.get.assert_not_called()

    def test_denial_redirect_or_html_stops(self):
        for reply in (response(b"", 401), response(b"", 403), response(b"", 302),
                      response(b"<html>login</html>", mime="text/html")):
            client = Mock()
            client.post.return_value = reply
            with self.assertRaises(portal.ReauthenticationRequired):
                probe.probe(client, "synthetic-token", supplies_schema(), renew=True)
            reply.dispose.assert_called_once()
            client.get.assert_not_called()

    def test_not_confirmed_if_timer_does_not_increase(self):
        client = Mock()
        client.post.side_effect = [result(True), result([])]
        client.get.side_effect = [timer(7200), timer(7200), timer(7200), timer(7199)]
        self.assertFalse(probe.probe(client, "synthetic-token", supplies_schema(),
                                     renew=True)["rinnovo_confermato"])

    def test_response_is_disposed_on_parse_failure(self):
        reply = response(b"long")
        with self.assertRaises(portal.ParseError):
            probe.read_response(reply, 1)
        reply.dispose.assert_called_once()


class TestAccessLogin(IsolatedAsyncioTestCase):
    async def test_login_flags(self):
        for value, error in ((True, None), (False, portal.ReauthenticationRequired),
                             (1, portal.ParseError), ("true", portal.ParseError)):
            class Reply:
                status = 200
                content_type = "application/json"

                @property
                def content(self):
                    return self

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *exc):
                    pass

                async def iter_chunked(self, size):
                    yield json.dumps({"returnValue": value}).encode()

            session = Mock(closed=False, close=AsyncMock(), post=Mock(return_value=Reply()))
            async with portal.Access(AsyncMock(return_value=session)) as access:
                if error is None:
                    self.assertIs(await access.check_authenticated(), True)
                else:
                    with self.assertRaises(error):
                        await access.check_authenticated()
                if value is False:
                    with self.assertRaises(portal.ReauthenticationRequired):
                        await access.check_authenticated()
                    session.close.assert_awaited_once()
                    session.post.assert_called_once()
