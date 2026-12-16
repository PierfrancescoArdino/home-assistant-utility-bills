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


def session_file(tmp_path, expires_at):
    path = tmp_path / "private" / "tokens.json"
    oauth.save_tokens(path, {"issuer": oauth.ISSUER, "client_id": "registered-client",
                             "access_token": "old-access", "refresh_token": "old-refresh",
                             "expires_at": expires_at, "scope": "openid"})
    return path


def test_access_keeps_valid_token(tmp_path, monkeypatch):
    path = session_file(tmp_path, 2000)
    monkeypatch.setattr(oauth.time, "time", lambda: 1000)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    refresh = AsyncMock()
    monkeypatch.setattr(client, "refresh", refresh)
    assert asyncio.run(client.access(path))["access_token"] == "old-access"
    refresh.assert_not_called()
    assert not oauth.login_allowed(path, "registered-client")


def test_access_persists_rotation(tmp_path, monkeypatch):
    path = session_file(tmp_path, 1000)
    monkeypatch.setattr(oauth.time, "time", lambda: 1000)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    request = AsyncMock(return_value={"access_token": "new-access", "refresh_token": "new-refresh",
                                      "token_type": "Bearer", "expires_in": 3600})
    monkeypatch.setattr(oauth, "json_request", request)
    assert asyncio.run(client.access(path))["refresh_token"] == "new-refresh"
    assert oauth.load_tokens(path, "registered-client")["access_token"] == "new-access"
    asyncio.run(client.access(path))
    assert request.await_count == 1


@pytest.mark.parametrize("reason", ["invalid_grant", "http_403", "reauthorization_required"])
def test_terminal_refusal_requires_new_login(tmp_path, monkeypatch, reason):
    path = session_file(tmp_path, 0)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    refresh = AsyncMock(side_effect=oauth.OAuthError(reason))
    monkeypatch.setattr(client, "refresh", refresh)
    for _ in range(2):
        with pytest.raises(oauth.OAuthError, match="reauthorization_required"):
            asyncio.run(client.access(path))
    assert refresh.await_count == 1
    assert "old-access" not in path.read_text()
    assert "old-refresh" not in path.read_text()
    assert oauth.login_allowed(path, "registered-client")
    with pytest.raises(oauth.OAuthError, match="token_client_mismatch"):
        oauth.login_allowed(path, "other-client")


def test_transient_error_preserves_grant(tmp_path, monkeypatch):
    path = session_file(tmp_path, 0)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    refresh = AsyncMock(side_effect=oauth.OAuthError("http_503"))
    monkeypatch.setattr(client, "refresh", refresh)
    with pytest.raises(oauth.OAuthError, match="http_503"):
        asyncio.run(client.access(path))
    assert oauth.load_tokens(path, "registered-client")["refresh_token"] == "old-refresh"


def test_missing_session_requires_login(tmp_path):
    path = tmp_path / "tokens.json"
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    with pytest.raises(oauth.OAuthError, match="reauthorization_required"):
        asyncio.run(client.access(path))
    assert oauth.login_allowed(path, "registered-client")


@pytest.mark.parametrize("reason", [None, "invalid_grant", "http_503"])
def test_concurrent_access_shares_refresh(tmp_path, monkeypatch, reason):
    path = session_file(tmp_path, 0)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()
        async def renew(previous):
            started.set()
            await release.wait()
            if reason:
                raise oauth.OAuthError(reason)
            return oauth.token_record({"access_token": "new", "refresh_token": "rotated",
                                       "token_type": "Bearer", "expires_in": 3600},
                                      "registered-client", previous)
        refresh = AsyncMock(side_effect=renew)
        monkeypatch.setattr(client, "refresh", refresh)
        tasks = [asyncio.create_task(client.access(path, force=True)) for _ in range(5)]
        await started.wait()
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        assert refresh.await_count == 1
        if reason:
            expected = "reauthorization_required" if reason == "invalid_grant" else reason
            assert all(isinstance(r, oauth.OAuthError) and str(r) == expected for r in results)
        else:
            assert all(r["refresh_token"] == "rotated" for r in results)
            assert oauth.load_tokens(path, "registered-client")["refresh_token"] == "rotated"
            results[0]["access_token"] = "changed"
            assert results[1]["access_token"] == "new"
    asyncio.run(scenario())


def test_cancelled_waiter_does_not_cancel_refresh(tmp_path, monkeypatch):
    path = session_file(tmp_path, 0)
    client = oauth.OAuthClient(None, metadata(), "registered-client", "openid")
    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()
        async def renew(previous):
            started.set()
            await release.wait()
            return oauth.token_record({"access_token": "new", "refresh_token": "rotated",
                                       "token_type": "Bearer", "expires_in": 3600},
                                      "registered-client", previous)
        refresh = AsyncMock(side_effect=renew)
        monkeypatch.setattr(client, "refresh", refresh)
        first = asyncio.create_task(client.access(path))
        await started.wait()
        second = asyncio.create_task(client.access(path))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        release.set()
        assert (await second)["refresh_token"] == "rotated"
        assert refresh.await_count == 1
    asyncio.run(scenario())
