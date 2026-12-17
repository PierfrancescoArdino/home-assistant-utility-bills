#!/usr/bin/env python3
"""Summarize MyAQP invoice traffic from a local HAR without exporting values."""

import argparse
import base64
import binascii
import json
from pathlib import Path
from urllib.parse import urlsplit


PORTAL_HOSTS = {"my.aqp.it", "www.my.aqp.it", "www.aqp.it"}
PATH_WORDS = {
    "api", "apexrest", "aura", "billing", "bill", "bills", "bolletta", "bollette",
    "contract", "contracts", "contratti", "detail", "document", "documents",
    "download", "fattura", "fatture", "invoice", "invoices", "o", "pdf",
    "rest", "s", "services", "sfsites", "utenze", "v1", "v2",
}
FIELD_WORDS = {
    "account", "action", "actions", "bill", "billnumber", "bills", "bollette",
    "contract", "contractid", "contracts", "contratti", "data", "document",
    "documents", "download", "filename", "fatture", "invoice", "invoices",
    "message", "params", "payload", "pdf", "result", "returndata", "returnvalue",
    "success", "url",
}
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


def response_shape(content):
    mime = media_label(content)
    text = content.get("text")
    encoded = content.get("encoding") == "base64"
    if isinstance(text, str) and text.startswith("JVBERi0" if encoded else "%PDF-"):
        mime = "pdf"
    if mime != "json":
        return mime, []
    if encoded and isinstance(text, str) and len(text) <= 1_000_000:
        try:
            text = base64.b64decode(text, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeError):
            text = None
    return mime, json_fields(text)


def summarize(entries):
    rows = []
    for order, entry in enumerate(entries, start=1):
        request = entry.get("request", {})
        response = entry.get("response", {})
        route = public_route(request.get("url", ""))
        if route is None:
            continue
        method = request.get("method")
        if method not in METHODS:
            continue
        content = response.get("content", {})
        mime, keys = response_shape(content)
        request_type = entry.get("_resourceType")
        if (mime not in {"pdf", "json", "binary"}
                and request_type not in {"xhr", "fetch", "document"}
                and method != "POST"):
            continue
        payload = request.get("postData", {})
        status = response.get("status")
        row = {
            "ordine": order,
            "metodo": method,
            "rotta": route,
            "http": status if type(status) is int and 0 <= status <= 599 else None,
            "risposta": mime,
            "corpo_registrato": bool(content.get("text")),
            "campi_richiesta": json_fields(payload.get("text")),
            "campi_risposta": keys,
        }
        redirect = public_route(response.get("redirectURL", ""))
        if redirect:
            row["redirect"] = redirect
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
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
    print(json.dumps({"richieste_myaqp": rows}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
