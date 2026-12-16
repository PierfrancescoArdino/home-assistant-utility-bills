"""Native HTTP prototype; use only with an Edison-authorized OAuth registration."""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import os
from pathlib import Path
from datetime import date
import re
from urllib.parse import urlencode, urlsplit

from edison import history_coverage, project_observed_lists, write_json
from edison_models import extract_contracts, extract_invoices
from edison_oauth import OAuthClient, OAuthError, discover, https_url, json_request, login_allowed, save_tokens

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
        for name, result in project_observed_lists(payload, url):
            capture.setdefault(name, []).append(result)
    contracts = extract_contracts(capture)
    invoices = extract_invoices(capture)
    state = "ok" if contracts.contracts and invoices.lists and not contracts.invalid and not contracts.conflicts and not invoices.invalid else "partial"
    if capture:
        write_json(directory / ("last-capture.json" if state == "ok" else "partial-capture.json"), capture)
    return {"state": state, "contracts": contracts.summary(), "invoices": invoices.summary()}


async def sync_history(client, record, scope, directory, contracts_url, history_base,
                       start, end, page_size=12, max_pages=50, include_inactive=False):
    """Fetch bounded, read-only history using an authorized OAuth registration.

    Endpoint URLs must be explicitly supplied by the operator. Contract IDs
    are obtained only from the authorized account's contract response.
    """
    validate_resource_scope(record, scope)
    contracts_url = resource_url(contracts_url)
    history_base = resource_url(history_base).rstrip("/")
    if urlsplit(contracts_url).path not in {
        "/api-b2c/contratti/v1/recuperoLista",
        "/api-b2c/contratti/v2/recuperoListaQuotation",
    } or urlsplit(history_base).path != "/api-b2c/verifiche/v1/recuperoListaBollette":
        raise OAuthError("unexpected_history_resource")
    try:
        start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
    except (ValueError, TypeError):
        raise OAuthError("invalid_history_period") from None
    if start_date.isoformat() != start or end_date.isoformat() != end or start_date > end_date:
        raise OAuthError("invalid_history_period")
    if not 1 <= page_size <= 100 or not 1 <= max_pages <= 100:
        raise OAuthError("invalid_history_limits")
    headers = {"Authorization": "Bearer " + record["access_token"]}
    payload = await json_request(client.session, "GET", contracts_url, headers=headers)
    capture = {"contracts": [item for name, item in project_observed_lists(payload, contracts_url)
                              if name == "contracts"], "bills": []}
    contracts = extract_contracts(capture)
    if not contracts.lists or contracts.invalid or contracts.conflicts:
        raise OAuthError("invalid_contract_list")
    selected = [c for c in contracts.contracts if include_inactive or c.active is True]
    if len(selected) > 100 or any(not re.fullmatch(r"[0-9]{1,32}", c.contract_id) for c in selected):
        raise OAuthError("invalid_contract_selection")
    incomplete = False
    pages_requested = 0
    for contract in selected:
        total = None
        seen_numbers = set()
        for index in range(max_pages):
            if pages_requested >= max_pages:
                incomplete = True
                break
            query = urlencode({"inizioPeriodo": start, "finePeriodo": end,
                               "numElemPagina": page_size, "numPagina": index})
            url = history_base + "/" + contract.contract_id + "?" + query
            payload = await json_request(client.session, "GET", url, headers=headers)
            pages_requested += 1
            lists = [item for name, item in project_observed_lists(payload, url) if name == "bills"]
            if len(lists) != 1:
                incomplete = True
                break
            page = lists[0]
            capture["bills"].append(page)
            reported = page.get("numtotalebollette")
            rows = page["bollette"]
            if type(reported) is not int or reported < 0 or (total is not None and total != reported):
                incomplete = True
                break
            total = reported
            if len(rows) != min(page_size, max(0, total - index * page_size)):
                incomplete = True
                break
            numbers = [r.get("numerobolletta") if isinstance(r, dict) else None for r in rows]
            # Detect repeated pages but retain all observations for downstream reconciliation.
            if any(not isinstance(n, str) or not n for n in numbers) or len(set(numbers)) != len(numbers) or seen_numbers.intersection(numbers):
                incomplete = True
                break
            seen_numbers.update(numbers)
            if (index + 1) * page_size >= total:
                break
        else:
            incomplete = True
    invoices = extract_invoices(capture)
    coverage = history_coverage(capture["bills"])
    matches = invoices.summary()["request_contract_matches"]
    state = "ok" if (not incomplete and selected and not invoices.invalid
                     and all(k == "unique" for k in matches)
                     and coverage["supply_periods_with_all_reported_pages"] == len(selected)) else "partial"
    write_json(directory / ("last-capture.json" if state == "ok" else "partial-capture.json"), capture)
    return {"state": state, "contracts": contracts.summary(), "invoices": invoices.summary(),
            "selected_contracts": len(selected), "pages_requested": pages_requested,
            "history_coverage": coverage}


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
            if not login_allowed(token_path, args.client_id):
                raise OAuthError("existing_session_use_refresh_or_separate_state_dir")
            record = await client.device_login(lambda url, code: print(
                f"Apri {url} e inserisci il codice {code}. Completa il login ufficiale.", flush=True))
            save_tokens(token_path, record)
        elif args.command == "pkce-login":
            if not login_allowed(token_path, args.client_id):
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
        if args.command == "history":
            if not all((args.contracts_url, args.history_base, args.resource_scope, args.start, args.end)):
                raise OAuthError("authorized_history_configuration_required")
            return await sync_history(client, record, args.resource_scope, args.data_dir,
                                      args.contracts_url, args.history_base, args.start, args.end,
                                      args.page_size, args.max_pages, args.include_inactive)
        if args.command == "sync":
            if not args.resource_url or not args.resource_scope:
                raise OAuthError("authorized_resource_urls_and_scope_required")
            return await sync_resources(client, record, args.resource_url, args.resource_scope, args.data_dir)
        return {"state": "ok", "refresh_token_present": bool(record.get("refresh_token")),
                "billing_access_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["discover", "device-login", "pkce-login", "refresh", "check", "sync", "history"])
    parser.add_argument("--client-id", help="Client registered and authorized for this integration by Edison")
    parser.add_argument("--scopes", help="Space-separated scopes authorized for the registered client")
    parser.add_argument("--state-dir", type=Path, default=Path.home() / ".local/share/edison/oauth")
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".local/share/edison/http-data")
    parser.add_argument("--callback-port", type=int, default=8765)
    parser.add_argument("--resource-url", action="append", help="Explicitly authorized Edison read-only API URL")
    parser.add_argument("--resource-scope", help="Explicitly granted billing API scope")
    parser.add_argument("--contracts-url", help="Authorized contract-list URL")
    parser.add_argument("--history-base", help="Authorized history endpoint base URL")
    parser.add_argument("--start", help="History start date YYYY-MM-DD")
    parser.add_argument("--end", help="History end date YYYY-MM-DD")
    parser.add_argument("--page-size", type=int, default=12)
    parser.add_argument("--max-pages", type=int, default=50, help="Total request limit for invoice pages")
    parser.add_argument("--include-inactive", action="store_true")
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
