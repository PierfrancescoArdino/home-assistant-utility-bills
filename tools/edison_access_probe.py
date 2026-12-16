"""One-shot diagnostic for the account owner's manually obtained access token.

Do not use another person's credentials. No login, refresh, cookie import,
browser impersonation, redirects, retries, or token persistence.
Stop if the server refuses access. A successful response is not evidence
that the provider supports third-party applications.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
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


async def probe_history(session, token, start, end, *, capture_out=None):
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
    if capture_out is not None:
        capture_out.update(capture)
    return {"state": "ok" if not invoices.invalid and matches.get("unique", 0) == rows else "partial",
            "active_contracts": len(selected), "pages_requested": len(selected),
            "invoice_rows": rows, "reported_total": sum(totals),
            "all_reported_pages_received": all(n <= 12 for n in totals),
            "request_contract_matches": matches}


MAX_PDF_RESPONSE = 24 * 1024 * 1024


def decode_pdf_response(raw):
    if len(raw) > MAX_PDF_RESPONSE:
        raise ValueError("pdf_response_too_large")
    try:
        encoded = json.loads(raw)
        if not isinstance(encoded, str):
            raise ValueError("unexpected_pdf_response")
        pdf = base64.b64decode(encoded, validate=True)
    except (ValueError, UnicodeError, binascii.Error):
        raise ValueError("invalid_pdf_response") from None
    if not re.match(rb"%PDF-[0-9]\.[0-9]", pdf) or not pdf.rstrip().endswith(b"%%EOF"):
        raise ValueError("invalid_pdf_markers")
    return pdf


async def fetch_pdf(session, token, document_id, contract_id):
    """Fetch one synthetic PDF for a caller-verified account invoice."""
    validate_token(token)
    if not all(re.fullmatch(r"[0-9]{1,32}", v) for v in (document_id, contract_id)):
        raise ValueError("invalid_document_selection")
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    url = ("https://www.edisonenergia.it/api-b2c/downloads/v1/bolletta/"
           + document_id + "?" + urlencode({"flagSintesiDettaglio": "S",
                                          "tipologia": "COMMODITY", "codiceContratto": contract_id}))
    async with session.post(url, headers={**headers, "Content-Type": "application/json"},
                            data=b"", allow_redirects=False) as response:
        if response.status != 200:
            raise OAuthError(f"http_{response.status}")
        if response.content_type != "application/json":
            raise OAuthError("unexpected_content_type")
        raw = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            if len(raw) + len(chunk) > MAX_PDF_RESPONSE:
                raise OAuthError("pdf_response_too_large")
            raw.extend(chunk)
        pdf = decode_pdf_response(raw)
    return pdf


async def probe_pdf(session, token, document_id, contract_id):
    """Retrieve exactly one synthetic invoice selected in the owner's portal.

    The document identifier is supplied from an observed download, not guessed
    from invoice numbers. Confirm the contract against the account list.
    No credentials or document bytes are persisted.
    """
    validate_token(token)
    if not all(re.fullmatch(r"[0-9]{1,32}", v) for v in (document_id, contract_id)):
        raise ValueError("invalid_document_selection")
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    contracts_url = RESOURCES[0][1]
    payload = await json_request(session, "GET", contracts_url, headers=headers)
    contracts = extract_contracts({"contracts": [item for name, item in
                                  project_observed_lists(payload, contracts_url) if name == "contracts"]})
    if contracts.invalid or contracts.conflicts or not any(c.contract_id == contract_id for c in contracts.contracts):
        return {"state": "stopped", "reason": "contract_not_verified"}
    try:
        pdf = await fetch_pdf(session, token, document_id, contract_id)
    except OAuthError as exc:
        return {"state": "stopped", "reason": str(exc)}
    return {"state": "ok", "contract_verified": True, "document_type": "synthetic",
            "encoding": "base64_json_string", "pdf_bytes": len(pdf),
            "pdf_header_valid": True, "pdf_eof_present": True, "saved": False}


async def run(token, history=None, document=None):
    import aiohttp
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=20), trust_env=False,
        cookie_jar=aiohttp.DummyCookieJar(),
    ) as session:
        if document:
            return await probe_pdf(session, token, *document)
        return await probe_history(session, token, *history) if history else await probe(session, token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--pdf", action="store_true", help="Test one document selected manually in your portal")
    modes.add_argument("--history", nargs=2, metavar=("START", "END"), help="First page per active contract; dates YYYY-MM-DD")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        print(json.dumps({"state": "error", "reason": "interactive_terminal_required"}))
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            token = getpass("Access token della tua sessione (input nascosto): ").strip()
        document = None
        if args.pdf:
            document = (input('ID del documento selezionato nel tuo portale: ').strip(),
                        input('Codice contratto associato: ').strip())
        result = asyncio.run(run(token, args.history, document))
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
