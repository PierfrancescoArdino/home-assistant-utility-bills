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
