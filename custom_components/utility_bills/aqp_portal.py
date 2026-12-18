"""Read-only MyAQP transport and Portal adapter. No browser/session export.

The account-specific authorized session factory and schema are injected.
Do not register an account until both have been validated against MyAQP.
"""
import asyncio
import base64
import binascii
import json
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

import aiohttp

from .intake import MAX_PDF
from .parsers import ParseError
from .portals import DocumentContentUnavailable, ReauthenticationRequired, RemoteBill
from .supplies import normalize_contract

ENDPOINT = "https://my.aqp.it/webruntime/api/apex/execute"
LIST_LIMIT = 4_000_000
SESSION_ENDPOINT = "https://my.aqp.it/sfsites/c/_nc_external/system/security/session/SessionTimeServlet"
SESSION_CHECK_INTERVAL = 15 * 60
SESSION_RENEW_THRESHOLD = 60 * 60
SESSION_RESPONSE_LIMIT = 4096
LANGUAGES = frozenset({"it", "it_IT", "it-IT", "en", "en_US", "en-US", "en_GB", "en-GB"})


DEFAULT_LANGUAGE = "it"
DEFAULT_HTML_ENCODE = False


def billing_query(language: str = DEFAULT_LANGUAGE, *, html_encode: bool | None = DEFAULT_HTML_ENCODE) -> dict[str, str]:
    """Only for the authenticated billing client, never for login."""
    if language not in LANGUAGES:
        raise ValueError("Unsupported MyAQP language")
    query = {"language": language, "asGuest": "false"}
    if html_encode is not None:
        if type(html_encode) is not bool:
            raise ValueError("Invalid MyAQP htmlEncode")
        query["htmlEncode"] = "true" if html_encode else "false"
    return query


@dataclass(frozen=True)
class Supply:
    contract: str
    active: bool | None


class Schema(Protocol):
    """Provider mapping only. A page cursor is opaque and must remain in memory."""

    def supplies_request(self) -> dict: ...
    def supplies(self, result: object) -> Iterable[Supply]: ...
    def bills_request(self, contract: str, cursor: str | None) -> dict: ...
    def page(self, result: object) -> tuple[Iterable[RemoteBill], str | None]: ...
    def document_request(self, bill: RemoteBill) -> dict: ...


class _Expired(Exception):
    """The server rejected the current authorization with HTTP 401."""


@dataclass(frozen=True, repr=False)
class DelegatedSession:
    """Provider-created HTTP session, stable account key and Unix expiry in seconds."""

    session: aiohttp.ClientSession
    account: str
    expires_at: float


SessionFactory = Callable[[], Awaitable[aiohttp.ClientSession | DelegatedSession]]


