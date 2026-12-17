"""One offline check of an existing MyAQP capture. Never replay requests."""
import argparse
import json
import logging
from pathlib import Path
import re
from urllib.parse import urlsplit
import warnings

if __package__:
    from .aqp_har_riepilogo import record_lists, children, unpack_json
    from .aqp_test_locale import portal, parsers, response_body
else:
    from aqp_har_riepilogo import record_lists, children, unpack_json
    from aqp_test_locale import portal, parsers, response_body


def auth_signals(entries):
    """Count standard paths only, without persisting hosts, query strings or headers."""
    signals = {"authorize": 0, "token": 0, "frontdoor": 0}
    for entry in entries:
        request = entry.get("request", {})
        if request.get("method") not in {"GET", "POST"}:
            continue
        url = urlsplit(request.get("url", ""))
        host = url.hostname or ""
        if url.scheme != "https" or not host.endswith((".aqp.it", ".salesforce.com", ".force.com")):
            continue
        path = url.path.lower().rstrip("/")
        if path.endswith("/secur/frontdoor.jsp"):
            signals["frontdoor"] += 1
        for label in ("authorize", "token"):
            if re.search(r"/oauth2?/(?:v2\.0/)?" + label + "$", path):
                signals[label] += 1
    return signals


def values(item, depth=0):
    if depth > 10:
        return
    item = unpack_json(item)
    if type(item) in (str, int):
        text = str(item).strip()
        if 1 <= len(text) <= 100:
            yield text
    for child in children(item):
        yield from values(child, depth + 1)


def match_rows(items, refs, record):
    """Require independent row counts for document/contract labels and request hints."""
    number = str(record["number"])
    contract = record.get("contract_id")
    dates = set()
    for key in ("issued", "due"):
        year, month, day = record[key].split("-")
        dates.update((record[key], f"{day}/{month}/{year}", year + month + day))
    hits = {ref: set() for ref in refs}
    numbers, contracts, dated = set(), set(), set()
    for i, item in enumerate(items):
        fields = set(values(item))
        if contract and contract in fields:
            contracts.add(i)
        if any(v.isascii() and v.isdigit() and v.lstrip("0") == number.lstrip("0")
               for v in fields):
            numbers.add(i)
        if fields & dates:
            dated.add(i)
        for ref in refs & fields:
            hits[ref].add(i)
    unique = set().union(*(ids for ids in hits.values() if len(ids) == 1))
    return dict(righe=len(items), righe_riferimento=len(unique),
                contratto=len(contracts), numero=len(numbers), data=len(dated),
                contratto_e_riferimento=len(contracts & unique),
                numero_e_riferimento=len(numbers & unique),
                numero_data_e_riferimento=len(numbers & dated & unique))


def verify(entries, supplies, history, document):
    def entry_at(index):
        if not 1 <= index <= len(entries):
            raise ValueError()
        entry = entries[index - 1]
        request = entry["request"]
        url = urlsplit(request["url"])
        if (url._replace(query="", fragment="").geturl() != portal.ENDPOINT
                or request["method"] != "POST" or entry["response"]["status"] != 200):
            raise ValueError()
        return entry

    report = {"percorsi_osservati": auth_signals(entries)}
    if not supplies < history < document:
        raise ValueError()
    doc = entry_at(document)
    pdf = portal._document(portal._result(response_body(doc)), portal.MAX_PDF)
    record = parsers.parse_pdf(pdf)
    if record.get("provider") != "aqp":
        raise ValueError()
    body = unpack_json(doc["request"].get("postData", {}).get("text"))
    params = body.get("params", {}) if isinstance(body, dict) else {}
    refs = {s for s in values(params) if len(s) >= 5 and re.search(r"[0-9]", s)}
    report["riferimenti_pdf"] = len(refs)
    for label, index in (("forniture", supplies), ("storico", history)):
        result = portal._result(response_body(entry_at(index)))
        report[label] = [match_rows(items, refs, record)
                         for items in record_lists(result) if len(items) > 1]
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    parser.add_argument("--forniture", type=int, default=109)
    parser.add_argument("--storico", type=int, default=116)
    parser.add_argument("--pdf", type=int, default=143)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        entries = json.loads(args.har.read_text(encoding="utf-8-sig"))["log"]["entries"]
        print(json.dumps(verify(entries, args.forniture, args.storico, args.pdf)))
    except Exception:
        parser.exit(1, "Controlla di aver selezionato la registrazione originale con il PDF e gli indici corretti.\n")
