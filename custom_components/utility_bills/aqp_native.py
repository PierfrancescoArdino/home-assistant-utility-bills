"""One owner-authorized MyAQP account. No browser, HAR or filesystem inbox."""
import asyncio
import json
import re
import time

import aiohttp

from .aqp_portal import (Access, DelegatedSession, MyAQP, SESSION_RENEW_THRESHOLD,
                         _session_remaining)
from .aqp_schema import BillingSchema, HISTORY, PDF, SUPPLIES, history_date
from .supplies import normalize_contract
from .portals import ReauthenticationRequired

SOURCE = "aqp_native"
HOME = "https://my.aqp.it/"


def credentials(values, previous=None):
    """Allow only the three billing methods and one user-supplied session."""
    raw = values.get("mapping", "").strip()
    if len(raw) > 16000:
        raise ValueError("Invalid mapping")
    mapping = json.loads(raw) if raw else (previous or {})
    accounts, classes = mapping["accounts"], mapping["classes"]
    if (not isinstance(accounts, list) or not 1 <= len(accounts) <= 100
            or not isinstance(classes, dict) or set(classes) != {SUPPLIES, HISTORY, PDF}
            or not all(isinstance(v, str) and re.fullmatch(r"@udd/[A-Za-z0-9_.$/-]{1,250}", v)
                       for v in classes.values())):
        raise ValueError("Invalid mapping")
    schema = BillingSchema(accounts, classes)
    sid, csrf = values["session"], values["csrf"]
    if (not re.fullmatch(r"[a-zA-Z0-9.!_~%+/=-]{12,4096}", sid)
            or not re.fullmatch(r"[!-~]{8,8192}", csrf)):
        raise ValueError("Invalid authorization")
    return dict(accounts=schema.accounts, classes=schema.classes, session=sid, csrf=csrf,
                maintain=values.get("maintain") is True)


def last_year(today):
    """Rolling calendar year, including the boundary and handling leap days."""
    try:
        return today.replace(year=today.year - 1)
    except ValueError:
        return today.replace(year=today.year - 1, day=28)


def known_invoice_dates(rows):
    """Use confirmed originals only, including archived/removed invoices."""
    result = {}
    conflicts = set()
    for _, row in rows:
        number = str(row.get("number", ""))
        contract = normalize_contract(row.get("contract_id"))
        issued = history_date(row.get("issued"))
        if (row.get("provider") != "aqp" or row.get("utility") != "water"
                or not row.get("document") or not contract or not number.isdigit() or not issued):
            continue
        key = (contract, number.lstrip("0") or "0")
        previous = result.setdefault(contract, {}).get(key[1])
        if previous is not None and previous != issued:
            conflicts.add(key)
        result[contract][key[1]] = issued
    for contract, number in conflicts:
        result[contract].pop(number, None)
    return result


def client(secret, selected=(), *, issued_since=None, known_issued=None):
    schema = BillingSchema(secret["accounts"], secret["classes"],
                           issued_since=issued_since, known_issued=known_issued)

    async def authorize():
        session = aiohttp.ClientSession(
            cookie_jar=aiohttp.DummyCookieJar(), trust_env=False,
            headers={"Cookie": "sid=" + secret["session"], "CSRF-Token": secret["csrf"],
                     "Origin": HOME[:-1], "Referer": HOME},
            timeout=aiohttp.ClientTimeout(total=25))
        try:
            remaining = await _session_remaining(session)
            if secret["maintain"] and remaining <= SESSION_RENEW_THRESHOLD:
                renewed = await _session_remaining(session, renew=True)
                confirmed = await _session_remaining(session)
                if min(renewed, confirmed) <= SESSION_RENEW_THRESHOLD:
                    raise RuntimeError("Unconfirmed MyAQP renewal")
                remaining = confirmed
            return DelegatedSession(session, SOURCE, time.time() + remaining)
        except BaseException:
            await session.close()
            raise

    return MyAQP(Access(authorize), schema, selected)


async def discover(secret):
    portal = client(secret)
    async with portal.access, asyncio.timeout(35):
        rows = await portal.discover()
        if not rows:
            raise ReauthenticationRequired()
        return rows


def sync_failure(exc, stats):
    """Fixed diagnostic codes only; never disclose account data or responses."""
    from .portals import DocumentUnavailable, ParseError
    if isinstance(exc, DocumentUnavailable):
        return "pdf_http_" + str(exc.status)
    if isinstance(exc, TimeoutError):
        return "scan_timeout"
    if isinstance(exc, ParseError):
        known = {
            "Missing or incomplete MyAQP PDF": "pdf_missing_or_incomplete",
            "Invalid MyAQP document encoding": "pdf_invalid_encoding",
            "Ambiguous or oversized MyAQP document": "pdf_ambiguous_or_oversized",
            "Unexpected MyAQP response": "response_invalid",
            "MyAQP response too large": "response_too_large",
        }
        if str(exc) in known:
            return known[str(exc)]
    if isinstance(exc, RuntimeError) and str(exc) == "MyAQP unavailable":
        return "network_unavailable"
    if stats.get("pdf_attempts", 0) > stats.get("pdf_ok", 0):
        return "pdf_invalid_or_unavailable"
    return "portal_invalid_or_storage"
