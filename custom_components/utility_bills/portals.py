"""Read-only contract for authenticated portal clients. No credentials in the ledger."""
import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from hashlib import sha256
from typing import Protocol

from .intake import MAX_PDF, reconcile
from .parsers import ParseError, parse_pdf
from .registry import normalize_contract


@dataclass(frozen=True)
class RemoteBill:
    contract: str
    utility: str
    number: str
    document_id: str


class Portal(Protocol):
    provider: str

    def bills(self) -> AsyncIterator[RemoteBill]:
        """Iterate all supplies, handling pagination within the client."""
        ...

    async def download(self, bill: RemoteBill, *, max_bytes: int) -> bytes:
        """Stream a single original, aborting at the size limit."""
        ...


async def pull(client: Portal, seen: set[str], *, limit=25):
    """Yield validated records. Persist the UID only after committing its record.

    Scope seen to one portal account. The caller owns persistence and locking.
    No session material, download URLs or supplier payment state are imported.
    """
    pending = set()
    async for bill in client.bills():
        contract = normalize_contract(bill.contract)
        if not contract or not bill.number or not bill.document_id:
            raise ParseError("Missing portal identity")
        uid = sha256(repr((client.provider, contract, bill.utility, bill.number,
                           bill.document_id)).encode()).hexdigest()
        if uid in seen or uid in pending:
            continue
        if len(pending) >= limit:
            break
        pending.add(uid)
        pdf = await client.download(bill, max_bytes=MAX_PDF)
        if not pdf.startswith(b"%PDF-") or len(pdf) > MAX_PDF:
            raise ParseError("Invalid portal PDF")
        record = await asyncio.to_thread(parse_pdf, pdf)
        def number(value):
            if client.provider == "aqp" and value.isdigit():
                return value.lstrip("0") or "0"
            return value
        if (record["provider"] != client.provider or record["utility"] != bill.utility
                or normalize_contract(record["contract_id"]) != contract
                or number(record["number"]) != number(bill.number)):
            raise ParseError("Portal and PDF identities disagree")
        yield uid, record, pdf


def store_bill(db, source_id, item, write_pdf):
    """Run inside the same ledger transaction as other imports."""
    uid, record, pdf = item
    return reconcile(db, record, pdf, source_id, uid, write_pdf)
