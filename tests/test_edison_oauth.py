import asyncio
import base64
import hashlib
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import edison_oauth as oauth
import edison_http as http


def metadata():
    return {"issuer": oauth.ISSUER, **{
        key: oauth.ISSUER + "/" + endpoint for key, endpoint in {
            "authorization_endpoint": "authorize", "token_endpoint": "token",
            "userinfo_endpoint": "userinfo", "device_authorization_endpoint": "device_authorization",
            "revocation_endpoint": "revoke",
        }.items()
    }}


def test_discovery_and_pkce():
    assert oauth.validate_discovery(metadata()) == metadata()
    with pytest.raises(oauth.OAuthError):
        oauth.validate_discovery({**metadata(), "token_endpoint": "https://example.invalid/token"})
    verifier, challenge = oauth.pkce_pair()
    assert 43 <= len(verifier) <= 128
    assert challenge == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def test_token_rotation_and_private_storage(tmp_path):
    previous = oauth.token_record({"access_token": "old-access", "refresh_token": "old-refresh",
                                   "token_type": "Bearer", "expires_in": 3600}, "registered-client", now=100)
    rotated = oauth.token_record({"access_token": "new-access", "refresh_token": "new-refresh",
                                  "token_type": "Bearer", "expires_in": 3600}, "registered-client", previous, now=200)
    assert rotated["refresh_token"] == "new-refresh"
    assert rotated["expires_at"] == 3800
    preserved = oauth.token_record({"access_token": "next", "token_type": "Bearer", "expires_in": 60},
                                  "registered-client", rotated)
    assert preserved["refresh_token"] == "new-refresh"
    folder = tmp_path / "private"
    path = folder / "tokens.json"
    oauth.save_tokens(path, preserved)
    assert path.stat().st_mode & 0o777 == 0o600
    assert oauth.load_tokens(path, "registered-client") == preserved
    with pytest.raises(oauth.OAuthError):
        oauth.load_tokens(path, "different-client")


def test_refresh_request(monkeypatch):
    request = AsyncMock(return_value={"access_token": "new", "refresh_token": "rotated",
                                      "token_type": "Bearer", "expires_in": 3600})
    monkeypatch.setattr(oauth, "json_request", request)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    result = asyncio.run(client.refresh({"refresh_token": "old", "scope": "openid"}))
    assert result["refresh_token"] == "rotated"
    assert request.call_args.kwargs["data"]["grant_type"] == "refresh_token"
    assert request.call_args.kwargs["data"]["client_id"] == "registered-client"


def test_device_pending_and_slow_down(monkeypatch):
    request = AsyncMock(side_effect=[
        {"device_code": "fake-device", "user_code": "fake-code",
         "verification_uri": "https://auth.pingone.eu/verify", "expires_in": 120, "interval": 5},
        oauth.OAuthError("authorization_pending"), oauth.OAuthError("slow_down"),
        {"access_token": "fake", "token_type": "Bearer", "expires_in": 3600},
    ])
    monkeypatch.setattr(oauth, "json_request", request)
    sleep = AsyncMock()
    monkeypatch.setattr(oauth.asyncio, "sleep", sleep)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    result = asyncio.run(client.device_login(lambda url, code: None))
    assert result["access_token"] == "fake"
    assert [call.args[0] for call in sleep.call_args_list] == [5, 5, 10]


def test_billing_access_is_not_inferred():
    with pytest.raises(oauth.OAuthError):
        http.validate_resource_scope({"scope": "openid user link"}, "user")
    with pytest.raises(oauth.OAuthError):
        http.validate_resource_scope({"scope": "openid"}, "test.billing.read")
    http.validate_resource_scope({"scope": "openid test.billing.read"}, "test.billing.read")
    with pytest.raises(oauth.OAuthError):
        http.resource_url("https://example.invalid/bills")
    with pytest.raises(oauth.OAuthError):
        http.resource_url("https://www.edisonenergia.it/bills?secret=x")


def run_history(tmp_path, monkeypatch, responses, **kwargs):
    request = AsyncMock(side_effect=responses)
    monkeypatch.setattr(http, "json_request", request)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    record = {"scope": "test.billing.read", "access_token": "synthetic-token"}
    result = asyncio.run(http.sync_history(
        client, record, "test.billing.read", tmp_path,
        "https://www.edisonenergia.it/api-b2c/contratti/v1/recuperoLista",
        "https://www.edisonenergia.it/api-b2c/verifiche/v1/recuperoListaBollette",
        "2025-01-01", "2026-01-01", page_size=2, **kwargs))
    return result, request


def example_contracts():
    return {"contratti": [{"codiceContratto": "123", "stato": "Attivo", "pod": "sample"},
                          {"codiceContratto": "456", "stato": "Cessato", "pdr": "sample2"}]}


def example_page(numbers, total=3):
    return {"numTotaleBollette": total,
            "bollette": [{"numeroBolletta": n, "importoTotale": "12.34"} for n in numbers]}


def test_http_history_pagination(tmp_path, monkeypatch):
    result, request = run_history(tmp_path, monkeypatch, [
        example_contracts(), example_page(["001", "002"]), example_page(["003"]),
    ])
    assert result["state"] == "ok"
    assert result["selected_contracts"] == 1
    assert result["pages_requested"] == 2
    assert result["invoices"]["request_contract_matches"] == {"unique": 3}
    assert request.await_count == 3
    assert "numPagina=1" in request.call_args.args[2]
    assert (tmp_path / "last-capture.json").exists()


def test_http_history_incomplete_preserves_last_good(tmp_path, monkeypatch):
    target = tmp_path / "last-capture.json"
    target.write_text("previous")
    result, request = run_history(tmp_path, monkeypatch, [
        example_contracts(), example_page(["001", "002"]), example_page(["002"]),
    ])
    assert result["state"] == "partial"
    assert target.read_text() == "previous"
    assert (tmp_path / "partial-capture.json").exists()


def test_http_history_request_limit(tmp_path, monkeypatch):
    result, request = run_history(tmp_path, monkeypatch, [
        example_contracts(), example_page(["001", "002"]),
    ], max_pages=1)
    assert result["state"] == "partial"
    assert request.await_count == 2


def test_http_history_includes_inactive_when_requested(tmp_path, monkeypatch):
    result, request = run_history(tmp_path, monkeypatch, [
        example_contracts(), example_page([], total=0), example_page(["004"], total=1),
    ], include_inactive=True)
    assert result["state"] == "ok"
    assert result["selected_contracts"] == 2
    assert result["history_coverage"]["supply_periods_with_all_reported_pages"] == 2
