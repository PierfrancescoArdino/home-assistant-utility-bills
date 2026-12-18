"""One owner-authorized MyAQP account. No browser, HAR or filesystem inbox."""
import asyncio
import json
import re
import time

import aiohttp

from .aqp_portal import (Access, DelegatedSession, MyAQP, SESSION_RENEW_THRESHOLD,
                         _session_remaining)
from .aqp_schema import BillingSchema, HISTORY, PDF, SUPPLIES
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


def client(secret, selected=()):
    schema = BillingSchema(secret["accounts"], secret["classes"])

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
