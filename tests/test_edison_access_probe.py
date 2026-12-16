import asyncio
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import edison_access_probe as probe
from edison_oauth import OAuthError


def test_access_probe_success(monkeypatch):
    request = AsyncMock(side_effect=[
        {"contratti": [{"codiceContratto": "123", "pod": "sample"}]},
        {"bollette": [{"numeroBolletta": "001", "importoTotale": "12.34"}]},
    ])
    monkeypatch.setattr(probe, "json_request", request)
    result = asyncio.run(probe.probe(None, "synthetic-token"))
    assert result == {"state": "ok", "resources": [
        {"resource": "contracts", "state": "ok", "rows": 1},
        {"resource": "bills", "state": "ok", "rows": 1},
    ]}
    assert request.await_count == 2
    assert "synthetic-token" not in repr(result)
    assert request.call_args.kwargs["headers"] == {
        "Authorization": "Bearer synthetic-token", "Accept": "application/json"}


@pytest.mark.parametrize("response", [OAuthError("http_403"), {}])
def test_access_probe_stops_on_rejection(monkeypatch, response):
    request = AsyncMock(side_effect=[response])
    monkeypatch.setattr(probe, "json_request", request)
    result = asyncio.run(probe.probe(None, "synthetic-token"))
    assert result["state"] == "stopped"
    assert request.await_count == 1


def test_access_probe_rejects_header_injection(monkeypatch):
    request = AsyncMock()
    monkeypatch.setattr(probe, "json_request", request)
    with pytest.raises(ValueError):
        asyncio.run(probe.probe(None, "token\r\nCookie: example"))
    request.assert_not_called()


def test_history_access_probe(monkeypatch):
    request = AsyncMock(side_effect=[
        {"contratti": [{"codiceContratto": "123", "stato": "Attivo", "pod": "sample"},
                      {"codiceContratto": "456", "stato": "Cessato", "pdr": "sample2"}]},
        {"numTotaleBollette": 1, "bollette": [{"numeroBolletta": "001", "importoTotale": "12.34"}]},
    ])
    monkeypatch.setattr(probe, "json_request", request)
    result = asyncio.run(probe.probe_history(None, "synthetic-token", "2024-12-16", "2026-12-16"))
    assert result == {"state": "ok", "active_contracts": 1, "pages_requested": 1,
                      "invoice_rows": 1, "reported_total": 1, "all_reported_pages_received": True,
                      "request_contract_matches": {"unique": 1}}
    assert request.await_count == 2


def test_history_access_probe_stops_on_denial(monkeypatch):
    request = AsyncMock(side_effect=[
        {"contratti": [{"codiceContratto": "123", "stato": "Attivo", "pod": "sample"}]},
        OAuthError("http_403"),
    ])
    monkeypatch.setattr(probe, "json_request", request)
    with pytest.raises(OAuthError, match="http_403"):
        asyncio.run(probe.probe_history(None, "synthetic-token", "2024-12-16", "2026-12-16"))
    assert request.await_count == 2


def test_decode_pdf_response():
    import base64
    import json
    pdf = b"%PDF-1.4\nsynthetic test\n%%EOF\n"
    assert probe.decode_pdf_response(json.dumps(base64.b64encode(pdf).decode()).encode()) == pdf


@pytest.mark.parametrize("body", [b'{}', b'"not-base64!"', b'"aGVsbG8="', b'"JVBERi0xLjQ="'])
def test_decode_pdf_rejects_bad_document(body):
    with pytest.raises(ValueError):
        probe.decode_pdf_response(body)


def test_pdf_probe_contract_not_verified(monkeypatch):
    from unittest.mock import Mock
    request = AsyncMock(return_value={"contratti": [{"codiceContratto": "123", "pod": "sample"}]})
    monkeypatch.setattr(probe, "json_request", request)
    session = Mock()
    result = asyncio.run(probe.probe_pdf(session, "synthetic-token", "001", "456"))
    assert result == {"state": "stopped", "reason": "contract_not_verified"}
    session.post.assert_not_called()


def test_pdf_probe_one_document(monkeypatch):
    import base64
    import json
    from unittest.mock import Mock
    pdf = b"%PDF-1.4\nsynthetic test\n%%EOF\n"
    raw = json.dumps(base64.b64encode(pdf).decode()).encode()
    request = AsyncMock(return_value={"contratti": [{"codiceContratto": "123", "pod": "sample"}]})
    monkeypatch.setattr(probe, "json_request", request)
    class Response:
        status = 200
        content_type = "application/json"
        @property
        def content(self):
            return self
        async def iter_chunked(self, size):
            yield raw[:10]
            yield raw[10:]
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
    session = Mock()
    session.post.return_value = Response()
    result = asyncio.run(probe.probe_pdf(session, "synthetic-token", "001", "123"))
    assert result["state"] == "ok"
    assert result["pdf_bytes"] == len(pdf)
    assert result["saved"] is False
    session.post.assert_called_once()
    assert session.post.call_args.kwargs["allow_redirects"] is False
    assert session.post.call_args.kwargs["data"] == b""
