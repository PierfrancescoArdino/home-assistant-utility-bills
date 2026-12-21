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
    contract: str  # Supply point (POD/PDR for energy), not the sales contract number.
    utility: str
    number: str
    document_id: str
    amount_cents: int | None = None  # Original amount due, not outstanding balance.
    due: str | None = None  # ISO date
    supplier_paid: bool | None = None  # Observation only, never a reimbursement.
    issued: str | None = None


class ReauthenticationRequired(Exception):
    """Stop polling until a new authorized client is bound."""


class DocumentUnavailable(Exception):
    """Report only a numeric status. Never include a URL or provider response."""

    def __init__(self, status):
        self.status = status if type(status) is int and 100 <= status <= 599 else 0
        super().__init__(self.status)


class DocumentContentUnavailable(ParseError):
    """An individual original is absent or incomplete, not an expired session."""


class Portal(Protocol):
    provider: str

    def bills(self) -> AsyncIterator[RemoteBill]:
        """Iterate all supplies, handling pagination within the client."""
        ...

    async def download(self, bill: RemoteBill, *, max_bytes: int) -> bytes:
        """Stream a single original, aborting at the size limit."""
        ...


def bill_uid(provider, bill):
    contract = normalize_contract(bill.contract)
    return sha256(repr((provider, contract, bill.utility, bill.number,
                        bill.document_id)).encode()).hexdigest()


async def pull(client: Portal, seen: set[str], *, limit=25, isolate_invalid=False, stats=None):
    """Yield validated records. Persist the UID only after committing its record.

    Scope seen to one portal account. The caller owns persistence and locking.
    No session material, download URLs or supplier payment state are imported.
    """
    # Optional per-cycle diagnostic: fixed counters only, never provider data.
    counts = dict(rows=0, already_seen=0, duplicate_rows=0, pdf_attempts=0,
                  pdf_ok=0, pdf_http_errors={}, validation_errors=0, batch_limit=False)
    if stats is not None:
        stats.clear()
        stats.update(counts)
        counts = stats
    pending = set()
    first_failure = None
    consecutive_failure_count = 0
    async for bill in client.bills():
        counts['rows'] += 1
        contract = normalize_contract(bill.contract)
        if not contract or not bill.number or not bill.document_id:
            raise ParseError("Missing portal identity")
        uid = bill_uid(client.provider, bill)
        if uid in seen:
            counts['already_seen'] += 1
            continue
        if uid in pending:
            counts['duplicate_rows'] += 1
            continue
        if len(pending) >= limit:
            counts['batch_limit'] = True
            break
        pending.add(uid)
        counts['pdf_attempts'] += 1
        try:
            pdf = await client.download(bill, max_bytes=MAX_PDF)
        except DocumentContentUnavailable as exc:
            counts['pdf_missing'] = counts.get('pdf_missing', 0) + 1
            if not isolate_invalid:
                raise
            if first_failure is None:
                first_failure = exc
            consecutive_failure_count = 0
            continue
        except DocumentUnavailable as exc:
            status = str(exc.status)
            counts['pdf_http_errors'][status] = counts['pdf_http_errors'].get(status, 0) + 1
            # A missing original (404/410) is document-specific, not evidence of
            # an expired grant. Keep scanning within the existing per-cycle bound.
            # Stop on systemic errors, redirects, rate limits or repeated 422/500.
            if not isolate_invalid or exc.status not in (404, 410, 422, 500):
                raise
            if exc.status in (404, 410):
                consecutive_failure_count = 0
            else:
                consecutive_failure_count += 1
                if consecutive_failure_count >= 2:
                    raise
            if first_failure is None:
                first_failure = DocumentUnavailable(exc.status)
            continue
        consecutive_failure_count = 0
        if not pdf.startswith(b"%PDF-") or len(pdf) > MAX_PDF:
            raise ParseError("Invalid portal PDF")
        counts['pdf_ok'] += 1
        try:
            if client.provider == "edison" and hasattr(client, "validate"):
                record = await asyncio.to_thread(client.validate, bill, pdf)
            else:
                record = await asyncio.to_thread(validate_document, client.provider, bill, pdf)
        except ValueError:
            counts['validation_errors'] += 1
            if not isolate_invalid:
                raise
            yield uid, None, pdf
            continue
        yield uid, record, pdf
    if first_failure is not None:
        # Keep the source in error and the failed UID eligible for a later sync.
        raise first_failure


def validate_document(provider, bill, pdf):
    def number(value):
        if provider == "aqp" and value.isdigit():
            return value.lstrip("0") or "0"
        return value

    record = parse_pdf(pdf)
    if (record["provider"] != provider or record["utility"] != bill.utility
            or normalize_contract(record["contract_id"]) != normalize_contract(bill.contract)
            or number(record["number"]) != number(bill.number)):
        raise ParseError("Portal and PDF identities disagree")
    if (bill.amount_cents is not None
            and record.get("due_cents", record["amount_cents"]) != bill.amount_cents):
        raise ParseError("Portal and PDF amounts disagree")
    if bill.issued is not None and record["issued"] != bill.issued:
        raise ParseError("Portal and PDF issue dates disagree")
    if bill.due is not None and record["due"] != bill.due:
        raise ParseError("Portal and PDF due dates disagree")
    if type(bill.supplier_paid) is bool:
        record["portal_paid_at_import"] = bill.supplier_paid
    return record


def store_bill(db, source_id, item, write_pdf):
    """Run inside the same ledger transaction as other imports."""
    uid, record, pdf = item
    return reconcile(db, record, pdf, source_id, uid, write_pdf)
