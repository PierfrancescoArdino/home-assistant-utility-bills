#!/usr/bin/env python3
"""Summarize MyAQP invoice traffic from a local HAR without exporting values."""

import argparse
import base64
import binascii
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    parser.add_argument("--sintesi", action="store_true", help="Mostra solo gli indizi aggregati")
    args = parser.parse_args()
    try:
        entries = json.loads(args.har.read_text(encoding="utf-8-sig"))["log"]["entries"]
        if not isinstance(entries, list):
            raise ValueError
        rows = summarize(entries)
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
    print(json.dumps({"versione": 4, "richieste_myaqp": rows}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
