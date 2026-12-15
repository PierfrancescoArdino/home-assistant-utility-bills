"""Transport-independent models for observed Edison contract payloads.

Only the observed top-level contratti list is interpreted. No endpoint,
authentication method, invoice structure or status values are assumed.
Running this module prints counts only, never contract identifiers.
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
    known = {"contratti", "codicecontratto", "pod", "pdr", "stato"}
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
            output[filename] = extract_contracts(capture).summary()
        except (OSError, ValueError, RecursionError):
            output[filename] = {"error": "invalid_capture"}
    print(json.dumps(output, indent=2))
    return 0 if output and not all("error" in x for x in output.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
