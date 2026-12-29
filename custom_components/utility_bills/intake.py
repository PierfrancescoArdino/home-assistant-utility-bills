"""Source adapters and the shared reconciliation path."""
from hashlib import sha256
from dataclasses import dataclass
from typing import Callable
from . import mailbox
from .parsers import parse_pdf, parse_message, message_parts, attachment
from .registry import add_provenance, invoice_identity
from .supplies import allocate_new
from .ledger import ingest
from .management import event

MAX_PDF = 15_000_000


def folder_fetch(directory, seen, include_name=False):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    found = []
    batch_bytes = 0
    for path in sorted(directory.glob("*.pdf")):
        if path.is_symlink() or not path.is_file():
            continue
        stat = path.stat()
        uid = sha256(f"{path.name}|{stat.st_mtime_ns}|{stat.st_size}".encode()).hexdigest()
        if uid not in seen:
            size = stat.st_size if 0 < stat.st_size <= MAX_PDF else 0
            if batch_bytes + size > 2 * MAX_PDF:
                break
            payload = path.read_bytes() if size else None
            batch_bytes += size
            found.append((uid, payload, path.name) if include_name else (uid, payload))
            if len(found) >= 25:
                break
    return found


def portal_health(directory):
    import json
    import time
    try:
        path = directory / "myaqp" / "portal-status.json"
        if path.is_symlink() or path.stat().st_size > 2048:
            return "error"
        report = json.loads(path.read_text())
        if time.time() - float(report["checked"]) > 86400:
            return "stale"
        state = report["state"]
        return state if state in ("ok","auth_required","check_layout","error") else "error"
    except (OSError,ValueError,TypeError,KeyError):
        return "waiting_worker"


@dataclass(frozen=True)
class SourceAdapter:
    fetch: Callable
    decode: Callable
    original: Callable


def email_original(raw):
    try:
        msg, _ = message_parts(raw)
        return attachment(msg)
    except ValueError:
        return None


def pdf_inbox(subfolder):
    def fetch(source, seen, directory):
        return folder_fetch(directory / subfolder, seen)

    return SourceAdapter(fetch, lambda raw: (parse_pdf(raw), raw),
                         lambda raw: raw if raw.startswith(b"%PDF-") else None)


SOURCES = {
    "imap": SourceAdapter(lambda source, seen, _: mailbox.fetch(source, seen), parse_message, email_original),
    "folder": pdf_inbox(""),
    "myaqp": pdf_inbox("myaqp"),
}


def read_source(source, seen, directory, include_name=False):
    if include_name and source.get("kind") in ("folder", "myaqp"):
        return folder_fetch(directory / ("myaqp" if source["kind"] == "myaqp" else ""), seen, True)
    return SOURCES[source.get("kind", "imap")].fetch(source, seen, directory)


def decode(source, raw):
    if raw is None:
        raise ValueError("Missing or oversized document")
    return SOURCES[source.get("kind", "imap")].decode(raw)


def candidate_pdf(source, raw):
    return SOURCES[source.get("kind", "imap")].original(raw) if raw else None


def reconcile(db, record, pdf, origin, uid, write_pdf, *, allocation=None, actor=None):
    if pdf is not None:
        record = dict(record, pdf_sha256=sha256(pdf).hexdigest())
    key, row = invoice_identity(db, record)
    if key in db.get("removed", {}):
        if origin == "manual":
            raise ValueError("Restore the removed invoice before attaching a document")
        add_provenance(row, origin, uid)
        return key
    if row is None:
        if allocation is None:
            allocation = allocate_new(record, db["supplies"])
        name = write_pdf(key, pdf) if pdf is not None else None
        ingest(db["invoices"], record, allocation["percent"], name, key=key)
        row = db["invoices"][key]
        row.update(allocation, archived=False, revision=0, audit=[], payments=[], supplier_paid_cents=None)
        event(row, "manual_import" if origin == "manual" else "import", actor)
        # New invoices enter the export queue only under a configured routing policy.
        routes = db.get("drive_routes", {})
        from .drive import route_scope
        row["export_enabled"] = route_scope(row, routes) in routes
        if routes and not row["export_enabled"] and not row.get("supply_id"):
            row["export_on_assignment"] = list(routes)
    elif pdf is not None and not row.get("document"):
        row["document"] = write_pdf(key, pdf)
        row["pdf_sha256"] = record["pdf_sha256"]
        if record.get("original_filename"):
            row["original_filename"] = record["original_filename"]
        event(row, "attach_original", actor)
    if pdf and row.get("pdf_sha256") == record["pdf_sha256"] and record.get("original_filename") and not row.get("original_filename") and not row.get("drive_export"):
        row["original_filename"] = record["original_filename"]
    if pdf and row.get("pdf_sha256") == record["pdf_sha256"] and origin != "manual":
        from .consumption import enrich
        enrich(row, pdf)
    add_provenance(row, origin, uid)
    return key
