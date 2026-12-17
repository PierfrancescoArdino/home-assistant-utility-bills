"""Supply policy and read-only checks for MyAQP. No network or ledger writes."""
from hashlib import sha256

from .exporter import read_original
from .parsers import parse_pdf
from .registry import invoice_identity
from .supplies import find_supply, normalize_contract, supply_key


def local_supplies(db):
    return {sid: s for sid, s in db["supplies"].items()
            if s.get("provider") == "aqp" and supply_key(s)[1] == "water"}


def available(db, remote):
    """Match exact active local mappings only. Keep remote status separate."""
    choices = {}
    for item in remote:
        sid = find_supply(db["supplies"], {"provider": "aqp", "utility": "water",
                                          "contract_id": item.contract})
        if sid:
            if sid in choices:
                raise ValueError("Duplicate contract")
            choices[sid] = item
    return choices


def selected_contracts(db, choices, selected, history=False):
    if not selected or len(set(selected)) != len(selected):
        raise ValueError("Missing or repeated selection")
    contracts = []
    for sid in selected:
        item = choices.get(sid)
        if item is None or sid not in available(db, [item]):
            raise ValueError("Supply changed")
        if item.active is not True and not history:
            raise ValueError("Explicit confirmation required")
        contracts.append(normalize_contract(item.contract))
    return frozenset(contracts)


def check_local(db, directory, selected):
    """Verify each chosen supply's newest stored PDF against its actual ledger identity."""
    supplies = local_supplies(db)
    if not selected or not set(selected) <= supplies.keys():
        raise ValueError("Invalid local supply")
    counts = dict(matched=0, missing=0, review=0)
    for sid in set(selected):
        row = max(((key, bill) for key, bill in db["invoices"].items()
                   if bill.get("supply_id") == sid and bill.get("document")),
                  default=None, key=lambda pair: pair[1].get("issued") or "")
        if row is None:
            counts["missing"] += 1
            continue
        key, bill = row
        try:
            pdf = read_original(directory, key, bill["document"])
            record = parse_pdf(pdf)
            record["pdf_sha256"] = sha256(pdf).hexdigest()
            if bill.get("pdf_sha256") and bill["pdf_sha256"] != record["pdf_sha256"]:
                raise ValueError("Original changed")
            if not record.get("contract_id") or supply_key(record) != supply_key(supplies[sid]):
                raise ValueError("Contract mismatch")
            existing_key, found = invoice_identity(db, record)
            if existing_key != key or found is None:
                raise ValueError("Not a unique match")
        except Exception:
            # One unreadable original must not disclose PDF text or prevent other checks.
            counts["review"] += 1
        else:
            counts["matched"] += 1
    return {key: str(value) for key, value in counts.items()}
