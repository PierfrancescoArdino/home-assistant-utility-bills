"""Transport-independent models for observed Edison contract and invoice payloads.

Only observed field names are interpreted. Decimal and YYYYMMDD formats are
verified on live samples; raw values remain available. Units and status meanings
are not inferred.
Running this module prints counts and fixed format labels only.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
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
    type_raw: str | None = None
    offer: str | None = None
    billing_frequency: str | None = None
    start_raw: str | None = None
    end_raw: str | None = None

    @property
    def active(self) -> bool | None:
        return {"attivo": True, "cessato": False}.get((self.status or "").casefold())

    @property
    def start(self) -> date | None:
        return supply_date(self.start_raw)

    @property
    def end(self) -> date | None:
        return supply_date(self.end_raw)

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
             "dataemissione", "datascadenza", "datapagamento", "statobolletta",
             "unitamisura", "unitofmeasure", "unita", "unit", "valuta", "currency",
             "tipocontratto", "nomeofferta", "freqfatturazione", "datainiziofornitura",
             "datafinefornitura", "periodocompetenzainizio", "periodocompetenzafine",
             "importoaperto", "metodopagamento", "codicecontrattocommodity",
             "importopagamento", "addebitoricorrenteko", "numeropianorateizzazione",
             "flagfatturascontoaggiuntivo"}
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
                    optional_text(fields.get("pdr")), optional_text(fields.get("stato")),
                    metadata_text(fields, "tipocontratto"), metadata_text(fields, "nomeofferta"),
                    metadata_text(fields, "freqfatturazione"), metadata_text(fields, "datainiziofornitura"),
                    metadata_text(fields, "datafinefornitura"))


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
    pod: str | None = None
    pdr: str | None = None
    unit_raw: str | None = None
    currency_raw: str | None = None
    period_start_raw: str | None = None
    period_end_raw: str | None = None
    outstanding_raw: str | None = None
    payment_method_raw: str | None = None
    request_contract_id: str | None = None
    payment_amount_raw: str | None = None
    recurring_debit_failure_raw: str | None = None
    installment_plan_raw: str | None = None
    additional_discount_flag: bool | None = None

    @property
    def payment_amount(self) -> Decimal | None:
        for width in (1, 2):
            value = decimal_value(self.payment_amount_raw, width)
            if value is not None:
                return value
        return None

    @property
    def period_start(self) -> date | None:
        return compact_date_candidates(self.period_start_raw).get("YYYYMMDD")

    @property
    def period_end(self) -> date | None:
        return compact_date_candidates(self.period_end_raw).get("YYYYMMDD")

    @property
    def outstanding(self) -> Decimal | None:
        for width in (1, 2):
            value = decimal_value(self.outstanding_raw, width)
            if value is not None:
                return value
        return None

    @property
    def amount(self) -> Decimal | None:
        return decimal_value(self.amount_raw, 2)

    @property
    def consumption(self) -> Decimal | None:
        return decimal_value(self.consumption_raw, 1)

    @property
    def issued(self) -> date | None:
        return compact_date_candidates(self.issued_raw).get("YYYYMMDD")

    @property
    def due(self) -> date | None:
        return compact_date_candidates(self.due_raw).get("YYYYMMDD")

    @property
    def paid(self) -> date | None:
        return compact_date_candidates(self.paid_raw).get("YYYYMMDD")


def metadata_text(fields, *names):
    values = {fields[name].strip() for name in names
              if isinstance(fields.get(name), str) and fields[name].strip()}
    return next(iter(values)) if len(values) == 1 else None


def parse_invoice(record):
    if not isinstance(record, dict):
        raise ValueError("Expected invoice object")
    fields = normalized_fields(record)
    number = optional_text(fields.get("numerobolletta"))
    if number is None:
        raise ValueError("Missing invoice number")
    codes = {code for key in ("codicecontratto", "codicecontrattocommodity")
             if (code := optional_text(fields.get(key))) is not None}
    if len(codes) > 1:
        raise ValueError("Conflicting contract identifiers")
    contract_code = next(iter(codes), None)
    flag = fields.get("flagfatturascontoaggiuntivo")
    return Invoice(number, optional_text(fields.get("importototale")),
                   optional_text(fields.get("consumo")),
                   optional_text(fields.get("dataemissione")),
                   optional_text(fields.get("datascadenza")),
                   optional_text(fields.get("datapagamento")),
                   optional_text(fields.get("statobolletta")),
                   contract_code,
                   metadata_text(fields, "pod"), metadata_text(fields, "pdr"),
                   metadata_text(fields, "unitamisura", "unitofmeasure", "unita", "unit"),
                   metadata_text(fields, "valuta", "currency"),
                   metadata_text(fields, "periodocompetenzainizio"),
                   metadata_text(fields, "periodocompetenzafine"),
                   metadata_text(fields, "importoaperto"),
                   metadata_text(fields, "metodopagamento"),
                   payment_amount_raw=optional_text(fields.get("importopagamento")),
                   recurring_debit_failure_raw=metadata_text(fields, "addebitoricorrenteko"),
                   installment_plan_raw=metadata_text(fields, "numeropianorateizzazione"),
                   additional_discount_flag=flag if type(flag) is bool else None)


def number_format(value):
    """Recognize syntax, not a numeric value or an inferred decimal convention."""
    if value is None:
        return "missing"
    text = value.strip()
    if re.fullmatch(r"[+-]?[0-9]+", text):
        return "integer"
    if re.fullmatch(r"[+-]?[0-9]+,[0-9]+", text):
        return "comma_separator"
    if re.fullmatch(r"[+-]?[0-9]+\.[0-9]+", text):
        return "dot_separator"
    if re.fullmatch(r"[+-]?[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+", text):
        return "grouped_dot_comma"
    if re.fullmatch(r"[+-]?[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]+", text):
        return "grouped_comma_dot"
    if re.fullmatch(r"[+-]?[0-9., ]+\s*(?:€|EUR|kWh|Smc)", text, re.I):
        return "number_with_known_unit"
    if re.fullmatch(r"(?:€|EUR)\s*[+-]?[0-9., ]+", text, re.I):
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
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?", value):
        return "iso_space_datetime"
    if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2}", value):
        return "slash_datetime"
    if re.fullmatch(r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}", value):
        return "dotted_date"
    if re.fullmatch(r"[0-9]{8}", value):
        return "eight_digits"
    if re.fullmatch(r"[0-9]{10}|[0-9]{13}", value):
        return "possible_epoch"
    if re.fullmatch(r"/Date\(-?[0-9]+(?:[+-][0-9]{4})?\)/", value):
        return "dotnet_date"
    if value in {"-", "--"}:
        return "placeholder"
    return "other"


def compact_date_candidates(value):
    """Validate compact calendar layouts locally, without returning dates."""
    if value is None or value == "00000000":
        return {}
    if not re.fullmatch(r"[0-9]{8}", value):
        return {}
    result = {}
    for layout, parts in (
        ("YYYYMMDD", (value[:4], value[4:6], value[6:])),
        ("DDMMYYYY", (value[4:], value[2:4], value[:2])),
        ("MMDDYYYY", (value[4:], value[:2], value[2:4])),
    ):
        try:
            candidate = date(*map(int, parts))
        except ValueError:
            continue
        if 1900 <= candidate.year <= 2100:
            result[layout] = candidate
    return result


def compact_date_report(values):
    layouts = Counter()
    usable = ambiguous = missing = invalid = 0
    common = {"YYYYMMDD", "DDMMYYYY", "MMDDYYYY"}
    for value in values:
        if value is None or value == "00000000":
            missing += 1
            continue
        candidates = compact_date_candidates(value)
        if not candidates:
            invalid += 1
            continue
        usable += 1
        layouts.update(candidates.keys())
        common.intersection_update(candidates)
        ambiguous += len(candidates) > 1
    return {"valid_calendar_values": usable, "missing_or_zero": missing,
            "invalid_or_other": invalid, "ambiguous_values": ambiguous,
            "candidate_counts": dict(layouts),
            "common_layouts": sorted(common) if usable else []}


def decimal_value(value, fractional_digits):
    """Parse only the observed fixed decimal syntax, without assuming units."""
    if value is None or not re.fullmatch(
            r"[+-]?[0-9]+\.[0-9]{" + str(fractional_digits) + "}", value):
        return None
    return Decimal(value)


def supply_date(value):
    if not value:
        return None
    try:
        # Preserve the local calendar date rather than converting to UTC.
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def date_shape(value):
    """Report only digit/letter runs and fixed separators, never literal content."""
    if value is None:
        return "missing"
    if len(value) > 80:
        return "long_other"
    return "".join("D" if char.isdigit() else "A" if char.isalpha()
                   else char if char in "-/:. +()" else "?" for char in value)


def fractional_width(value):
    if value is None:
        return "missing"
    match = re.fullmatch(r"[+-]?[0-9]+\.([0-9]+)", value)
    if match:
        return str(min(12, len(match.group(1)))) + ("+" if len(match.group(1)) > 12 else "")
    return "not_simple_dot"


def unit_label(value):
    if value is None:
        return "missing"
    return {"kwh": "kWh", "smc": "Smc", "eur": "EUR", "€": "EUR"}.get(value.casefold(), "other")


def supply_match(identifiers, contracts):
    identifiers = {k: v for k, v in identifiers.items() if isinstance(v, str) and v}
    if not identifiers:
        return "absent"
    matches = [contract for contract in contracts
               if all(getattr(contract, key) == value for key, value in identifiers.items())]
    return "unique" if len(matches) == 1 else "ambiguous" if matches else "unmatched"


def request_match(invoice, contracts):
    if not invoice.request_contract_id:
        return "absent"
    if invoice.contract_id and invoice.contract_id != invoice.request_contract_id:
        return "conflicting"
    return supply_match({"contract_id": invoice.request_contract_id,
                         "pod": invoice.pod, "pdr": invoice.pdr}, contracts)


@dataclass
class InvoiceResult:
    invoices: list[Invoice]
    lists: int
    rows: int
    invalid: int
    contexts: list[dict]
    contracts: list[Contract]

    def summary(self):
        # Never reconcile, deduplicate or aggregate invoices here.
        return {
            "invoice_lists": self.lists,
            "invoice_rows": self.rows,
            "valid_invoice_observations": len(self.invoices),
            "invalid_rows": self.invalid,
            "observations_with_contract_code": sum(i.contract_id is not None for i in self.invoices),
            "observations_with_request_contract": sum(i.request_contract_id is not None for i in self.invoices),
            "request_contract_matches": dict(Counter(request_match(i, self.contracts) for i in self.invoices)),
            "supply_matches": dict(Counter(supply_match({"contract_id": i.contract_id, "pod": i.pod, "pdr": i.pdr}, self.contracts) for i in self.invoices)),
            "list_context_matches": dict(Counter(supply_match(c, self.contracts) for c in self.contexts)),
            "units": dict(Counter(unit_label(i.unit_raw) for i in self.invoices)),
            "currencies": dict(Counter(unit_label(i.currency_raw) for i in self.invoices)),
            "billing_periods_present": sum(i.period_start is not None and i.period_end is not None for i in self.invoices),
            "outstanding_parseable": sum(i.outstanding is not None for i in self.invoices),
            "payment_amount_parseable": sum(i.payment_amount is not None for i in self.invoices),
            "normalized_dates": {
                name: sum(getattr(i, name) is not None for i in self.invoices)
                for name in ("issued", "due", "paid")
            },
            "decimal_parseable": {
                "amount": sum(decimal_value(i.amount_raw, 2) is not None for i in self.invoices),
                "consumption": sum(decimal_value(i.consumption_raw, 1) is not None for i in self.invoices),
            },
            "compact_dates": {
                name: compact_date_report(getattr(i, field) for i in self.invoices)
                for name, field in (("issued", "issued_raw"), ("due", "due_raw"), ("paid", "paid_raw"))
            },
            "decimal_places": {
                "amount": dict(Counter(fractional_width(i.amount_raw) for i in self.invoices)),
                "consumption": dict(Counter(fractional_width(i.consumption_raw) for i in self.invoices)),
            },
            "date_shapes": {
                name: dict(Counter(date_shape(getattr(i, field)) for i in self.invoices))
                for name, field in (("issued", "issued_raw"), ("due", "due_raw"), ("paid", "paid_raw"))
            },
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
    contexts = []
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
        context = response.get("supply_context", {})
        if not isinstance(context, dict):
            context = {}
        contexts.append({"contract_id": context.get("codicecontratto"),
                         "pod": context.get("pod"), "pdr": context.get("pdr")})
        for record in values:
            rows += 1
            try:
                invoice = parse_invoice(record)
                request_code = response.get("request_contract_id")
                if isinstance(request_code, str) and re.fullmatch(r"[0-9]{1,32}", request_code):
                    invoice = replace(invoice, request_contract_id=request_code)
                invoices.append(invoice)
            except ValueError:
                invalid += 1
    return InvoiceResult(invoices, lists, rows, invalid, contexts,
                         extract_contracts(capture).contracts)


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
