"""Verifica offline i collegamenti MyAQP su un HAR già acquisito. Nessuna rete."""
import argparse
import json
import logging
from pathlib import Path
import re
from urllib.parse import urlsplit
import warnings

if __package__:
    from .aqp_har_riepilogo import body_object, unpack_json
    from .aqp_test_locale import portal, parsers, response_body
else:
    from aqp_har_riepilogo import body_object, unpack_json
    from aqp_test_locale import portal, parsers, response_body

from _aqp_local.portals import RemoteBill, validate_document

SENSITIVE = re.compile(
    r"password|secret|captcha|cookie|^sid$|session|token|authorization|login|username|email|"
    r"redirect|frontdoor|authentic|bearer|credential|signature|csrf|^url$", re.I)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,62}")
STATUS = re.compile(r"stat[oue]|attiv|activ|cessaz|disatt|chius|valid|enddate|fine", re.I)


def public_key(key):
    if not isinstance(key, str) or not IDENTIFIER.fullmatch(key) or SENSITIVE.search(key):
        return False
    if re.search(r"\d", key) and (re.search(r"\d{4}", key)
            or re.fullmatch(r"[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?", key)):
        return False
    return True


def walk(value, path="$", depth=0):
    """Descend into data fields only, including JSON embedded as text."""
    if depth > 12:
        raise ValueError()
    value = unpack_json(value)
    if isinstance(value, dict):
        for key, child in value.items():
            if public_key(key):
                yield from walk(child, path + "." + key, depth + 1)
    elif isinstance(value, list):
        if value and all(isinstance(item, dict) for item in value):
            yield path, value
        for child in value:
            yield from walk(child, path + "[]", depth + 1)
    elif type(value) in (str, int) and 0 < len(str(value).strip()) <= 120:
        yield path, str(value).strip()
    elif type(value) is bool:
        yield path, value


def fields(obj):
    return [(path, value) for path, value in walk(obj) if not isinstance(value, list)]


def read_operation(entry):
    req = entry["request"]
    url = urlsplit(req["url"])
    if (url._replace(query="", fragment="").geturl() != portal.ENDPOINT
            or req["method"] != "POST" or entry["response"]["status"] != 200):
        raise ValueError()
    body = body_object(req["postData"])
    method = body["method"]
    if not public_key(method) or re.search("logout|verify|register|reset", method, re.I):
        raise ValueError()
    params = unpack_json(body.get("params") or {})
    if not isinstance(params, dict):
        raise ValueError()
    return method, fields(params), portal._result(response_body(entry)), {
        "parametri_serializzati": isinstance(body.get("params"), str),
        "continuazione": body.get("isContinuation") is True,
        "cache": body.get("cacheable") is True,
        "classe_udd": str(body.get("classname", "")).startswith("@udd/"),
    }


def numeric(value):
    if isinstance(value, str) and re.fullmatch("[0-9]+", value):
        return value.lstrip("0") or "0"
    return None


def locate(result, goal, refs, *, history):
    """Require the PDF label and a unique request reference on the same row."""
    matches = []
    for path, rows in walk(result):
        if not isinstance(rows, list):
            continue
        if len(rows) > 5000:
            raise ValueError()
        # Child lists are evaluated separately by walk. Keep nested object fields,
        # but never join identifiers across rows of a child list.
        table = [[(k, v) for k, v in fields(row) if "[]" not in k] for row in rows]
        labels = [[k for k, v in row if (numeric(v) == numeric(goal) if history else v == goal)]
                  for row in table]
        positions = [i for i, keys in enumerate(labels) if keys]
        if len(positions) != 1:
            continue
        index = positions[0]
        unique = {v for _, v in table[index] if v in refs}
        for i, row in enumerate(table):
            if index != i:
                unique.difference_update(v for _, v in row)
        if not unique:
            continue
        cols = sorted(set(labels[index]))
        joins = sorted({k for k, v in table[index] if v in unique})
        def distinct(key):
            groups = [[v for k, v in row if k == key] for row in table]
            return all(len(g) == 1 for g in groups) and len({g[0] for g in groups}) == len(groups)
        report = {"lista": path, "righe": len(rows),
                  "numero" if history else "contratto": cols,
                  "riferimenti_univoci": joins,
                  "distinti_su_tutte_le_righe": [key for key in joins if distinct(key)]}
        if not history:
            report["possibile_stato"] = sorted({k for row in table for k, v in row if STATUS.search(k)})[:12]
        matches.append((report, table[index], unique))
    return matches


def analyze(entries, indices):
    if len(indices) != 3 or not 1 <= indices[0] < indices[1] < indices[2] <= len(entries):
        raise ValueError()
    supply, history, doc = [read_operation(entries[i-1]) for i in indices]
    pdf = portal._document(doc[2], portal.MAX_PDF)
    record = parsers.parse_pdf(pdf)
    if (record.get("provider") != "aqp" or record.get("utility") != "water"
            or not numeric(record.get("contract_id")) or not numeric(record.get("number"))):
        raise ValueError()
    refs = {s for _, s in doc[1] if isinstance(s, str) and len(s) >= 5 and re.search("[0-9]", s)}
    contracts = locate(supply[2], record["contract_id"], refs, history=False)
    bills = locate(history[2], record["number"], refs, history=True)
    report = {"operazioni": {name: {"metodo": op[0], "parametri": sorted({k for k, _ in op[1]}), **op[3]}
                             for name, op in zip(("forniture", "storico", "pdf"), (supply, history, doc))},
              "forniture": [m[0] for m in contracts[:3]], "storico": [m[0] for m in bills[:3]],
              "esito": "associazione_non_univoca"}
    if len(contracts) != 1 or len(bills) != 1:
        return report
    contract, bill = contracts[0], bills[0]
    def links(params, sources):
        return {key: sorted({label + path[1:] for label, row in sources for path, val in row
                             if val == value and isinstance(val, str) and len(val) >= 5})
                for key, value in params}
    report["origine_storico"] = links(history[1], [("fornitura", contract[1])])
    report["origine_pdf"] = links(doc[1], [("fornitura", contract[1]), ("bolletta", bill[1])])
    ids = bill[2] - contract[2]
    numbers = {v for k, v in bill[1] if k in bill[0]["numero"]}
    if len(ids) != 1 or len(numbers) != 1:
        return report
    contract_id = next(v for k, v in contract[1] if k in contract[0]["contratto"] and v == record["contract_id"])
    item = RemoteBill(contract_id, "water", numbers.pop(), ids.pop())
    validate_document("aqp", item, pdf)
    report["esito"] = "contratto_e_numero_pdf_verificati"
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("har", type=Path)
    cli.add_argument("--indici", type=int, nargs=3, default=[109, 116, 143],
                     metavar=("FORNITURE", "STORICO", "PDF"))
    args = cli.parse_args()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        if args.har.stat().st_size > 250_000_000:
            cli.exit(1, "Registrazione troppo grande. Limite 250 MB.\n")
        items = json.loads(args.har.read_text(encoding="utf-8-sig"))["log"]["entries"]
        print(json.dumps(analyze(items, args.indici), indent=2))
    except Exception:
        cli.exit(1, "Verifica file, indici e presenza dei corpi delle risposte nel HAR originale.\n")