async def _session_remaining(session: aiohttp.ClientSession, *, renew: bool = False) -> int:
    """Check an already authorized dedicated session; never follow sign-in redirects."""
    params = {"buster": str(time.time_ns() // 1_000_000)}
    if renew:
        params["updateTimedOutSession"] = "true"
    async with session.get(SESSION_ENDPOINT, params=params, allow_redirects=False,
                           headers={"Cache-Control": "no-cache", "Referer": "https://my.aqp.it/"}) as response:
        if response.status in (401, 403) or 300 <= response.status < 400:
            raise ReauthenticationRequired()
        if response.status != 200:
            raise RuntimeError("MyAQP session status unavailable")
        if response.content_type == "text/html":
            raise ReauthenticationRequired()
        raw = bytearray()
        async for part in response.content.iter_chunked(1024):
            if len(raw) + len(part) > SESSION_RESPONSE_LIMIT:
                raise ParseError("MyAQP session response too large")
            raw.extend(part)
    return parse_session_remaining(raw)


def parse_session_remaining(raw: bytes | bytearray) -> int:
    """Parse the timer from a bounded response, never execute its guard."""
    if len(raw) > SESSION_RESPONSE_LIMIT:
        raise ParseError("MyAQP session response too large")
    # Salesforce prefixes the JSON with an anti-hijacking guard. Never execute it.
    try:
        value = json.loads(raw.strip().removeprefix(b"while(1);").strip())
    except (ValueError, RecursionError):
        raise ParseError("Invalid MyAQP session response") from None
    if not isinstance(value, dict) or type(value.get("sr")) is not int:
        raise ParseError("Invalid MyAQP session timer")
    if value["sr"] <= 0:
        raise ReauthenticationRequired()
    return value["sr"]


class Access:
    """One dedicated session per account, owned and closed by this client."""

    def __init__(self, authorize: SessionFactory, *, renew: SessionFactory | None = None,
                 language: str | None = DEFAULT_LANGUAGE,
                 html_encode: bool | None = DEFAULT_HTML_ENCODE,
                 session_maintenance: bool = False):
        # Both renewal mechanisms require explicit provider support. The optional
        # idle-timer maintenance never extends the delegated grant's expiry.
        if type(session_maintenance) is not bool:
            raise ValueError("Invalid MyAQP session maintenance setting")
        self._session_maintenance = session_maintenance
        self._next_session_check = 0.0
        if html_encode is not None and language is None:
            raise ValueError("MyAQP language required with htmlEncode")
        self._query = (billing_query(language, html_encode=html_encode)
                       if language is not None else None)
        self._renew = renew
        self.renewed = False
        self._authorize = authorize
        self._session = None
        self._account = None
        self._expires_at = None
        self._blocked = False
        self._lock = asyncio.Lock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def close(self):
        async with self._lock:
            await self._close()

    async def _close(self):
        self._next_session_check = 0.0
        self._expires_at = None
        session, self._session = self._session, None
        if session is not None:
            await session.close()

    async def _open(self, factory: SessionFactory):
        grant = await factory()
        if isinstance(grant, DelegatedSession):
            self._session = grant.session
            if (not isinstance(grant.account, str) or not grant.account.strip()
                    or self._account not in (None, grant.account)
                    or type(grant.expires_at) not in (int, float)
                    or not 0 < grant.expires_at < math.inf):
                raise ReauthenticationRequired()
            self._account = grant.account
            self._expires_at = grant.expires_at
        else:
            self._session = grant
            if self._account is not None or self._session_maintenance:
                raise ReauthenticationRequired()
        if self._session is None or self._session.closed:
            raise ReauthenticationRequired()

    def _due(self):
        return self._expires_at is not None and self._expires_at <= time.time() + 30

    async def _maintain_session(self):
        if not self._session_maintenance or time.monotonic() < self._next_session_check:
            return
        remaining = await _session_remaining(self._session)
        if remaining <= SESSION_RENEW_THRESHOLD:
            renewed = await _session_remaining(self._session, renew=True)
            confirmed = await _session_remaining(self._session)
            if (renewed <= remaining or renewed <= SESSION_RENEW_THRESHOLD
                    or confirmed <= SESSION_RENEW_THRESHOLD or confirmed <= remaining):
                raise RuntimeError("MyAQP session renewal not confirmed")
            self.renewed = True
        self._next_session_check = time.monotonic() + SESSION_CHECK_INTERVAL

    async def check_authenticated(self):
        """Check the official application login flag on an authorized session."""
        return await self.read(login_status_request(), SESSION_RESPONSE_LIMIT)

    async def read(self, request: dict, limit: int):
        async with self._lock:
            if self._blocked:
                raise ReauthenticationRequired()
            try:
                async with asyncio.timeout(30):
                    if self._session is None or self._session.closed:
                        await self._close()
                        await self._open(self._authorize)
                    if not self._due():
                        await self._maintain_session()
                        if not self._due():
                            try:
                                return await self._read_once(request, limit)
                            except _Expired:
                                pass
                    if self._renew is None:
                        raise ReauthenticationRequired()
                    await self._close()
                    await self._open(self._renew)
                    if self._due():
                        raise ReauthenticationRequired()
                    await self._maintain_session()
                    if self._due():
                        raise ReauthenticationRequired()
                    try:
                        result = await self._read_once(request, limit)
                    except _Expired:
                        raise ReauthenticationRequired() from None
                    self.renewed = True
                    return result
            except ReauthenticationRequired:
                self._blocked = True
                await self._close()
                raise ReauthenticationRequired() from None
            except (aiohttp.ClientError, OSError, TimeoutError):
                raise RuntimeError("MyAQP unavailable") from None

    async def _read_once(self, request, limit):
        async with self._session.post(
            ENDPOINT, params=self._query, json=request, allow_redirects=False
        ) as response:
            if response.status == 401:
                raise _Expired()
            if response.status == 403 or 300 <= response.status < 400:
                raise ReauthenticationRequired()
            if response.status != 200 or response.content_type != "application/json":
                raise ParseError("Unexpected MyAQP response")
            raw = bytearray()
            async for part in response.content.iter_chunked(65536):
                if len(raw) + len(part) > limit:
                    raise ParseError("MyAQP response too large")
                raw.extend(part)
            result = await asyncio.to_thread(_result, raw)
            if request == login_status_request():
                if result is False:
                    raise ReauthenticationRequired()
                if result is not True:
                    raise ParseError("Invalid MyAQP login status")
            return result


def login_status_request() -> dict:
    """Observed read-only Apex check. Not an authentication or delegation grant."""
    return dict(namespace="", classname="@udd/01pTy00000dDyQy",
                method="isUserLoggedIn", isContinuation=False, cacheable=False)


def _result(raw):
    try:
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        raise ParseError("Invalid MyAQP JSON") from None
    if (not isinstance(obj, dict) or obj.get("success", True) is not True
            or obj.get("returnValue") is None):
        raise ParseError("Unexpected MyAQP envelope")
    result = obj["returnValue"]
    if isinstance(result, str) and result.lstrip().startswith(("{", "[")):
        try:
            result = json.loads(result)
        except (ValueError, RecursionError):
            raise ParseError("Invalid nested MyAQP response") from None
    if isinstance(result, dict):
        if result.get("success", True) is not True:
            raise ParseError("MyAQP operation failed")
        if "redirectUrl" in result:
            # Portal data calls must never consume a sign-in handoff.
            raise ReauthenticationRequired()
    return result


def _document(result, limit):
    """Accept one PDF only, including JSON serialized inside returnValue."""
    found = None
    pending = [(result, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 12:
            raise ParseError("MyAQP response too deep")
        if isinstance(value, dict):
            value = list(value.values())
        if isinstance(value, list):
            pending.extend((child, depth + 1) for child in value)
        elif isinstance(value, str):
            text = value.strip()
            if text.startswith(("{", "[")):
                try:
                    pending.append((json.loads(text), depth + 1))
                except (ValueError, RecursionError):
                    raise ParseError("Invalid MyAQP document wrapper") from None
                continue
            encoded = text.removeprefix("data:application/pdf;base64,")
            if not encoded.startswith("JVBERi0"):
                continue
            if found is not None or len(encoded) > 4 * ((limit + 2) // 3):
                raise ParseError("Ambiguous or oversized MyAQP document")
            try:
                found = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error):
                raise ParseError("Invalid MyAQP document encoding") from None
    if (not found or len(found) > limit or not found.startswith(b"%PDF-")
            or not found.rstrip().endswith(b"%%EOF")):
        raise DocumentContentUnavailable("Missing or incomplete MyAQP PDF")
    return found


class MyAQP:
    provider = "aqp"

    def __init__(self, access: Access, schema: Schema, selected: Iterable[str]):
        self.access = access
        self.schema = schema
        self.selected = frozenset(normalize_contract(c) for c in selected)
        self.confirmed_history = self.selected
        if "" in self.selected:
            raise ValueError("Invalid MyAQP selection")

    async def discover(self):
        result = await self.access.read(self.schema.supplies_request(), LIST_LIMIT)
        supplies = {}
        for item in self.schema.supplies(result):
            key = normalize_contract(item.contract)
            if (not key or key in supplies or
                    (item.active is not None and type(item.active) is not bool)):
                raise ParseError("Ambiguous MyAQP contract")
            supplies[key] = Supply(key, item.active)
        return list(supplies.values())

    async def check_access(self) -> dict:
        """Read-only check. Never expose identifiers or treat an unbound account as ready."""
        if not self.selected:
            return {"state": "selection_required"}
        try:
            supplies = await self.discover()
            selected = [s for s in supplies if s.contract in self.selected]
            if len(selected) != len(self.selected):
                return {"state": "selection_mismatch"}
            return {
                "state": "supply_access_verified",
                "supplies": len(supplies),
                "selected": len(selected),
                "selected_active": sum(s.active is True for s in selected),
                "selected_closed": sum(s.active is False for s in selected),
                "selected_unknown": sum(s.active is None for s in selected),
            }
        except ReauthenticationRequired:
            return {"state": "auth_required"}
        except (ValueError, TypeError, KeyError):
            return {"state": "invalid_response"}
        except RuntimeError:
            return {"state": "unavailable"}

    async def bills(self) -> AsyncIterator[RemoteBill]:
        if not self.selected:
            return
        known = {s.contract for s in await self.discover()
                 if s.active is True or s.contract in self.confirmed_history}
        if not self.selected <= known:
            raise ParseError("Selected MyAQP contract unavailable")
        for contract in sorted(self.selected):
            cursor = None
            visited = set()
            while True:
                result = await self.access.read(self.schema.bills_request(contract, cursor), LIST_LIMIT)
                bills, cursor = self.schema.page(result)
                for bill in bills:
                    if bill.contract != contract or bill.utility != "water":
                        raise ParseError("Unexpected MyAQP supply")
                    yield bill
                if cursor is None:
                    break
                if not isinstance(cursor, str) or not cursor or cursor in visited or len(visited) >= 99:
                    raise ParseError("Invalid MyAQP pagination")
                visited.add(cursor)

    async def download(self, bill: RemoteBill, *, max_bytes: int) -> bytes:
        if bill.contract not in self.selected or bill.utility != "water":
            raise ParseError("Unselected MyAQP supply")
        limit = min(MAX_PDF, max_bytes)
        if limit <= 0:
            raise ValueError("Invalid PDF size limit")
        result = await self.access.read(self.schema.document_request(bill),
                                        4 * ((limit + 2) // 3) + 1_000_000)
        return await asyncio.to_thread(_document, result, limit)
