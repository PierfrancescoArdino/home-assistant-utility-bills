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
    resource_type = "xhr"

    def __init__(self, response):
        self._response = response
        self.url = response.url

    def response(self):
        return self._response


class Response:
    url = "https://www.edisonenergia.it/api/documents/v1/bills"
    status = 200
    headers = {"content-type": "application/json"}
    payload = b'{"bollette":[{"numeroBolletta":"test","importoTotale":"30,00","refreshToken":"secret"}]}'

    @property
    def request(self):
        return Request(self)

    def body(self):
        return self.payload


def test_capture(tmp_path):
    capture = edison.Capture(tmp_path)
    response = Response()
    capture.response(response)
    capture.request_finished(response.request)
    assert capture.records == {"bills": [{"bollette": [{"numerobolletta": "test", "importototale": "30,00"}]}]}
    denied = Response()
    denied.status = 401
    capture.response(denied)
    assert capture.denied


def test_capture_unknown_endpoint_by_shape(tmp_path):
    capture = edison.Capture(tmp_path)
    response = Response()
    response.url = "https://www.edisonenergia.it/api/other/v1/list"
    capture.request_finished(response.request)
    assert capture.summary()["invoice_rows"] == 1
    response.url = "https://www.edisonenergia.it/api/profile"
    capture.request_finished(response.request)
    assert capture.summary()["invoice_rows"] == 1
    response.url = "https://www.edisonenergia.it/api/documents/v1/bills"
    response.payload = b'{"esito":{"stato":200}}'
    capture.request_finished(response.request)
    assert capture.summary()["invoice_rows"] == 1
    assert len(capture.records["bills"]) == 1


def test_wait_for_late_data(tmp_path, monkeypatch):
    capture = edison.Capture(tmp_path)
    clock = [100.0]
    monkeypatch.setattr(edison.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(edison, "auth_required", lambda page: False)
    capture.last_data_activity = clock[0]

    class Page:
        def wait_for_timeout(self, ms):
            clock[0] += ms / 1000
            elapsed = clock[0] - 100
            if elapsed >= 1 and "contracts" not in capture.records:
                capture.records["contracts"] = [{}]
                capture.last_data_activity = clock[0]
            if elapsed >= 9 and "bills" not in capture.records:
                capture.records["bills"] = [{}]
                capture.last_data_activity = clock[0]

    assert edison.wait_for_data(Page(), capture, 0) == "ok"
    assert clock[0] >= 114
    assert "bills" in capture.records


def test_wait_without_data(tmp_path, monkeypatch):
    capture = edison.Capture(tmp_path)
    clock = [100.0]
    monkeypatch.setattr(edison.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(edison, "auth_required", lambda page: False)

    class Page:
        def wait_for_timeout(self, ms):
            clock[0] += ms / 1000

    assert edison.wait_for_data(Page(), capture, 0, seconds=2) == "check_layout"


def test_wait_stops_on_auth(tmp_path, monkeypatch):
    capture = edison.Capture(tmp_path)
    monkeypatch.setattr(edison, "auth_required", lambda page: True)
    assert edison.wait_for_data(object(), capture, 0) == "auth_required"


def test_document_delivery_independent_of_json(tmp_path):
    capture = edison.Capture(tmp_path)
    capture.records = {"contracts": [{}]}
    capture.pdf_count = 5
    capture.page_results = [
        {"state": "ok", "categories": {"contracts": 1}},
        {"state": "check_layout", "download_state": "ok", "history_rows": 5},
    ]
    assert edison.sync_outcomes(capture, "Bolletta sintetica") == ("ok", "partial", "ok")
    assert edison.sync_outcomes(capture) == ("partial", "partial", "not_requested")
    capture.page_results[1]["download_state"] = "check_layout"
    assert edison.sync_outcomes(capture, "Bolletta sintetica") == ("partial", "partial", "partial")
    capture.denied = True
    assert edison.sync_outcomes(capture, "Bolletta sintetica") == ("auth_required", "auth_required", "auth_required")


def test_no_document_is_not_success(tmp_path):
    capture = edison.Capture(tmp_path)
    capture.records = {"contracts": [{}], "bills": [{}]}
    capture.page_results = [{"state": "ok"}]
    assert edison.sync_outcomes(capture, "Bolletta sintetica") == ("check_layout", "ok", "check_layout")


def test_bill_request_provenance(tmp_path):
    response = Response()
    response.url = ("https://www.edisonenergia.it/api-b2c/verifiche/v1/"
                    "recuperoListaBollette/123456?numPagina=0&numElemPagina=12")
    capture = edison.Capture(tmp_path)
    capture.request_finished(response.request)
    record = capture.records["bills"][0]
    assert record["request_contract_id"] == "123456"
    assert "numPagina" not in repr(record)
    assert edison.category(response.url, "GET") == "bills"
    assert edison.bill_request_contract(response.url.replace("www.edisonenergia.it", "example.invalid")) is None
    assert edison.bill_request_contract(response.url.replace("/123456?", "/123456/extra?")) is None


def test_recent_wallet_projection():
    payload = {"_header": {"stato": 0, "codiceErrore": "OK"},
               "bollette": [{"numeroBolletta": "001", "codiceContrattoCommodity": "123",
                            "importoPagamento": "15.50", "flagFatturaScontoAggiuntivo": False,
                            "addebitoRicorrenteKO": "N", "numeroPianoRateizzazione": "",
                            "accessToken": "synthetic-secret"}]}
    projected = edison.project_observed_lists(payload)[0][1]["bollette"][0]
    assert projected["codicecontrattocommodity"] == "123"
    assert projected["importopagamento"] == "15.50"
    assert projected["flagfatturascontoaggiuntivo"] is False
    assert "accesstoken" not in projected
    payload["bollette"][0]["flagFatturaScontoAggiuntivo"] = "false"
    assert edison.project_observed_lists(payload)[0][1]["bollette"][0]["flagfatturascontoaggiuntivo"] is None


def test_history_coverage_by_supply_and_period():
    url = ("https://www.edisonenergia.it/api-b2c/verifiche/v1/"
           "recuperoListaBollette/123?inizioPeriodo=2025-01-01&finePeriodo=2026-01-01"
           "&numElemPagina=2&numPagina=")

    def page(index, rows, total=3, base=url):
        return edison.project_observed_lists(
            {"bollette": [{"numeroBolletta": str(i)} for i in rows],
             "numTotaleBollette": total}, base + str(index))[0][1]

    first = page(0, [1, 2])
    last = page(1, [3])
    assert first["page_index"] == 0
    assert first["page_size"] == 2
    assert first["period_start"] == "2025-01-01"
    assert edison.history_coverage([first]) == {
        "supply_periods_observed": 1,
        "supply_periods_with_all_reported_pages": 0,
        "supply_periods_incomplete": 1,
    }
    assert edison.history_coverage([first, first, last])["supply_periods_with_all_reported_pages"] == 1
    other = page(1, [3], base=url.replace("2025-01-01", "2024-01-01"))
    assert edison.history_coverage([first, other])["supply_periods_with_all_reported_pages"] == 0
    assert edison.history_coverage([first, page(1, [3], total=4)])["supply_periods_with_all_reported_pages"] == 0
    assert edison.history_coverage([page(0, [], total=0)])["supply_periods_with_all_reported_pages"] == 1
