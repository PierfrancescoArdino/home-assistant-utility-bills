from contextlib import redirect_stderr
from email.message import Message
from io import BytesIO, StringIO
import json
from unittest import TestCase
from unittest.mock import patch

from tools import windtre_http_probe as windtre


SSO = f"https://{windtre.ENERGY}{windtre.SSO_PATH}?token=local-fixture-value"
INPUT = ("fixtureBearer", "123", "456", "789")


class Response(BytesIO):
    def __init__(self, code, body=b"", headers=None):
        super().__init__(body)
        self.code = code
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value

    def info(self):
        return self.headers


class FixtureOpener:
    def __init__(self, responses, processor=None):
        self.responses = iter(responses)
        self.processor = processor
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        response = next(self.responses)
        if self.processor:
            self.processor.http_request(request)
            self.processor.http_response(request, response)
        return response


def gateway_response(url=SSO):
    return Response(200, json.dumps({"data": {"redirectUrl": url}}).encode())


class TestWindtreHttpProbe(TestCase):
    def test_isolates_bearer_and_detects_session_in_memory(self):
        gateway = FixtureOpener([gateway_response()])
        with patch.object(windtre, "build_opener") as opener:
            def fixture(*handlers):
                if len(handlers) == 1:
                    return gateway
                self.energy = FixtureOpener([
                    Response(302, headers={
                        "Location": "/content/windtre-lucegas/it/it/ac/bollette.html?source=web",
                        "Set-Cookie": "mToken=fixture-cookie-secret; Path=/; Secure",
                    }),
                    Response(301, headers={"Location": "/ac/bollette.html?source=web"}),
                    Response(301, headers={"Location": "/ac/bollette?source=web"}),
                    Response(200),
                ], handlers[1])
                return self.energy
            opener.side_effect = fixture
            result = windtre.probe(*INPUT)

        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["energy_http"], [302, 301, 301, 200])
        self.assertEqual(gateway.requests[0].get_header("Authorization"), "Bearer fixtureBearer")
        self.assertEqual(len(gateway.requests), 1)
        self.assertEqual(len(self.energy.requests), 4)
        self.assertTrue(all(not req.has_header("Authorization") for req in self.energy.requests))
        self.assertNotIn("fixture", json.dumps(result))

    def test_stops_on_gateway_refusal(self):
        gateway = FixtureOpener([Response(401)])
        with patch.object(windtre, "build_opener", return_value=gateway) as opener:
            self.assertEqual(windtre.probe(*INPUT), {"state": "stopped", "gateway_http": 401})
        opener.assert_called_once()

    def test_rejects_non_energy_initial_url(self):
        gateway = FixtureOpener([gateway_response("https://example.test/ac/bollette.sso?token=fixture")])
        with patch.object(windtre, "build_opener", return_value=gateway) as opener:
            self.assertEqual(windtre.probe(*INPUT)["error"], "unexpected_sso_destination")
        opener.assert_called_once()

    def test_rejects_non_energy_redirect(self):
        gateway = FixtureOpener([gateway_response()])
        energy = FixtureOpener([Response(302, headers={"Location": "//example.test/ac/bollette"})])
        with patch.object(windtre, "build_opener", side_effect=[gateway, energy]):
            self.assertEqual(windtre.probe(*INPUT)["error"], "unexpected_energy_redirect")
        self.assertEqual(len(energy.requests), 1)

    def test_reports_missing_response_field(self):
        gateway = FixtureOpener([Response(200, b'{"data":{}}')])
        with patch.object(windtre, "build_opener", return_value=gateway):
            self.assertEqual(windtre.probe(*INPUT)["error"], "redirect_url_missing")

    def test_gateway_redirects_are_reported_but_not_followed(self):
        for location, label in [
            (SSO, "energy_sso"),
            ("https://ac.windtre.it/oa/auth/login/fw?code=private-value", "windtre_login"),
            ("/temporary-path?token=private-value", "windtre_gateway"),
            ("https://validate.perfdrive.com/?token=private-value", "radware_bot_validation"),
            ("https://unknown.example/private-path?code=private-value", "other_destination"),
            ("http://my.windtrelucegas.it/ac/bollette.sso", "non_https_destination"),
            (None, "location_missing"),
        ]:
            with self.subTest(label=label):
                headers = {"Location": location} if location else None
                gateway = FixtureOpener([Response(302, headers=headers)])
                with patch.object(windtre, "build_opener", return_value=gateway) as opener:
                    result = windtre.probe(*INPUT)
                self.assertEqual(result, {"state": "stopped", "gateway_http": 302,
                                          "gateway_redirect": label})
                self.assertNotIn("private", json.dumps(result))
                self.assertNotIn("fixture", json.dumps(result))
                self.assertEqual(len(gateway.requests), 1)
                opener.assert_called_once()

    def test_external_host_is_shown_only_on_explicit_opt_in(self):
        for show_host in (False, True):
            with self.subTest(show_host=show_host):
                gateway = FixtureOpener([Response(302, headers={
                    "Location": "https://auth.example.test/private-path?token=private-value",
                })])
                stderr = StringIO()
                with patch.object(windtre, "build_opener", return_value=gateway), redirect_stderr(stderr):
                    result = windtre.probe(*INPUT, show_host=show_host)
                self.assertEqual(result["gateway_redirect"], "other_destination")
                self.assertNotIn("auth.example.test", json.dumps(result))
                if show_host:
                    self.assertEqual(stderr.getvalue().strip(),
                                     "Dominio del redirect (solo locale): auth.example.test")
                else:
                    self.assertEqual(stderr.getvalue(), "")
                self.assertEqual(len(gateway.requests), 1)
