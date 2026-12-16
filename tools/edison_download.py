"""Native HTTP PDF delivery for the owner's currently authorized access token.

Dry run by default. Only invoices returned by the live account history are
eligible. No refresh, cookie import, credential persistence or retries.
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

from edison import save_pdf
from edison_access_probe import fetch_pdf, probe_history
from edison_models import extract_invoices, request_match
from edison_oauth import OAuthError


def document_plan(capture):
    invoices = extract_invoices(capture)
    if invoices.invalid:
        raise ValueError("invalid_invoice_rows")
    plan = {}
    for invoice in invoices.invoices:
        if request_match(invoice, invoices.contracts) != "unique":
            raise ValueError("unverified_invoice_contract")
        if not re.fullmatch(r"[0-9]{1,32}", invoice.number):
            raise ValueError("invalid_invoice_number")
        document = invoice.number.lstrip("0")
        if not document:
            raise ValueError("invalid_document_number")
        key = (invoice.request_contract_id, document)
        if key in plan and plan[key] != invoice.number:
            raise ValueError("ambiguous_document_number")
        plan[key] = invoice.number
    return list(plan)


async def deliver(session, token, start, end, inbox, download=False, limit=12):
    if not 1 <= limit <= 24:
        raise ValueError("invalid_limit")
    capture = {}
    history = await probe_history(session, token, start, end, capture_out=capture)
    if history["state"] != "ok" or not history.get("all_reported_pages_received"):
        return {"state": "stopped", "reason": "history_not_complete", "history": history}
    plan = document_plan(capture)
    report = {"state": "ok", "history_rows": history["invoice_rows"],
              "document_candidates": len(plan), "download_requested": download,
              "downloaded": 0, "document_type": "synthetic"}
    if not download:
        return report
    if len(plan) > limit:
        return {**report, "state": "stopped", "reason": "document_limit_exceeded"}
    inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    if inbox.is_symlink() or not inbox.is_dir() or inbox.stat().st_mode & 0o077:
        raise ValueError("inbox_not_private")
    for contract, document in plan:
        try:
            pdf = await fetch_pdf(session, token, document, contract)
            save_pdf(inbox, pdf)
            report["downloaded"] += 1
        except (OAuthError, ValueError, OSError) as exc:
            reason = str(exc)
            report.update(state="stopped", reason=reason if re.fullmatch(r"http_[0-9]{3}", reason)
                          else "document_failed")
            break
    return report


async def run(args, token):
    import aiohttp
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30),
                                     trust_env=False, cookie_jar=aiohttp.DummyCookieJar()) as session:
        return await deliver(session, token, args.start, args.end, args.inbox,
                             args.download, args.limit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--inbox", type=Path, default=Path.home() / ".local/share/edison/http-inbox")
    parser.add_argument("--download", action="store_true", help="Download and save the complete selected history")
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()
    os.umask(0o077)
    if not sys.stdin.isatty():
        print(json.dumps({"state": "error", "reason": "interactive_terminal_required"}))
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            token = getpass("Access token della tua sessione (input nascosto): ").strip()
        result = asyncio.run(run(args, token))
    except (KeyboardInterrupt, EOFError):
        result = {"state": "interrupted"}
    except OAuthError as exc:
        reason = str(exc)
        result = {"state": "stopped", "reason": reason if re.fullmatch(r"http_[0-9]{3}", reason) else "request_failed"}
    except Exception as exc:
        result = {"state": "error", "reason": type(exc).__name__}
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
