#!/usr/bin/env python3
"""Summarize MyAQP invoice traffic from a local HAR without exporting values."""

import argparse
import base64
import binascii
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


PORTAL_HOSTS = {"my.aqp.it", "www.my.aqp.it", "www.aqp.it"}
PATH_WORDS = {
    "api", "apex", "apexrest", "aura", "execute", "billing", "bill", "bills", "bolletta", "bollette",
    "contract", "contracts", "contratti", "detail", "document", "documents",
    "download", "fattura", "fatture", "invoice", "invoices", "o", "pdf",
    "rest", "s", "services", "sfsites", "utenze", "v1", "v2", "webruntime", "lwr",
}
FIELD_WORDS = {
    "account", "action", "actions", "bill", "billnumber", "bills", "bollette",
    "contract", "contractid", "contracts", "contratti", "data", "document",
    "documents", "download", "filename", "fatture", "invoice", "invoices",
    "message", "params", "payload", "pdf", "result", "returndata", "returnvalue",
    "success", "url", "downloadurl", "pdfbase64", "documentid", "invoicenumber",
    "issuedate", "duedate", "totalamount", "amount", "invoicelist", "listafatture",
}
PDF_BASE64 = re.compile(r"(?<![A-Za-z0-9+/_-])JVBERi0[A-Za-z0-9+/=_-]{20}")
METHODS = {"GET", "POST", "HEAD", "OPTIONS"}
MEDIA = {
    "application/json": "json", "application/pdf": "pdf",
    "application/octet-stream": "binary", "text/html": "html",
    "application/x-www-form-urlencoded": "form",
}


def public_route(url):
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except (TypeError, ValueError):
        return None
    if parts.scheme != "https" or host not in PORTAL_HOSTS:
        return None
    segments = (item.lower() for item in parts.path.strip("/").split("/") if item)
    return host + "/" + "/".join(item if item in PATH_WORDS else "*" for item in segments)


def media_label(container):
    mime = container.get("mimeType") or ""
    if not isinstance(mime, str):
        return "other"
    return MEDIA.get(mime.split(";", 1)[0].strip().lower(), "other")


def field_names(value, depth=0):
    if depth >= 5:
        return set()
    fields = set()
    if isinstance(value, dict):
        for name, child in value.items():
            name = name.lower()
            if name in FIELD_WORDS:
                fields.add(name)
            fields.update(field_names(child, depth + 1))
    elif isinstance(value, list):
        for child in value[:20]:
            fields.update(field_names(child, depth + 1))
    return fields


def json_fields(text):
    if not isinstance(text, str) or not text or len(text) > 1_000_000:
        return []
    try:
        return sorted(field_names(json.loads(text)))
    except (ValueError, RecursionError):
        return []


