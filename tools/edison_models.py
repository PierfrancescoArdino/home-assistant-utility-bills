"""Transport-independent models for observed Edison contract and invoice payloads.

Only observed field names are interpreted. Dates, amounts, consumption and
status strings are retained until their exact formats and units are verified.
Running this module prints counts and fixed format labels only.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import re

MAX_BYTES = 32_000_000


@dataclass(frozen=True)
class Contract:
    contract_id: str
    pod: str | None
    pdr: str | None
    status: str | None

    @property
    def commodity(self) -> str:
        if self.pod and not self.pdr:
            return "electricity"
        if self.pdr and not self.pod:
            return "gas"
        if self.pod and self.pdr:
            return "mixed"
        return "unknown"


def normalized_fields(record):
    """Match the observed field names without guessing aliases."""
    known = {"contratti", "codicecontratto", "pod", "pdr", "stato",
             "bollette", "numerobolletta", "importototale", "consumo",
             "dataemissione", "datascadenza", "datapagamento", "statobolletta"}
    fields = {}
    for key, value in record.items():
        name = re.sub(r"[_\- ]", "", str(key)).lower()
        if name not in known:
            continue
        if name in fields and fields[name] != value:
            raise ValueError("Conflicting field aliases")
        fields[name] = value
    return fields


def optional_text(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Expected text or null")
    return value.strip() or None


def parse_contract(record):
    if not isinstance(record, dict):
        raise ValueError("Expected contract object")
    fields = normalized_fields(record)
    code = optional_text(fields.get("codicecontratto"))
    if code is None:
        raise ValueError("Missing contract identifier")
    return Contract(code, optional_text(fields.get("pod")),
                    optional_text(fields.get("pdr")), optional_text(fields.get("stato")))


@dataclass
class ContractResult:
    contracts: list[Contract]
    lists: int
    rows: int
    invalid: int
    repeated: int
    conflicts: int

    def summary(self):
        return {
            "contract_lists": self.lists,
            "contract_rows": self.rows,
            "unique_valid_contracts": len(self.contracts),
            "commodities": dict(Counter(c.commodity for c in self.contracts)),
            "repeated_rows": self.repeated,
            "invalid_rows": self.invalid,
            "conflicting_contracts": self.conflicts,
        }


def extract_contracts(capture):
    """Combine identical contract observations; quarantine conflicting records.

    This is contract identity handling only, not invoice reconciliation.
    No assumption is made that the capture contains all account contracts.
    """
    if not isinstance(capture, dict) or not isinstance(capture.get("contracts", []), list):
        raise ValueError("Invalid contract capture")
    by_id = {}
    conflict_ids = set()
    lists = rows = invalid = repeated = 0
    for response in capture.get("contracts", []):
        if not isinstance(response, dict):
            continue
        try:
            values = normalized_fields(response).get("contratti")
        except ValueError:
            invalid += 1
            continue
        if not isinstance(values, list):
            continue
        lists += 1
        for record in values:
            rows += 1
            try:
                contract = parse_contract(record)
            except ValueError:
                invalid += 1
                continue
            code = contract.contract_id
            if code in conflict_ids:
                continue
            if code not in by_id:
                by_id[code] = contract
            elif by_id[code] == contract:
                repeated += 1
            else:
                del by_id[code]
                conflict_ids.add(code)
    return ContractResult(list(by_id.values()), lists, rows, invalid,
                          repeated, len(conflict_ids))


@dataclass(frozen=True)
class Invoice:
    number: str
    amount_raw: str | None
    consumption_raw: str | None
    issued_raw: str | None
    due_raw: str | None
    paid_raw: str | None
    status_raw: str | None
    contract_id: str | None


def parse_invoice(record):
    if not isinstance(record, dict):
        raise ValueError("Expected invoice object")
    fields = normalized_fields(record)
    number = optional_text(fields.get("numerobolletta"))
    if number is None:
        raise ValueError("Missing invoice number")
    return Invoice(number, optional_text(fields.get("importototale")),
                   optional_text(fields.get("consumo")),
                   optional_text(fields.get("dataemissione")),
                   optional_text(fields.get("datascadenza")),
                   optional_text(fields.get("datapagamento")),
                   optional_text(fields.get("statobolletta")),
                   optional_text(fields.get("codicecontratto")))


def number_format(value):
    """Recognize syntax, not a numeric value or an inferred decimal convention."""
    if value is None:
        return "missing"
    text = value.strip()
    if re.fullmatch(r"[+-]?[0-9]+", text):
        return "integer"
    if re.fullmatch(r"[+-]?[0-9]+,[0-9]+", text):
        return "comma_separator"
    if re.fullmatch(r"[+-]?[0-9]+\\.[0-9]+", text):
        return "dot_separator"
    if re.fullmatch(r"[+-]?[0-9]{1,3}(?:\\.[0-9]{3})+,[0-9]+", text):
        return "grouped_dot_comma"
    if re.fullmatch(r"[+-]?[0-9]{1,3}(?:,[0-9]{3})+\\.[0-9]+", text):
        return "grouped_comma_dot"
    if re.fullmatch(r"[+-]?[0-9., ]+\\s*(?:€|EUR|kWh|Smc)", text, re.I):
        return "number_with_known_unit"
    if re.fullmatch(r"(?:€|EUR)\\s*[+-]?[0-9., ]+", text, re.I):
        return "currency_prefix"
    if text in {"-", "--"}:
        return "placeholder"
    return "other"


def date_format(value):
    if value is None:
        return "missing"
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return "iso_date"
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9: .+Z-]+", value):
        return "iso_datetime"
    if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", value):
        return "slash_date"
    if re.fullmatch(r"[0-9]{1,2}-[0-9]{1,2}-[0-9]{4}", value):
        return "dash_date"
    if value in {"-", "--"}:
        return "placeholder"
    return "other"


@dataclass
class InvoiceResult:
    invoices: list[Invoice]
    lists: int
    rows: int
    invalid: int

    def summary(self):
        # Never reconcile, deduplicate or aggregate invoices here.
        return {
            "invoice_lists": self.lists,
            "invoice_rows": self.rows,
            "valid_invoice_observations": len(self.invoices),
            "invalid_rows": self.invalid,
            "observations_with_contract_code": sum(i.contract_id is not None for i in self.invoices),
            "formats": {
                "amount": dict(Counter(number_format(i.amount_raw) for i in self.invoices)),
                "consumption": dict(Counter(number_format(i.consumption_raw) for i in self.invoices)),
                "issued": dict(Counter(date_format(i.issued_raw) for i in self.invoices)),
                "due": dict(Counter(date_format(i.due_raw) for i in self.invoices)),
                "paid": dict(Counter(date_format(i.paid_raw) for i in self.invoices)),
            },
        }


def extract_invoices(capture):
    """Keep every observed invoice row, including repeated portal observations."""
    if not isinstance(capture, dict) or not isinstance(capture.get("bills", []), list):
        raise ValueError("Invalid invoice capture")
    invoices = []
    lists = rows = invalid = 0
    for response in capture.get("bills", []):
        if not isinstance(response, dict):
            continue
        try:
            values = normalized_fields(response).get("bollette")
        except ValueError:
            invalid += 1
            continue
        if not isinstance(values, list):
            continue
        lists += 1
        for record in values:
            rows += 1
            try:
                invoices.append(parse_invoice(record))
            except ValueError:
                invalid += 1
    return InvoiceResult(invoices, lists, rows, invalid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    output = {}
    for filename in ("last-capture.json", "partial-capture.json"):
        path = args.data_dir / filename
        if not path.is_file():
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("Too large")
            capture = json.loads(path.read_text(encoding="utf-8"))
            output[filename] = {"contracts": extract_contracts(capture).summary(),
                                "invoices": extract_invoices(capture).summary()}
        except (OSError, ValueError, RecursionError):
            output[filename] = {"error": "invalid_capture"}
    print(json.dumps(output, indent=2))
    return 0 if output and not all("error" in x for x in output.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
