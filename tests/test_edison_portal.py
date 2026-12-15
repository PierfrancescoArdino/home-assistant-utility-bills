"""Offline tests for the Edison transport; no real portal or credentials."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "edison", Path(__file__).resolve().parents[1] / "tools/edison.py"
)
edison = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edison)


def test_portal_and_scope():
    root = "https://www.edisonenergia.it"
    assert edison.portal_page(root + "/my-edison/home")
    assert not edison.portal_page(root + "/my-edison/home?token=example")
    assert not edison.on_portal("https://www.edisonenergia.it.invalid")
    assert not edison.on_portal("https://user@www.edisonenergia.it")
    assert edison.category(root + "/api/contratti/v2/list", "GET") == "contracts"
    assert edison.category(root + "/api/documents/v1/bills", "GET") == "bills"
    assert edison.category(root + "/api/consumi/v1/list", "GET") == "consumption"
    assert edison.category(root + "/api/letture/v1/list", "GET") == "readings"
    assert edison.category(root + "/api/clienti/v1/login", "POST") is None
    assert edison.category(root + "/api/clienti/v1/getProfile", "GET") is None
    assert edison.category(root + "/api/documents/v1/bills", "POST") is None
    assert edison.category("https://other.invalid/api/contratti/v2/list", "GET") is None


def test_scrub():
    assert edison.scrub({"contract": {"POD": "example", "accessToken": "secret"},
                         "bills": [{"amount": 10, "password": "secret"}]}) == {
        "contract": {"POD": "example"}, "bills": [{"amount": 10}]
    }


def test_pdf(tmp_path):
    payload = b"%PDF-1.4\nexample"
    dest = edison.save_pdf(tmp_path, payload)
    assert dest.read_bytes() == payload
    assert edison.save_pdf(tmp_path, payload) == dest
    assert len(list(tmp_path.glob("*.pdf"))) == 1
    with pytest.raises(ValueError):
        edison.save_pdf(tmp_path, b"<html>login</html>")


class Request:
    method = "GET"


class Response:
    url = "https://www.edisonenergia.it/api/documents/v1/bills"
    request = Request()
    status = 200
    headers = {"content-type": "application/json"}

    def body(self):
        return b'{"bills":[{"amount":30,"refreshToken":"secret"}]}'


def test_capture(tmp_path):
    capture = edison.Capture(tmp_path)
    capture.response(Response())
    assert capture.records == {"bills": [{"bills": [{"amount": 30}]}]}
    denied = Response()
    denied.status = 401
    capture.response(denied)
    assert capture.denied
