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