def valid_embedded_pdf(value, depth=0):
    """Check structure indicators locally. Return no decoded bytes."""
    if depth >= 12:
        return False
    if isinstance(value, dict):
        return any(valid_embedded_pdf(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        return any(valid_embedded_pdf(item, depth + 1) for item in value)
    if not isinstance(value, str) or not PDF_BASE64.search(value):
        return False

    text = value.strip()
    if text.startswith(("{", "[")):
        try:
            return valid_embedded_pdf(json.loads(text), depth + 1)
        except (ValueError, RecursionError):
            return False
    encoded = text.removeprefix("data:application/pdf;base64,")
    if not encoded.startswith("JVBERi0") or len(encoded) > 20_000_000:
        return False
    try:
        pdf = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return False
    return bool(re.match(rb"%PDF-[0-9]\.[0-9](?:\r\n|\r|\n)", pdf)
                and pdf.rstrip().endswith(b"%%EOF"))


def pdf_disposition(response):
    for header in response.get("headers", []):
        if header.get("name", "").lower() == "content-disposition":
            value = header.get("value", "")
            if isinstance(value, str) and re.search(r"\.pdf(?=[\"';\s]|$)", value, re.I):
                return True
    return False


def response_shape(response, *, inspect_json=True):
    content = response.get("content", {})
    mime = media_label(content)
    text = content.get("text")
    encoded = content.get("encoding") == "base64"
    if isinstance(text, str) and text.startswith("JVBERi0" if encoded else "%PDF-"):
        return "pdf", [], "corpo_pdf"
    if mime == "pdf":
        return mime, [], "tipo_mime_pdf"
    if pdf_disposition(response):
        return mime, [], "nome_allegato_pdf"
    if mime != "json" or not inspect_json:
        return mime, [], None

    if encoded and isinstance(text, str):
        if len(text) > 24_000_000:
            return mime, [], "json_non_ispezionato_per_dimensione"
        try:
            text = base64.b64decode(text, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeError):
            text = None
    if isinstance(text, str) and len(text) > 24_000_000:
        return mime, [], "json_non_ispezionato_per_dimensione"
    hint = None
    if isinstance(text, str) and PDF_BASE64.search(text):
        hint = "base64_pdf_nel_json"
        try:
            decoded = json.loads(text)
        except (ValueError, RecursionError):
            decoded = None
        if valid_embedded_pdf(decoded):
            hint = "pdf_base64_verificato"
    return mime, json_fields(text), hint


# Fixed categories only. Never emit operation names, raw fields or field values.
PHASES = {
    "accesso": ("login", "signin", "authenticate", "autenticazione", "accedi"),
    "dashboard": ("dashboard", "homepage", "panoramica", "riepilogo"),
    "forniture": ("contracts", "contratti", "utenze", "forniture", "supplies"),
    "bollette": ("invoices", "bills", "fatture", "bollette", "invoicelist", "billlist"),
    "download": ("download", "scarica", "getpdf", "stampa"),
}
SESSION_FIELDS = {
    "sessionexpiresat", "sessionexpiration", "sessionexpiry", "sessiontimeout",
    "sessionexpiresin", "sessiontimeoutseconds", "sessiontimeoutminutes",
}


# Match normalized field names, including Salesforce custom field suffixes.
BILL_FIELDS = {
    "importo": ("importo", "amount", "totaledocumento", "totaleapagare", "saldo", "totale"),
    "scadenza": ("scadenz", "duedate", "expirydate", "scadfatt"),
    "emissione": ("emission", "issuedate", "invoicedate", "billdate", "datafatt", "datadoc"),
    "documento": ("fattur", "bollett", "invoice", "billnumber", "billid", "document", "numdoc"),
    "pagamento": ("pagat", "pagament", "payment", "paid"),
}


def bill_list_hint(items):
    """Report only the strongest single record shape, never combine unrelated rows."""
    best = set()
    for item in items[:10]:
        if not isinstance(item, dict):
            continue
        fields = set()
        for key in item:
            name = re.sub("[^a-z]", "", key.lower())
            for label, words in BILL_FIELDS.items():
                if any(word in name for word in words):
                    fields.add(label)
                    break
        if len(fields) > len(best):
            best = fields
    return sorted(best)


def phase_hints(request, content, row):
    """Classify local evidence without exporting identifiers or session data."""
    phases = set()
    expiry = False
    response_mode = False
    lists = []

    def inspect(value, depth=0):
        nonlocal expiry
        if depth > 8:
            return
        if isinstance(value, list):
            if response_mode and value and isinstance(value[0], dict):
                fields = bill_list_hint(value)
                lists.append((len(fields), len(value), fields))
            for item in value[:10]:
                inspect(item, depth + 1)
        elif isinstance(value, dict):
            keys = {key.lower().replace("_", "") for key in value}
            if keys & SESSION_FIELDS:
                expiry = True
            if keys & {"email", "username", "useremail"} and keys & {"password", "pwd"}:
                phases.add("accesso")
            for key, child in value.items():
                name = key.lower().replace("_", "")
                if name in {"method", "methodname", "action", "actionname", "operationname"}:
                    if isinstance(child, str) and re.fullmatch(r"[a-zA-Z0-9_.:$-]{1,160}", child):
                        for phase, words in PHASES.items():
                            if any(word in child.lower() for word in words):
                                phases.add(phase)
                if isinstance(child, (dict, list)):
                    for phase, words in PHASES.items():
                        if name in words:
                            phases.add(phase)
                    inspect(child, depth + 1)
                elif response_mode or name in {"returnvalue", "params", "data", "result", "message"}:
                    parse(child, depth + 1)

    def parse(raw, depth=0):
        if not isinstance(raw, str) or len(raw) > 2_000_000 or depth > 8:
            return
        if not raw.lstrip().startswith(("{", "[")):
            return
        try:
            inspect(json.loads(raw), depth)
        except (ValueError, RecursionError):
            return

    parse(request.get("postData", {}).get("text"))
    raw = content.get("text")
    if content.get("encoding") == "base64" and isinstance(raw, str) and len(raw) <= 2_000_000:
        try:
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        except (ValueError, UnicodeError):
            raw = None
    if row["risposta"] == "json":
        response_mode = True
        parse(raw)
    if lists:
        _, count, fields = max(lists)
        row["lista"] = {"righe": count, "indizi": fields}
        if len(fields) >= 2 and {"importo", "scadenza"} & set(fields):
            phases.add("bollette")
    if row["risposta"] == "html":
        phases.add("pagina_html")
    if row.get("indizio_pdf") in {"pdf_base64_verificato", "corpo_pdf", "tipo_mime_pdf",
                                 "nome_allegato_pdf", "base64_pdf_nel_json"}:
        phases.add("download")
    if expiry:
        row["campo_scadenza_sessione"] = True
    if phases:
        row["fasi_possibili"] = sorted(phases)


def summarize(entries):
    rows = []
    for order, entry in enumerate(entries, start=1):
        request = entry.get("request", {})
        response = entry.get("response", {})
        route = public_route(request.get("url", ""))
        method = request.get("method")
        if method not in METHODS:
            continue
        content = response.get("content", {})
        mime, keys, hint = response_shape(response, inspect_json=route is not None)
        code = response.get("status")
        status = code if type(code) is int and 0 <= code <= 599 else None
        if route is None:
            if hint in {"corpo_pdf", "tipo_mime_pdf", "nome_allegato_pdf"}:
                rows.append({
                    "ordine": order, "metodo": method, "rotta": "esterno",
                    "http": status, "risposta": mime, "indizio_pdf": hint,
                })
            continue
        request_type = entry.get("_resourceType")
        if (mime not in {"pdf", "json", "binary"}
                and request_type not in {"xhr", "fetch", "document"}
                and method != "POST"):
            continue
        payload = request.get("postData", {})
        row = {
            "ordine": order,
            "metodo": method,
            "rotta": route,
            "http": status,
            "risposta": mime,
            "corpo_registrato": bool(content.get("text")),
            "campi_richiesta": json_fields(payload.get("text")),
            "campi_risposta": keys,
        }
        if hint:
            row["indizio_pdf"] = hint
        phase_hints(request, content, row)
        redirect = public_route(response.get("redirectURL", ""))
        if redirect:
            row["redirect"] = redirect
        rows.append(row)
    return rows


def unpack_json(value):
    """Unwrap stringified JSON without returning any raw data to the report."""
    if isinstance(value, str) and len(value) <= 4_000_000 and value.lstrip().startswith(("{", "[")):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            pass
    return value


def children(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if not re.search(r"token|password|secret|cookie|session|authorization|captcha|email", key, re.I):
                yield child
    elif isinstance(value, list):
        yield from value


def record_lists(value, depth=0):
    if depth > 10:
        return
    value = unpack_json(value)
    if isinstance(value, list) and value and isinstance(value[0], dict):
        yield value
    for child in children(value):
        yield from record_lists(child, depth + 1)


def references(value, depth=0):
    if depth > 10:
        return
    value = unpack_json(value)
    if type(value) in (str, int):
        ref = str(value).strip()
        if re.fullmatch(r"[a-zA-Z0-9._/-]{5,100}", ref) and re.search(r"\d", ref):
            yield ref
    for child in children(value):
        yield from references(child, depth + 1)


def pdf_labels(content):
    """Read identifiers locally. Never include PDF text or parser errors in output."""
    import io
    import logging
    import warnings

    try:
        from pypdf import PdfReader
    except ImportError:
        return "", "", "pypdf assente"

    def documents(value, depth=0):
        if depth > 12:
            return
        if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
            yield from documents(json.loads(value), depth + 1)
            return
        if isinstance(value, str) and valid_embedded_pdf(value):
            yield base64.b64decode(value.strip().removeprefix("data:application/pdf;base64,"),
                                   validate=True)
        for child in children(value):
            yield from documents(child, depth + 1)

    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        raw = content["text"]
        if content.get("encoding") == "base64":
            raw = base64.b64decode(raw, validate=True).decode()
        iterator = documents(json.loads(raw))
        pdf = next(iterator)
        if next(iterator, None) is not None:
            return "", "", "PDF multipli"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            reader = PdfReader(io.BytesIO(pdf))
            text = "\n".join(page.extract_text(extraction_mode="layout") or ""
                             for page in reader.pages[:3])
        if not re.search(r"Acquedotto\s+Pugliese", text, re.I):
            return "", "", "emittente non riconosciuto"
        def single(pattern):
            found = set(re.findall(pattern, text, re.I))
            return found.pop() if len(found) == 1 else ""
        return (single(r"\bFattura\s+n\.\s*(\d{5,24})\b"),
                single(r"\bContratto[ \t]+(\d{6,20})\b"), "testo AQP")
    except Exception:
        return "", "", "PDF non leggibile"
    finally:
        logging.disable(previous)


def compare_documents(entries, rows, number="", *, preview=False):
    """Match only verified PDF requests against earlier JSON lists on the same host."""
    downloads = [row for row in rows if row.get("indizio_pdf") == "pdf_base64_verificato"
                 and row["metodo"] == "POST" and row["http"] == 200]
    if not downloads:
        return ["Nessun PDF JSON verificato"]
    pdf = downloads[-1]
    post = entries[pdf["ordine"] - 1]["request"].get("postData", {})
    body = unpack_json(post.get("text"))
    params = body.get("params", {}) if isinstance(body, dict) else {}
    refs = set(references(params))
    report = [f"PDF {pdf['ordine']} · riferimenti confrontabili {len(refs)}"]
    contract = ""
    if preview:
        number, contract, state = pdf_labels(entries[pdf["ordine"] - 1]["response"]["content"])
        report.append(f"{state} · numero riconosciuto {int(bool(number))} · contratto riconosciuto {int(bool(contract))}")
        labels = {ref: f"R{i}" for i, ref in enumerate(sorted(refs), 1)}
    seen = {}
    for row in rows:
        order = row["ordine"]
        if order >= pdf["ordine"]:
            break
        if (row["risposta"] != "json" or row["http"] != 200
                or row["rotta"].split("/")[0] != pdf["rotta"].split("/")[0]
                or "accesso" in row.get("fasi_possibili", [])):
            continue
        content = entries[order - 1]["response"].get("content", {})
        raw = content.get("text")
        if not isinstance(raw, str) or len(raw) > 4_000_000:
            continue
        if content.get("encoding") == "base64":
            try:
                raw = base64.b64decode(raw, validate=True).decode()
            except ValueError:
                continue
        for items in record_lists(raw):
            hits = {}
            matches = set()
            contracts = set()
            for index, item in enumerate(items):
                values = set(references(item))
                if contract and contract in values:
                    contracts.add(index)
                if number and number in values:
                    matches.add(index)
                for ref in values & refs:
                    hits.setdefault(ref, set()).add(index)
            if preview:
                if len(items) < 2 or not (hits or matches or contracts):
                    continue
                signature = hashlib.sha256(json.dumps(items, sort_keys=True).encode()).digest()
                if signature in seen:
                    continue
                seen[signature] = order
                counts = " ".join(f"{labels[ref]}={len(ids)}" for ref, ids in sorted(hits.items()))
                unique_hits = set().union(*(ids for ids in hits.values() if len(ids) == 1))
                msg = f"{order} · righe {len(items)} · {counts}"
                if number:
                    msg += f" · numero {len(matches)} · stessa riga {len(unique_hits & matches)}"
                if contract:
                    msg += f" · contratto {len(contracts)} · stessa riga {len(unique_hits & contracts)}"
                report.append(msg)
                continue
            if len(items) < 2 and not hits and not matches:
                continue
            unique = set().union(*(ids for ids in hits.values() if len(items) > 1 and len(ids) == 1))
            msg = f"{order} · righe {len(items)} · righe con riferimento univoco {len(unique)}"
            if hits and len(items) > 1:
                msg += f" · riferimenti condivisi {sum(len(ids) > 1 for ids in hits.values())}"
            if number:
                msg += f" · numero bolletta {len(matches)} · coincidenze {len(unique & matches)}"
            fingerprint = hashlib.sha256(json.dumps(items, sort_keys=True).encode()).digest()
            if fingerprint in seen:
                msg += f" · lista identica a {seen[fingerprint]}"
            else:
                seen[fingerprint] = order
            report.append(msg)
    return report


def access_summary(entries, rows):
    """Report observed events only. No cookie values, URLs or response text in output."""
    candidates = [row for row in rows if row["metodo"] == "POST"
                  and "accesso" in row.get("fasi_possibili", [])
                  and row["rotta"].startswith("my.aqp.it/")]
    if not candidates:
        return [{"accesso": "non_identificato"}]
    reports = []
    for index, row in enumerate(candidates):
        start = row["ordine"]
        end = candidates[index + 1]["ordine"] if index + 1 < len(candidates) else len(entries) + 1
        response = entries[start - 1]["response"]
        content = response.get("content", {})
        result = "non_determinato"
        raw = content.get("text")
        if isinstance(raw, str) and len(raw) <= 2_000_000:
            try:
                if content.get("encoding") == "base64":
                    raw = base64.b64decode(raw, validate=True).decode()
                obj = unpack_json(raw)
                if isinstance(obj, dict):
                    flag = obj.get("success")
                    if type(flag) is bool:
                        result = "true" if flag else "false"
            except ValueError:
                pass
        observed = set()
        for entry in entries[start - 1:end - 1]:
            request = entry.get("request", {})
            route = public_route(request.get("url", ""))
            if not route or not route.startswith("my.aqp.it/"):
                continue
            reply = entry.get("response", {})
            if reply.get("cookies") or any(
                h.get("name", "").lower() == "set-cookie" for h in reply.get("headers", [])
            ):
                observed.add("cookie_risposta")
            if request.get("cookies") or any(
                h.get("name", "").lower() == "cookie" for h in request.get("headers", [])
            ):
                observed.add("cookie_richiesta")
            if any(h.get("name", "").lower() == "authorization" for h in request.get("headers", [])):
                observed.add("header_autorizzazione")
        following = [r for r in rows if start < r["ordine"] < end
                     and r["rotta"].startswith("my.aqp.it/")]
        for item in following:
            if item.get("http") in (401, 403):
                observed.add("accesso_negato")
            if item["http"] == 200 and item.get("indizio_pdf") == "pdf_base64_verificato":
                observed.add("pdf_successivo")
            if item["http"] == 200 and "forniture" in item.get("fasi_possibili", []):
                observed.add("possibili_forniture")
        if any(r.get("campo_scadenza_sessione") for r in [row, *following]):
            observed.add("campo_scadenza_sessione")
        reports.append({"ordine": start, "http": row["http"], "success_json": result,
                        "osservati": sorted(observed), "rinnovo": "non_verificato"})
    return reports


LOGIN_METHODS = ("isLoggedIn", "verifyRecaptcha", "loginUser")


def body_object(container):
    raw = container.get("text")
    if not isinstance(raw, str) or not raw or len(raw) > 2_000_000:
        return None
    try:
        if container.get("encoding") == "base64":
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except (ValueError, RecursionError):
        return None


def login_events(entries):
    """Report only fixed method labels, positions, status codes and response types."""
    counts = dict.fromkeys(LOGIN_METHODS, 0)
    events = []
    skipped = 0
    types = {bool: "booleano", str: "stringa", dict: "oggetto", list: "lista",
             int: "numero", float: "numero", type(None): "nullo"}
    for index, entry in enumerate(entries, 1):
        req = entry.get("request", {})
        if req.get("method") != "POST" or public_route(req.get("url", "")) != (
                "my.aqp.it/webruntime/api/apex/execute"):
            continue
        body = body_object(req.get("postData") or {})
        method = (body or {}).get("method")
        if not isinstance(method, str):
            skipped += 1
            continue
        label = next((name for name in LOGIN_METHODS if name.lower() == method.lower()), None)
        if label is None:
            continue
        counts[label] += 1
        response = entry.get("response") or {}
        status = response.get("status")
        data = body_object(response.get("content") or {})
        shape = "non_disponibile"
        if data is not None and "returnValue" in data:
            shape = types.get(type(data["returnValue"]), "altro")
        events.append({"ordine": index, "metodo": label,
                       "http": status if type(status) is int and 100 <= status <= 599 else None,
                       "returnValue": shape})
    logins = [event["ordine"] for event in events if event["metodo"] == "loginUser"]
    for event in events:
        pos = event["ordine"]
        if event["metodo"] == "loginUser":
            phase = "login"
        elif not logins:
            phase = "login_non_osservato"
        elif pos < logins[0]:
            phase = "prima"
        elif pos > logins[-1]:
            phase = "dopo"
        else:
            phase = "tra_login"
        event["fase"] = phase
    return {"conteggi": counts, "eventi": events, "post_apex_non_classificabili": skipped}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    parser.add_argument("--sintesi", action="store_true", help="Mostra solo gli indizi aggregati")
    parser.add_argument("--confronta", action="store_true", help="Confronta le liste con l'ultimo PDF verificato")
    parser.add_argument("--anteprima", action="store_true", help="Confronto locale con numero e contratto del PDF")
    parser.add_argument("--accesso", action="store_true", help="Solo eventi aggregati della sessione MyAQP")
    parser.add_argument("--sequenza", action="store_true", help="Ordine e tipi di risposta delle chiamate di accesso")
    args = parser.parse_args()
    try:
        entries = json.loads(args.har.read_text(encoding="utf-8-sig"))["log"]["entries"]
        if not isinstance(entries, list):
            raise ValueError
        if args.sequenza:
            print(json.dumps(login_events(entries), ensure_ascii=False))
            return
        rows = summarize(entries)
        if args.accesso:
            print(json.dumps(access_summary(entries, rows), ensure_ascii=False))
            return
        if args.anteprima:
            for line in compare_documents(entries, rows, preview=True):
                print(line)
            return
        if args.confronta:
            import getpass
            import sys
            number = ""
            if sys.stdin.isatty():
                number = getpass.getpass("Numero della bolletta scaricata (facoltativo, Invio per saltare): ").strip()
                if number and number not in set(references(number)):
                    parser.exit(1, "Formato non supportato. Riprovare lasciando il numero vuoto.\n")
            for line in compare_documents(entries, rows, number):
                print(line)
            return
    except (AttributeError, KeyError, OSError, TypeError, ValueError, RecursionError):
        parser.exit(1, "Impossibile leggere il file HAR.\n")
    if not rows:
        parser.exit(1, "Nessuna richiesta MyAQP riconosciuta nel file.\n")
    if args.sintesi:
        for row in rows:
            phases = set(row.get("fasi_possibili", [])) - {"pagina_html"}
            if row.get("campo_scadenza_sessione"):
                phases.add("campo_scadenza_sessione")
            if "lista" in row:
                info = row["lista"]
                phases.add(f"lista({info['righe']})=" + ",".join(info["indizi"]))
            if phases:
                print(row["ordine"], *sorted(phases))
        return
    print(json.dumps({"versione": 7, "richieste_myaqp": rows}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
