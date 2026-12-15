"""Native HTTP prototype; use only with an Edison-authorized OAuth registration."""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from edison import project_observed_lists, write_json
from edison_models import extract_contracts, extract_invoices
from edison_oauth import OAuthClient, OAuthError, discover, https_url, json_request, save_tokens

IDENTITY_SCOPES = {"openid", "profile", "email", "address", "phone", "offline_access", "link", "user"}


def resource_url(url):
    if not https_url(url, "www.edisonenergia.it"):
        raise OAuthError("unexpected_resource_origin")
    p = urlsplit(url)
    if p.query or not p.path or p.path == "/":
        raise OAuthError("invalid_resource_url")
    return url


def validate_resource_scope(record, scope):
    if not scope or scope in IDENTITY_SCOPES or len(scope.split()) != 1:
        raise OAuthError("authorized_billing_scope_required")
    if scope not in str(record.get("scope", "")).split():
        raise OAuthError("billing_scope_not_granted")


async def sync_resources(client, record, urls, scope, directory):
    validate_resource_scope(record, scope)
    capture = {}
    for url in urls:
        payload = await json_request(client.session, "GET", resource_url(url),
                                     headers={"Authorization": "Bearer " + record["access_token"]})
        for name, result in project_observed_lists(payload):
            capture.setdefault(name, []).append(result)
    contracts = extract_contracts(capture)
    invoices = extract_invoices(capture)
    state = "ok" if contracts.contracts and invoices.lists and not contracts.invalid and not contracts.conflicts and not invoices.invalid else "partial"
    if capture:
        write_json(directory / ("last-capture.json" if state == "ok" else "partial-capture.json"), capture)
    return {"state": state, "contracts": contracts.summary(), "invoices": invoices.summary()}


async def run(args):
    import aiohttp
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), trust_env=False) as session:
        metadata = await discover(session)
        if args.command == "discover":
            return {"state": "ok", "issuer": metadata["issuer"],
                    "grants": metadata.get("grant_types_supported", []),
                    "pkce": metadata.get("code_challenge_methods_supported", []),
                    "auth_methods": metadata.get("token_endpoint_auth_methods_supported", []),
                    "client_registration_verified": False}
        client = OAuthClient(session, metadata, args.client_id, args.scopes)
        token_path = args.state_dir / "tokens.json"
        if args.command == "device-login":
            if token_path.exists():
                raise OAuthError("existing_session_use_refresh_or_separate_state_dir")
            record = await client.device_login(lambda url, code: print(
                f"Apri {url} e inserisci il codice {code}. Completa il login ufficiale.", flush=True))
            save_tokens(token_path, record)
        elif args.command == "pkce-login":
            if token_path.exists():
                raise OAuthError("existing_session_use_refresh_or_separate_state_dir")
            record = await client.pkce_login(args.callback_port, lambda url: print(
                "Apri questo URL nel browser locale:\n" + url, flush=True))
            save_tokens(token_path, record)
        else:
            record = await client.access(token_path, force=args.command == "refresh")
        if args.command == "check":
            # Never print identity claims or token values.
            result = await client.userinfo(record)
            return {"state": "ok", "userinfo_subject_present": isinstance(result.get("sub"), str),
                    "billing_access_verified": False}
        if args.command == "sync":
            if not args.resource_url or not args.resource_scope:
                raise OAuthError("authorized_resource_urls_and_scope_required")
            return await sync_resources(client, record, args.resource_url, args.resource_scope, args.data_dir)
        return {"state": "ok", "refresh_token_present": bool(record.get("refresh_token")),
                "billing_access_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["discover", "device-login", "pkce-login", "refresh", "check", "sync"])
    parser.add_argument("--client-id", help="Client registered and authorized for this integration by Edison")
    parser.add_argument("--scopes", help="Space-separated scopes authorized for the registered client")
    parser.add_argument("--state-dir", type=Path, default=Path.home() / ".local/share/edison/oauth")
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".local/share/edison/http-data")
    parser.add_argument("--callback-port", type=int, default=8765)
    parser.add_argument("--resource-url", action="append", help="Explicitly authorized Edison read-only API URL")
    parser.add_argument("--resource-scope", help="Explicitly granted billing API scope")
    args = parser.parse_args()
    os.umask(0o077)
    if args.command != "discover" and not (args.client_id and args.scopes):
        parser.error("Provide an independently authorized client ID and its scopes; no first-party client ID is assumed.")
    try:
        if args.command == "discover":
            result = asyncio.run(run(args))
        else:
            args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            if args.state_dir.is_symlink() or args.state_dir.stat().st_mode & 0o077:
                raise OAuthError("token_directory_not_private")
            with (args.state_dir / ".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = asyncio.run(run(args))
    except OAuthError as exc:
        result = {"state": "error", "reason": str(exc)}
    except KeyboardInterrupt:
        result = {"state": "interrupted"}
    except Exception as exc:
        # Exception messages may contain URL parameters or credentials.
        result = {"state": "error", "reason": type(exc).__name__}
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
