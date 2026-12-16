"""One-shot renewal diagnostic for the account owner's existing OAuth grant.

Uses the observed token endpoint and the client ID bound to the existing grant.
This is not a new client registration. No password, CAPTCHA, cookies, browser
headers, redirects or retries. Stop if authorization is refused.
"""
from __future__ import annotations

import argparse
import asyncio
from getpass import getpass, GetPassWarning
import json
import os
from pathlib import Path
import re
import sys
import warnings

from edison_access_probe import probe
from edison_oauth import (
    OAuthError, json_request, load_tokens, reauthorization_record, save_tokens, token_record,
)

TOKEN_URL = "https://www.edisonenergia.it/ping/as/token"


async def renew(session, client_id, refresh_token, path, *, resume=False):
    if not re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", client_id):
        raise ValueError("invalid_client_id")
    if not refresh_token or len(refresh_token) > 16384 or any(c.isspace() for c in refresh_token):
        raise ValueError("invalid_refresh_token")
    if path.is_symlink() or path.parent.is_symlink() or path.parent.stat().st_mode & 0o077:
        raise ValueError("private_state_required")
    if resume:
        # A lost response can leave the consumed token invalid. Never replay it.
        save_tokens(path, reauthorization_record(client_id))
    elif path.exists():
        raise ValueError("new_private_state_required")
    payload = await json_request(session, "POST", TOKEN_URL, data={
        "grant_type": "refresh_token",
        "client_id": client_id,
        "refresh_token": refresh_token,
    }, headers={"Accept": "application/json"})
    record = token_record(payload, client_id, previous={"refresh_token": refresh_token})
    # Persist rotation before testing access: the old token may no longer work.
    save_tokens(path, record)
    access = await probe(session, record["access_token"])
    return {"state": "ok" if access["state"] == "ok" else "partial",
            "refresh_succeeded": True,
            "refresh_token_rotated": record["refresh_token"] != refresh_token,
            "expires_in": payload["expires_in"],
            "tokens_saved": True,
            "access": access}


async def run(client_id, refresh_token, path, *, resume=False):
    import aiohttp
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=20), trust_env=False,
        cookie_jar=aiohttp.DummyCookieJar(),
    ) as session:
        return await renew(session, client_id, refresh_token, path, resume=resume)


def resume_saved(directory):
    import fcntl

    if directory.is_symlink() or directory.stat().st_mode & 0o077:
        raise ValueError("private_state_required")
    path = directory / "tokens.json"
    fd = os.open(directory / ".refresh.lock", os.O_CREAT | os.O_NOFOLLOW | os.O_RDONLY, 0o600)
    with os.fdopen(fd) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = load_tokens(path)
        if record.get("reauthorization_required") or not record.get("refresh_token"):
            raise OAuthError("reauthorization_required")
        return asyncio.run(run(record["client_id"], record["refresh_token"], path, resume=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path,
                        default=Path.home() / ".local/share/edison/refresh-probe")
    parser.add_argument("--resume", action="store_true", help="Renew using the locally saved grant")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        print(json.dumps({"state": "error", "reason": "interactive_terminal_required"}))
        return 1
    os.umask(0o077)
    try:
        print("Il rinnovo potrebbe invalidare il token della sessione browser.")
        if input("Continuare con una sola richiesta di refresh? [s/N] ").strip().lower() != "s":
            return 1
        if args.resume:
            result = resume_saved(args.state_dir)
        else:
            args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
            path = args.state_dir / "tokens.json"
            client_id = input("Client ID della richiesta di refresh originale: ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                refresh_token = getpass("Refresh token (input nascosto): ").strip()
            result = asyncio.run(run(client_id, refresh_token, path))
    except OAuthError as exc:
        # Only known non-sensitive error classifications are reported.
        reason = str(exc)
        safe = {"invalid_grant", "invalid_client", "unauthorized_client",
                "invalid_scope", "access_denied", "invalid_request", "reauthorization_required"}
        result = {"state": "stopped", "reason": reason if reason in safe or
                  re.fullmatch(r"http_[0-9]{3}", reason) else "refresh_or_access_failed"}
    except (KeyboardInterrupt, EOFError):
        result = {"state": "interrupted"}
    except Exception as exc:
        result = {"state": "error", "reason": type(exc).__name__}
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
