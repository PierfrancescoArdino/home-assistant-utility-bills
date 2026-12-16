"""Offline diagnostic: compare a manually observed document ID with invoice metadata.

No HTTP requests, token access, document downloads, or inferred download IDs.
Print counts only. Matching numeric values is evidence, not proof of identity.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

from edison_models import MAX_BYTES, extract_contracts, extract_invoices


def digits(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{1,32}", value) is not None


def compare(capture, document_id, contract_id):
    if not digits(document_id) or not digits(contract_id):
        raise ValueError("invalid_identifier")
    contracts = extract_contracts(capture)
    if contracts.invalid or contracts.conflicts or not any(c.contract_id == contract_id for c in contracts.contracts):
        return {"state": "stopped", "reason": "contract_not_verified"}
    invoices = extract_invoices(capture)
    selected = []
    for row in invoices.invoices:
        ids = {x for x in (row.contract_id, row.request_contract_id) if x}
        if ids == {contract_id}:
            selected.append(row.number)
    exact = [n for n in selected if n == document_id]
    padded = [n for n in selected if n != document_id and digits(n)
              and (n.lstrip("0") or "0") == (document_id.lstrip("0") or "0")]
    distinct = len(set(exact + padded))
    return {"state": "ok", "contract_verified": True,
            "invoice_observations": len(selected),
            "exact_match_observations": len(exact),
            "leading_zero_match_observations": len(padded),
            "distinct_matching_numbers": distinct,
            "comparison": "ambiguous" if distinct > 1 else
                          "exact" if exact else "leading_zeros" if padded else "not_found",
            "identity_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path,
                        default=Path.home() / ".local/share/edison/data")
    args = parser.parse_args()
    try:
        path = args.data_dir / "last-capture.json"
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("capture_too_large")
        capture = json.loads(path.read_text(encoding="utf-8"))
        document_id = input("ID documento osservato nel portale: ").strip()
        contract_id = input("Codice contratto associato: ").strip()
        result = compare(capture, document_id, contract_id)
    except (OSError, ValueError, RecursionError, EOFError):
        result = {"state": "stopped", "reason": "invalid_or_missing_input"}
    except KeyboardInterrupt:
        result = {"state": "interrupted"}
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
