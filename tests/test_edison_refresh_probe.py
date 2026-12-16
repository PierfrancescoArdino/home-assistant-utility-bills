import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import edison_refresh_probe as refresh
from edison_oauth import OAuthError


def test_refresh_probe_saves_rotation_before_access(tmp_path, monkeypatch):
    folder = tmp_path / "private"
    folder.mkdir(mode=0o700)
    path = folder / "tokens.json"
    request = AsyncMock(return_value={
        "access_token": "new-access", "refresh_token": "new-refresh",
        "token_type": "Bearer", "expires_in": 3600,
    })
    async def check(session, token):
        assert token == "new-access"
        assert json.loads(path.read_text())["refresh_token"] == "new-refresh"
        return {"state": "ok", "resources": []}
    monkeypatch.setattr(refresh, "json_request", request)
    monkeypatch.setattr(refresh, "probe", check)
    result = asyncio.run(refresh.renew(None, "test-client", "old-refresh", path))
    assert result["state"] == "ok"
    assert result["refresh_token_rotated"] is True
    assert path.stat().st_mode & 0o777 == 0o600
    assert "new-refresh" not in repr(result)
    assert request.await_count == 1


def test_refresh_probe_denial_stops(tmp_path, monkeypatch):
    folder = tmp_path / "private"
    folder.mkdir(mode=0o700)
    path = folder / "tokens.json"
    request = AsyncMock(side_effect=OAuthError("invalid_grant"))
    probe = AsyncMock()
    monkeypatch.setattr(refresh, "json_request", request)
    monkeypatch.setattr(refresh, "probe", probe)
    with pytest.raises(OAuthError, match="invalid_grant"):
        asyncio.run(refresh.renew(None, "test-client", "old-refresh", path))
    assert not path.exists()
    assert request.await_count == 1
    probe.assert_not_called()


def test_refresh_probe_refuses_existing_state(tmp_path, monkeypatch):
    folder = tmp_path / "private"
    folder.mkdir(mode=0o700)
    path = folder / "tokens.json"
    path.write_text("existing")
    request = AsyncMock()
    monkeypatch.setattr(refresh, "json_request", request)
    with pytest.raises(ValueError, match="new_private_state_required"):
        asyncio.run(refresh.renew(None, "test-client", "old-refresh", path))
    request.assert_not_called()
