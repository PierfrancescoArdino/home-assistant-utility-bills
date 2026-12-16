"""One-shot diagnostic for the account owner's manually obtained access token.

Do not use another person's credentials. No login, refresh, cookie import,
browser impersonation, redirects, retries, or token persistence.
Stop if the server refuses access. A successful response is not evidence
that the provider supports third-party applications.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import date
from getpass import getpass, GetPassWarning
import json
import re
import sys
import warnings
from urllib.parse import urlencode

from edison import project_observed_lists
from edison_models import extract_contracts, extract_invoices
from edison_oauth import json_request, OAuthError

RESOURCES = (
    ("contracts", "https://www.edisonenergia.it/api-b2c/contratti/v1/recuperoLista"),
    ("bills", "https://www.edisonenergia.it/api-b2c/epayment/v1/bills?tipologia=PAGATE_RECENTEMENTE"),
)


def validate_token(token):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token) or len(token) > 16384:
        raise ValueError("invalid_access_token_format")


async def probe(session, token):
    validate_token(token)
    reports = []
    for expected, url in RESOURCES:
        try:
            payload = await json_request(session, "GET", url, headers={
                "Authorization": "Bearer " + token, "Accept": "application/json",
            })
        except OAuthError as exc:
            # Only known, non-sensitive classifications leave the process.
            reason = str(exc)
            report = {"resource": expected, "state": "rejected",
                      "reason": reason if re.fullmatch(r"http_[0-9]{3}", reason) else "request_failed"}
            reports.append(report)
            break
        lists = [item for name, item in project_observed_lists(payload, url) if name == expected]
        if not lists:
            reports.append({"resource": expected, "state": "unexpected_response"})
            break
        reports.append({"resource": expected, "state": "ok",
                        "rows": sum(len(item["contratti" if expected == "contracts" else "bollette"])
                                    for item in lists)})
    return {"state": "ok" if len(reports) == len(RESOURCES) and all(r["state"] == "ok" for r in reports)
            else "stopped", "resources": reports}


async def probe_history(session, token, start, end):
    """Check first history page per active contract, without retaining data."""
    validate_token(token)
    if date.fromisoformat(start).isoformat() != start or date.fromisoformat(end).isoformat() != end or start > end:
        raise ValueError("invalid_period")
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    contracts_url = RESOURCES[0][1]
    payload = await json_request(session, "GET", contracts_url, headers=headers)
    capture = {"contracts": [item for name, item in project_observed_lists(payload, contracts_url)
                              if name == "contracts"], "bills": []}
    contracts = extract_contracts(capture)
    if not contracts.lists or contracts.invalid or contracts.conflicts:
        return {"state": "stopped", "reason": "invalid_contract_list"}
    selected = [c for c in contracts.contracts if c.active is True]
    if not selected or len(selected) > 10 or any(not re.fullmatch(r"[0-9]{1,32}", c.contract_id) for c in selected):
        return {"state": "stopped", "reason": "no_valid_active_contract_selection"}
    query = urlencode({"inizioPeriodo": start, "finePeriodo": end,
                       "numElemPagina": 12, "numPagina": 0})
    totals = []
    for contract in selected:
        url = ("https://www.edisonenergia.it/api-b2c/verifiche/v1/recuperoListaBollette/"
               + contract.contract_id + "?" + query)
        payload = await json_request(session, "GET", url, headers=headers)
        pages = [item for name, item in project_observed_lists(payload, url) if name == "bills"]
        if len(pages) != 1:
            return {"state": "stopped", "reason": "unexpected_history_response"}
        page = pages[0]
        capture["bills"].append(page)
        total = page.get("numtotalebollette")
        if type(total) is not int or total < 0 or len(page["bollette"]) != min(total, 12):
            return {"state": "stopped", "reason": "unexpected_history_count"}
        totals.append(total)
    invoices = extract_invoices(capture)
    matches = invoices.summary()["request_contract_matches"]
    rows = sum(len(p["bollette"]) for p in capture["bills"])
    return {"state": "ok" if not invoices.invalid and matches.get("unique", 0) == rows else "partial",
            "active_contracts": len(selected), "pages_requested": len(selected),
            "invoice_rows": rows, "reported_total": sum(totals),
            "all_reported_pages_received": all(n <= 12 for n in totals),
            "request_contract_matches": matches}


async def run(token, history=None):
    import aiohttp
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=20), trust_env=False,
        cookie_jar=aiohttp.DummyCookieJar(),
    ) as session:
        return await probe_history(session, token, *history) if history else await probe(session, token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", nargs=2, metavar=("START", "END"), help="First page per active contract; dates YYYY-MM-DD")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        print(json.dumps({"state": "error", "reason": "interactive_terminal_required"}))
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            token = getpass("Access token della tua sessione (input nascosto): ").strip()
        result = asyncio.run(run(token, args.history))
    except OAuthError as exc:
        reason = str(exc)
        result = {"state": "stopped", "reason": reason if re.fullmatch(r"http_[0-9]{3}", reason) else "request_failed"}
    except (KeyboardInterrupt, EOFError):
        result = {"state": "interrupted"}
    except Exception as exc:
        # Never emit exceptions, request URLs, response bodies or tokens.
        result = {"state": "error", "reason": type(exc).__name__}
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
