"""Private MyAQP bridge. Only validated invoices, pseudonymous choices and health cross hosts."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

from .supplies import normalize_contract

BILL_INTERVAL = 6 * 3600
TICK = 15 * 60
MAX_STATUS = 65536
MAX_CURSOR = 512_000
STATES = {"ok", "auth_required", "error", "waiting_selection", "syncing", "paused"}


def fingerprint(contract):
    key = normalize_contract(contract)
    if not key:
        raise ValueError("Missing MyAQP contract")
    return hashlib.sha256(("utility-bills/aqp/" + key).encode()).hexdigest()


def write_private(path: Path, content: bytes):
    """The directory is private, pre-created by HA and never web served."""
    if path.parent.is_symlink() or not path.parent.is_dir() or path.is_symlink():
        raise ValueError("Invalid MyAQP directory")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def save_json(path, data):
    raw = json.dumps(data, allow_nan=False).encode()
    if len(raw) > (MAX_CURSOR if path.suffix == ".cursor" else MAX_STATUS):
        raise ValueError("Oversized metadata")
    write_private(path, raw)


def read_json(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing metadata")
    limit = MAX_CURSOR if path.suffix == ".cursor" else MAX_STATUS
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Oversized metadata")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("Invalid metadata")
    return obj


def keys(items):
    if (not isinstance(items, list) or len(items) > 200
            or not all(isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k) for k in items)
            or len(set(items)) != len(items)):
        raise ValueError("Invalid MyAQP selection")
    return items


def status(directory):
    data = read_json(directory / "connection.json")
    state = data["state"]
    if state not in STATES:
        raise ValueError("Unknown state")
    age = time.time() - data["checked"]
    if not -120 <= age <= 3 * TICK and state not in {"auth_required", "paused"}:
        state = "stale"
    return state, keys(data["available"])


def choices(db, available):
    from .supplies import find_supply, supply_key
    result = {}
    for sid, row in db["supplies"].items():
        provider, kind, key = supply_key(row)
        if (provider == "aqp" and kind == "water" and key and find_supply(db["supplies"], row) == sid
                and fingerprint(key) in available):
            result[sid] = fingerprint(key)
    return result


def configure(directory, selected, sync=False):
    from uuid import uuid4
    if directory.is_symlink():
        raise ValueError("Invalid MyAQP directory")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    save_json(directory / "selection.json", {"selected": keys(selected),
              "request": uuid4().hex if sync and selected else ""})


def selection(directory, available):
    path = directory / "selection.json"
    if not path.exists():
        return [], None
    data = read_json(path)
    selected = keys(data["selected"])
    request = data["request"]
    if not isinstance(request, str) or (request and not re.fullmatch("[0-9a-f]{32}", request)):
        raise ValueError("Invalid MyAQP request")
    if not set(selected).issubset(available):
        raise ValueError("MyAQP selection changed")
    return selected, request


def invoice_files(directory, seen, selected):
    """Only import files for confirmed contracts. Verify actual PDF identity at decode."""
    from .intake import MAX_PDF
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Missing MyAQP directory")
    result = []
    invalid = False
    total = 0
    for path in sorted(directory.glob("*.pdf")):
        if path.is_symlink() or not re.fullmatch("[a-f0-9]{64}-[a-f0-9]{64}\\.pdf", path.name):
            continue
        contract, uid = path.stem.split("-")
        if contract not in selected or uid in seen:
            continue
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_PDF:
            invalid = True
            continue
        with path.open("rb") as stream:
            raw = stream.read(MAX_PDF + 1)
        if len(raw) > MAX_PDF or hashlib.sha256(raw).hexdigest() != uid:
            invalid = True
            continue
        result.append((uid, contract, raw))
        total += len(raw)
        if total >= MAX_PDF or len(result) >= 25:
            break
    return result, invalid
