"""Experimental OAuth client for an independently authorized public application.

No portal passwords, CAPTCHA solving, browser token import, or first-party
client impersonation. The operator must obtain a client registration from Edison.
Only OAuth server discovery works without that registration.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import time
from urllib.parse import urlencode, urlsplit

ISSUER = "https://auth.pingone.eu/441ba2d3-a435-4716-8b3c-f3c26a63ba2e/as"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
MAX_BODY = 2_000_000
TERMINAL_REFRESH_ERRORS = {"invalid_grant", "invalid_client", "unauthorized_client",
                           "access_denied", "reauthorization_required", "http_401", "http_403"}
SAFE_ERRORS = {"authorization_pending", "slow_down", "access_denied", "expired_token",
               "invalid_grant", "invalid_client", "unauthorized_client",
               "unsupported_grant_type", "invalid_scope", "invalid_request"}


class OAuthError(Exception):
    pass


def https_url(url, host):
    p = urlsplit(url)
    return (p.scheme == "https" and p.hostname == host and p.port in (None, 443)
            and not p.username and not p.password and not p.fragment)


def validate_discovery(data):
    if not isinstance(data, dict) or data.get("issuer") != ISSUER:
        raise OAuthError("issuer_mismatch")
    for key in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint",
                "device_authorization_endpoint", "revocation_endpoint"):
        url = data.get(key)
        if not isinstance(url, str) or not url.startswith(ISSUER + "/") or not https_url(url, "auth.pingone.eu"):
            raise OAuthError("invalid_discovery_endpoint")
        if urlsplit(url).query:
            raise OAuthError("invalid_discovery_endpoint")
    return data


async def json_request(session, method, url, **kwargs):
    async with session.request(method, url, allow_redirects=False, **kwargs) as response:
        raw = await response.content.read(MAX_BODY + 1)
        # Read until EOF, not just the first network chunk.
        while len(raw) <= MAX_BODY and not response.content.at_eof():
            raw += await response.content.read(MAX_BODY + 1 - len(raw))
        if len(raw) > MAX_BODY:
            raise OAuthError("response_too_large")
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            data = {}
        if not isinstance(data, dict):
            raise OAuthError("unexpected_response")
        if response.status >= 400 or not 200 <= response.status < 300 or "error" in data:
            error = data.get("error")
            raise OAuthError(error if isinstance(error, str) and error in SAFE_ERRORS
                             else f"http_{response.status}")
        return data


async def discover(session):
    return validate_discovery(await json_request(
        session, "GET", ISSUER + "/.well-known/openid-configuration"))


def pkce_pair():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def token_record(data, client_id, previous=None, now=None):
    if not isinstance(data, dict):
        raise OAuthError("invalid_token_response")
    access = data.get("access_token")
    lifetime = data.get("expires_in")
    if not isinstance(access, str) or not access or data.get("token_type", "").lower() != "bearer":
        raise OAuthError("invalid_access_token")
    if type(lifetime) is not int or not 0 < lifetime <= 86400 * 365:
        raise OAuthError("invalid_token_lifetime")
    refresh = data.get("refresh_token", (previous or {}).get("refresh_token"))
    if refresh is not None and (not isinstance(refresh, str) or not refresh):
        raise OAuthError("invalid_refresh_token")
    return {"issuer": ISSUER, "client_id": client_id, "access_token": access,
            "refresh_token": refresh, "expires_at": (time.time() if now is None else now) + lifetime,
            "scope": data.get("scope", (previous or {}).get("scope", ""))}


def save_tokens(path, record):
    import tempfile
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.stat().st_mode & 0o077:
        raise OAuthError("token_directory_not_private")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as handle:
        temp = Path(handle.name)
        try:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(record, handle)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def load_tokens(path, client_id=None):
    if path.is_symlink() or path.stat().st_mode & 0o077 or path.parent.stat().st_mode & 0o077:
        raise OAuthError("token_file_not_private")
    if path.stat().st_size > MAX_BODY:
        raise OAuthError("token_file_too_large")
    record = json.loads(path.read_text())
    if not isinstance(record, dict) or record.get("issuer") != ISSUER:
        raise OAuthError("token_client_mismatch")
    saved_client_id = record.get("client_id")
    if not isinstance(saved_client_id, str) or not saved_client_id or (
            client_id is not None and saved_client_id != client_id):
        raise OAuthError("token_client_mismatch")
    if not isinstance(record.get("access_token"), str) or not isinstance(record.get("expires_at"), (int, float)):
        raise OAuthError("invalid_token_file")
    return record


def reauthorization_record(client_id):
    """Replace a refused grant with a credential-free local status marker."""
    return {"issuer": ISSUER, "client_id": client_id, "reauthorization_required": True,
            "access_token": "", "refresh_token": None, "expires_at": 0, "scope": ""}


def login_allowed(path, client_id):
    """Never overwrite a working grant; allow explicit login after terminal refusal."""
    if not path.exists() and not path.is_symlink():
        return True
    return load_tokens(path, client_id).get("reauthorization_required") is True


class OAuthClient:
    def __init__(self, session, metadata, client_id, scopes):
        if not client_id or not scopes:
            raise OAuthError("authorized_client_and_scopes_required")
        self.session = session
        self.metadata = validate_discovery(metadata)
        self.client_id = client_id
        self.scopes = scopes
        # One in-flight renewal per state file in this client/event loop.
        self._refresh_tasks = {}

    async def device_login(self, prompt):
        data = await json_request(self.session, "POST", self.metadata["device_authorization_endpoint"],
                                  data={"client_id": self.client_id, "scope": self.scopes})
        code = data.get("device_code")
        user_code = data.get("user_code")
        url = data.get("verification_uri")
        lifetime = data.get("expires_in")
        interval = data.get("interval", 5)
        if not all(isinstance(v, str) and v for v in (code, user_code, url)):
            raise OAuthError("invalid_device_response")
        # Never forward a device code to an unexpected verification domain.
        if not (https_url(url, "auth.pingone.eu") or https_url(url, "www.edisonenergia.it")):
            raise OAuthError("unexpected_verification_origin")
        if type(lifetime) is not int or lifetime <= 0 or type(interval) is not int or interval <= 0:
            raise OAuthError("invalid_device_timing")
        deadline = time.monotonic() + min(lifetime, 900)
        prompt(url, user_code)
        while time.monotonic() + interval < deadline:
            await asyncio.sleep(interval)
            try:
                result = await json_request(self.session, "POST", self.metadata["token_endpoint"],
                    data={"grant_type": DEVICE_GRANT, "device_code": code, "client_id": self.client_id})
                return token_record(result, self.client_id)
            except OAuthError as exc:
                if str(exc) == "authorization_pending":
                    continue
                if str(exc) == "slow_down":
                    interval += 5
                    continue
                raise
        raise OAuthError("device_authorization_expired")

    async def pkce_login(self, port, prompt):
        from aiohttp import web
        if not 1024 <= port <= 65535:
            raise OAuthError("invalid_callback_port")
        redirect = f"http://127.0.0.1:{port}/callback"
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(32)
        result = asyncio.get_running_loop().create_future()

        async def callback(request):
            received = request.query.get("state", "")
            if not hmac.compare_digest(received, state):
                return web.Response(status=400, text="Invalid state")
            if not result.done():
                code = request.query.get("code")
                if request.query.get("error") or not code:
                    result.set_exception(OAuthError("authorization_denied"))
                else:
                    result.set_result(code)
            return web.Response(text="Return to the terminal.", headers={"Cache-Control": "no-store"})

        app = web.Application()
        app.router.add_get("/callback", callback)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", port).start()
            query = urlencode({"client_id": self.client_id, "response_type": "code",
                               "redirect_uri": redirect, "scope": self.scopes, "state": state,
                               "code_challenge": challenge, "code_challenge_method": "S256"})
            prompt(self.metadata["authorization_endpoint"] + "?" + query)
            code = await asyncio.wait_for(result, 600)
            data = await json_request(self.session, "POST", self.metadata["token_endpoint"],
                data={"grant_type": "authorization_code", "client_id": self.client_id,
                      "redirect_uri": redirect, "code": code, "code_verifier": verifier})
            return token_record(data, self.client_id)
        finally:
            await runner.cleanup()

    async def refresh(self, previous):
        refresh = previous.get("refresh_token")
        if not refresh:
            raise OAuthError("reauthorization_required")
        data = await json_request(self.session, "POST", self.metadata["token_endpoint"],
            data={"grant_type": "refresh_token", "client_id": self.client_id, "refresh_token": refresh})
        return token_record(data, self.client_id, previous)

    async def _renew_and_save(self, path, key, record):
        try:
            try:
                record = await self.refresh(record)
            except OAuthError as exc:
                if str(exc) in TERMINAL_REFRESH_ERRORS:
                    save_tokens(path, reauthorization_record(self.client_id))
                    raise OAuthError("reauthorization_required") from None
                raise
            save_tokens(path, record)
            return record
        finally:
            self._refresh_tasks.pop(key, None)

    @staticmethod
    def _observe_refresh_result(task):
        # Retrieve exceptions even when every waiting caller was cancelled.
        if not task.cancelled():
            task.exception()

    async def access(self, path, force=False):
        if not path.exists() and not path.is_symlink():
            raise OAuthError("reauthorization_required")
        record = load_tokens(path, self.client_id)
        if record.get("reauthorization_required") is True:
            raise OAuthError("reauthorization_required")
        key = path.resolve()
        task = self._refresh_tasks.get(key)
        if task is None:
            if not force and record["expires_at"] > time.time() + 60:
                return record
            task = asyncio.create_task(self._renew_and_save(path, key, record))
            self._refresh_tasks[key] = task
            task.add_done_callback(self._observe_refresh_result)
        # A cancelled waiter must not interrupt rotation for other callers.
        return dict(await asyncio.shield(task))

    async def userinfo(self, record):
        return await json_request(self.session, "GET", self.metadata["userinfo_endpoint"],
                                  headers={"Authorization": "Bearer " + record["access_token"]})
