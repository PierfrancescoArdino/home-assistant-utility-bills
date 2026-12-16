"""Offline diagnostic only; not invoice reconciliation or accounting.

Compare exact identifiers already present in the user's local capture with
text in original downloaded PDFs. Print counts only. No OCR, network, or
changes to documents. Co-occurrence is evidence, not an assigned contract.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from edison_models import extract_contracts, extract_invoices

MAX_FILES = 100
MAX_PDF_BYTES = 15_000_000
MAX_PAGES = 30


def contains_identifier(text, value):
    if not value or len(value) < 6:
        return False
    return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(value) +
                          r"(?![A-Za-z0-9])", text, re.I))


def evidence(text, invoices, contracts):
    numbers = {i.number for i in invoices if contains_identifier(text, i.number)}
    supplies = {c.contract_id for c in contracts
                if any(contains_identifier(text, v) for v in (c.pod, c.pdr))}
    return {
        "invoice_identifier": "unique" if len(numbers) == 1 else "multiple" if numbers else "absent",
        "supply_identifier": "unique" if len(supplies) == 1 else "multiple" if supplies else "absent",
        "unique_cooccurrence": len(numbers) == 1 and len(supplies) == 1,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--inbox", type=Path, required=True)
    args = parser.parse_args()
    try:
        from pypdf import PdfReader
    except ImportError:
        parser.exit(2, "Install pypdf in the local environment first.\n")
    try:
        capture = json.loads((args.data_dir / "last-capture.json").read_text(encoding="utf-8"))
        contracts = extract_contracts(capture).contracts
        invoices = extract_invoices(capture).invoices
    except (OSError, ValueError):
        parser.exit(2, "No usable complete capture.\n")
    counts = Counter()
    files = sorted(args.inbox.glob("edison-*.pdf"))
    for path in files[:MAX_FILES]:
        try:
            if path.is_symlink() or path.stat().st_size > MAX_PDF_BYTES:
                counts["skipped"] += 1
                continue
            reader = PdfReader(path)
            if reader.is_encrypted:
                counts["skipped"] += 1
                continue
            if len(reader.pages) > MAX_PAGES:
                counts["page_limit_reached"] += 1
            extracted = "\n".join(page.extract_text() or "" for page in reader.pages[:MAX_PAGES])
            if not extracted.strip():
                counts["no_text"] += 1
                continue
            item = evidence(extracted, invoices, contracts)
            counts["readable"] += 1
            counts["invoice_" + item["invoice_identifier"]] += 1
            counts["supply_" + item["supply_identifier"]] += 1
            counts["unique_cooccurrence"] += int(item["unique_cooccurrence"])
        except Exception:
            counts["read_error"] += 1
    print(json.dumps({"pdf_files": len(files), "inspected_limit": MAX_FILES,
                      "results": dict(counts)}, indent=2))
    return 0 if counts["readable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
